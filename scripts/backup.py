#!/usr/bin/env python3
"""Create, verify, restore and retain paired Compose backups."""
import argparse
import csv
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = {"database.dump", "originals.tar", "inventory.csv", "database-state.json", "configuration.json"}
INVENTORY = "COPY (SELECT storage_key,size_bytes FROM file_assets ORDER BY storage_key) TO STDOUT WITH CSV"
STATE = """SELECT json_build_object(
  'revision',(SELECT version_num FROM alembic_version),
  'owners',(SELECT count(*) FROM users),
  'invoices',(SELECT count(*) FROM invoices),
  'items',(SELECT count(*) FROM invoice_items),
  'assets',(SELECT count(*) FROM file_assets),
  'committed_total',(SELECT coalesce(sum(total_amount),0)::text FROM invoices WHERE status='committed'),
  'messages',(SELECT count(*) FROM chat_messages))"""
SETTINGS_KEYS = {
    "OCR_MODE", "EXTRACTION_PRIVACY", "OPENAI_TEXT_MODEL", "OPENAI_VISION_MODEL",
    "OPENAI_QUERY_MODEL", "OPENAI_INPUT_USD_PER_MTOK", "OPENAI_OUTPUT_USD_PER_MTOK",
    "AI_MONTHLY_BUDGET_USD", "SESSION_HOURS", "PUBLIC_ORIGIN", "WEB_BIND", "WEB_PORT",
    "BACKEND_IMAGE", "WEB_IMAGE",
}


def hash_stream(source):
    checksum = hashlib.sha256()
    while block := source.read(1024 * 1024):
        checksum.update(block)
    return checksum.hexdigest()


def digest(path):
    with path.open("rb") as source:
        return hash_stream(source)


def json_file(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], cwd=ROOT, check=True, **kwargs)


def compose(project, *args, **kwargs):
    return docker("compose", "-p", project, *args, **kwargs)


def psql(project, query, **kwargs):
    return compose(project, "exec", "-T", "db", "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                   "-U", "invoice_owner", "-d", "invoices", "-c", query, **kwargs)


def verify(folder):
    manifest_file = folder / "manifest.json"
    if manifest_file.is_symlink():
        raise ValueError("Manifest không được là liên kết.")
    manifest = json.loads(manifest_file.read_text())
    if manifest["format"] != 1 or set(manifest["sha256"]) != FILES:
        raise ValueError("Định dạng bản sao lưu không hợp lệ.")
    for name, checksum in manifest["sha256"].items():
        if (folder / name).is_symlink() or digest(folder / name) != checksum:
            raise ValueError(f"Sai mã kiểm tra: {name}")
    with (folder / "inventory.csv").open(newline="") as source, tarfile.open(folder / "originals.tar", "r|") as archive:
        entries = iter(archive)
        for key, length in csv.reader(source):
            entry = next(entries, None)
            if (not re.fullmatch("[0-9a-f]{64}", key) or entry is None or entry.name != key
                    or not entry.isfile() or entry.size != int(length) or not 0 < entry.size <= 12 * 1024 * 1024):
                raise ValueError("Danh mục ảnh không khớp bản sao lưu.")
            with archive.extractfile(entry) as original:
                if hash_stream(original) != key:
                    raise ValueError("Ảnh gốc sai mã kiểm tra.")
        if next(entries, None) is not None:
            raise ValueError("Bản sao lưu có ảnh ngoài danh mục.")
    return manifest


def backup(project, destination):
    destination = destination.resolve()
    if destination.exists():
        raise ValueError("Thư mục đích đã tồn tại.")
    running = compose(project, "ps", "--status", "running", "--services",
                      stdout=subprocess.PIPE, text=True).stdout.splitlines()
    if "db" not in running:
        raise ValueError("Cần chạy PostgreSQL trước khi sao lưu.")
    writers = [service for service in ("web", "api", "worker") if service in running]
    with tempfile.TemporaryDirectory(prefix=".invoice-backup-", dir=destination.parent) as temporary:
        stage = Path(temporary) / "verified"
        stage.mkdir(mode=0o700)
        try:
            if writers:
                compose(project, "stop", "--timeout", "90", *writers)
            with (stage / "database.dump").open("wb") as output:
                compose(project, "exec", "-T", "db", "pg_dump", "-Fc", "-U", "invoice_owner", "invoices", stdout=output)
            with (stage / "database.dump").open("rb") as source:
                compose(project, "exec", "-T", "db", "pg_restore", "--list", stdin=source, stdout=subprocess.DEVNULL)
            with (stage / "inventory.csv").open("wb") as output:
                psql(project, INVENTORY, stdout=output)
            with (stage / "database-state.json").open("wb") as output:
                psql(project, STATE, stdout=output)
            with (stage / "inventory.csv").open("rb") as source, (stage / "originals.tar").open("wb") as output:
                compose(project, "run", "--rm", "-T", "--no-deps", "api", "python", "-m",
                        "app.backup_assets", "archive", stdin=source, stdout=output)
            services = json.loads(compose(project, "config", "--format", "json",
                                          stdout=subprocess.PIPE).stdout)["services"]
            environment = services["api"]["environment"]
            configuration = {key: environment[key] for key in SETTINGS_KEYS if key in environment}
            configuration["BACKEND_IMAGE"] = services["api"]["image"]
            configuration["WEB_IMAGE"] = services["web"]["image"]
            configuration["web_ports"] = services["web"].get("ports", [])
            json_file(stage / "configuration.json", configuration)
            json_file(stage / "manifest.json", {"format": 1, "project": project,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "sha256": {name: digest(stage / name) for name in FILES}})
            manifest = verify(stage)
            stage.rename(destination)
            compose(project, "run", "--rm", "-T", "--no-deps", "api", "python", "-m",
                    "app.backup_assets", "record", input=manifest["created_at"], text=True)
        finally:
            if writers:
                compose(project, "start", *writers)


def restore(project, folder):
    manifest = verify(folder)
    if project == manifest["project"]:
        raise ValueError("Hãy chọn dự án Compose mới dành riêng cho khôi phục.")
    for suffix in ("postgres", "invoices"):
        existing = docker("volume", "ls", "--filter", f"name=^{project}_{suffix}$", "-q",
                          stdout=subprocess.PIPE, text=True).stdout
        if existing.strip():
            raise ValueError("Dự án đích đã có volume. Hãy chọn tên dự án mới.")
    compose(project, "up", "-d", "--wait", "db")
    with (folder / "originals.tar").open("rb") as source:
        compose(project, "run", "--rm", "-T", "--no-deps", "api", "python", "-m",
                "app.backup_assets", "restore", stdin=source)
    with (folder / "database.dump").open("rb") as source:
        compose(project, "exec", "-T", "db", "pg_restore", "--single-transaction", "--exit-on-error",
                "-U", "invoice_owner", "-d", "invoices", stdin=source)
    actual = psql(project, STATE, stdout=subprocess.PIPE).stdout
    if json.loads(actual) != json.loads((folder / "database-state.json").read_text()):
        raise ValueError("Số liệu PostgreSQL sau khôi phục không khớp.")
    inventory = psql(project, INVENTORY, stdout=subprocess.PIPE).stdout
    if inventory != (folder / "inventory.csv").read_bytes():
        raise ValueError("Danh mục ảnh sau khôi phục không khớp.")
    psql(project, "TRUNCATE auth_sessions", stdout=subprocess.DEVNULL)


def prune(folder, days, apply):
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    for candidate in sorted(folder.glob("invoice-backup-*")):
        if not candidate.is_dir() or candidate.is_symlink():
            continue
        try:
            manifest = verify(candidate)
            date = datetime.fromisoformat(manifest["created_at"])
        except (OSError, ValueError, KeyError, tarfile.TarError):
            continue
        if date < cutoff:
            print(candidate)
            if apply:
                shutil.rmtree(candidate)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "verify", "restore", "prune"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--project")
    parser.add_argument("--confirm-project")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.action in {"backup", "restore"} and not re.fullmatch("[a-z0-9][a-z0-9_-]*", args.project or ""):
        parser.error("Cần tên dự án Compose hợp lệ (--project).")
    if args.action == "restore" and args.confirm_project != args.project:
        parser.error("Xác nhận tên dự án đích bằng --confirm-project.")
    if args.days < 1:
        parser.error("Số ngày lưu giữ phải lớn hơn 0.")
    try:
        if args.action in {"backup", "restore"}:
            lock_dir = Path(tempfile.gettempdir()) / f"invoice-maintenance-{os.getuid()}"
            lock_dir.mkdir(mode=0o700, exist_ok=True)
            with (lock_dir / args.project).open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                {"backup": backup, "restore": restore}[args.action](args.project, args.path)
        elif args.action == "verify":
            verify(args.path)
        else:
            prune(args.path, args.days, args.apply)
        print("Đã hoàn tất.")
    except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Thao tác thất bại: {error}\n")


if __name__ == "__main__":
    main()
