"""Stream only database-listed originals using their content-addressed keys."""
import csv
import hashlib
import json
import tempfile
from datetime import datetime
import sys
import tarfile
from pathlib import Path

from app.core.storage import OriginalStorage


def archive(storage):
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as output:
        for key, size_string in csv.reader(sys.stdin):
            size = int(size_string)
            with storage.open_original(key) as original:
                if hashlib.file_digest(original, "sha256").hexdigest() != key:
                    raise ValueError("Original checksum does not match database")
                if original.seek(0, 2) != size:
                    raise ValueError("Original size does not match database")
                original.seek(0)
                entry = tarfile.TarInfo(key)
                entry.size = size
                entry.mode = 0o400
                output.addfile(entry, original)


def restore(storage):
    if any((storage.root / "originals").iterdir()):
        raise ValueError("Restore requires an empty original volume")
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as entries:
        for entry in entries:
            storage.path_for(entry.name)
            if not entry.isfile():
                raise ValueError("Expected a regular original")
            with entries.extractfile(entry) as source:
                if storage.store_original(source) != entry.name:
                    raise ValueError("Original checksum mismatch")


def record(storage):
    value = sys.stdin.read(120).strip()
    datetime.fromisoformat(value)
    with tempfile.NamedTemporaryFile(mode="w", dir=storage.root / "temporary", delete=False) as file:
        staged = Path(file.name)
        json.dump({"verified_at": value}, file)
    try:
        staged.replace(storage.root / ".last-backup.json")
    finally:
        staged.unlink(missing_ok=True)


def main():
    storage = OriginalStorage(Path("/data"))
    storage.check()
    {"archive": archive, "restore": restore, "record": record}[sys.argv[1]](storage)


if __name__ == "__main__":
    main()
