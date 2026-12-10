import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.config import Settings
from app.database import connect_database


def create_draft(
    settings: Settings,
    *,
    original: bytes,
    original_name: str | None,
    mime_type: str,
    display_jpeg: bytes,
    ai_jpeg: bytes,
    send_to_ai: bool,
) -> str:
    invoice_id = str(uuid4())
    stored_name = _safe_upload_name(original_name)
    invoice_dir = settings.data_dir / "invoices" / invoice_id
    invoice_dir.mkdir(parents=True, exist_ok=False)
    try:
        (invoice_dir / "original").write_bytes(original)
        (invoice_dir / "display.jpg").write_bytes(display_jpeg)
        (invoice_dir / "ai.jpg").write_bytes(ai_jpeg)
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        connection = connect_database(settings.data_dir)
        try:
            connection.execute(
                """
                INSERT INTO invoices (
                    id, status, number, note, image_file_name, image_mime_type,
                    original_upload_name, send_to_ai, extraction_status, created_at, updated_at
                ) VALUES (?, 'draft', '', '', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    invoice_id,
                    invoice_id,
                    mime_type,
                    stored_name,
                    int(send_to_ai),
                    "pending" if send_to_ai else "skipped",
                    now,
                    now,
                ),
            )
            connection.commit()
        finally:
            connection.close()
    except Exception:
        shutil.rmtree(invoice_dir, ignore_errors=True)
        raise
    return invoice_id


def find_invoice(settings: Settings, invoice_id: str) -> sqlite3.Row | None:
    connection = connect_database(settings.data_dir)
    try:
        return connection.execute(
            "SELECT * FROM invoices WHERE id = ?", (invoice_id,)
        ).fetchone()
    finally:
        connection.close()


def list_invoices(settings: Settings) -> list[sqlite3.Row]:
    connection = connect_database(settings.data_dir)
    try:
        return connection.execute(
            """
            SELECT * FROM invoices
            ORDER BY CASE status WHEN 'draft' THEN 0 ELSE 1 END,
                     CASE WHEN status = 'committed' THEN committed_at ELSE created_at END DESC,
                     created_at DESC
            """
        ).fetchall()
    finally:
        connection.close()


def asset_path(settings: Settings, invoice: sqlite3.Row, asset_name: str) -> Path:
    if asset_name == "original":
        filename = "original"
    elif asset_name == "display":
        filename = "display.jpg"
    else:
        raise ValueError("Unsupported invoice image variant")
    return settings.data_dir / "invoices" / invoice["image_file_name"] / filename


def _safe_upload_name(filename: str | None) -> str:
    basename = (filename or "hoa-don").replace("\\", "/").rsplit("/", 1)[-1]
    safe_name = "".join(character for character in basename if ord(character) >= 32 and ord(character) != 127)
    return safe_name.strip()[:255] or "hoa-don"
