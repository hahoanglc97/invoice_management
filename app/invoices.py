import shutil
import sqlite3
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.config import Settings
from app.database import connect_database
from app.extractor import ExtractionError, ExtractionResult, Extractor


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


def recover_interrupted_extractions(settings: Settings) -> None:
    connection = connect_database(settings.data_dir)
    try:
        connection.execute(
            """UPDATE invoices SET extraction_status = 'failed',
               extraction_error = 'Bị gián đoạn khi ứng dụng khởi động lại. Hãy bấm Trích xuất lại.',
               updated_at = CURRENT_TIMESTAMP
               WHERE status = 'draft' AND extraction_status IN ('pending', 'running')"""
        )
        connection.commit()
    finally:
        connection.close()


def start_extraction(settings: Settings, invoice_id: str, *, retry: bool = False) -> bool:
    connection = connect_database(settings.data_dir)
    try:
        allowed = "IN ('failed', 'done')" if retry else "= 'pending'"
        cursor = connection.execute(
            f"""UPDATE invoices SET extraction_status = 'running', extraction_error = NULL,
                updated_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status = 'draft' AND extraction_status {allowed}""",
            (invoice_id,),
        )
        connection.commit()
        return cursor.rowcount == 1
    finally:
        connection.close()


def run_extraction(settings: Settings, extractor: Extractor, invoice_id: str) -> None:
    invoice = find_invoice(settings, invoice_id)
    if invoice is None or invoice["status"] != "draft" or invoice["extraction_status"] != "running":
        return
    try:
        jpeg_bytes = (settings.data_dir / "invoices" / invoice["image_file_name"] / "ai.jpg").read_bytes()
        result, _raw_text = extractor.extract(jpeg_bytes)
        normalized = ExtractionResult.model_validate(result)
        _apply_extraction(settings, invoice_id, normalized)
    except ExtractionError as error:
        _fail_extraction(settings, invoice_id, str(error))
    except Exception:
        _fail_extraction(settings, invoice_id, "Không thể đọc kết quả trích xuất. Hãy thử lại hoặc nhập thủ công.")


def _apply_extraction(settings: Settings, invoice_id: str, result: ExtractionResult) -> None:
    normalized_json = result.model_dump_json()
    connection = connect_database(settings.data_dir)
    try:
        connection.execute("BEGIN IMMEDIATE")
        invoice = connection.execute(
            "SELECT * FROM invoices WHERE id = ? AND status = 'draft' AND extraction_status = 'running'",
            (invoice_id,),
        ).fetchone()
        if invoice is None:
            connection.rollback()
            return
        supplier_id = None
        if result.supplier_name:
            supplier = connection.execute(
                "SELECT id FROM suppliers WHERE name_key = ?",
                (_name_key(result.supplier_name),),
            ).fetchone()
            if supplier:
                supplier_id = supplier["id"]
        connection.execute(
            """UPDATE invoices SET supplier_id = ?, number = ?, invoice_date = ?, printed_total = ?,
                extraction_json = ?, extraction_status = 'done', extraction_error = NULL,
                updated_at = CURRENT_TIMESTAMP WHERE id = ?""",
            (
                supplier_id,
                result.invoice_number or "",
                result.invoice_date.isoformat() if result.invoice_date else None,
                result.total,
                normalized_json,
                invoice_id,
            ),
        )
        connection.execute("DELETE FROM invoice_lines WHERE invoice_id = ?", (invoice_id,))
        for position, line in enumerate(result.lines):
            product_id = None
            if supplier_id is not None and line.name:
                alias = connection.execute(
                    """SELECT product_id FROM product_aliases
                       WHERE supplier_id = ? AND printed_key = ?""",
                    (supplier_id, _name_key(line.name)),
                ).fetchone()
                if alias:
                    product_id = alias["product_id"]
            connection.execute(
                """INSERT INTO invoice_lines
                   (invoice_id, position, printed_name, printed_unit, product_id, quantity,
                    unit_price, amount, ai_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    invoice_id,
                    position,
                    line.name or "",
                    line.unit or "",
                    product_id,
                    line.quantity,
                    line.unit_price,
                    line.amount,
                    line.model_dump_json(),
                ),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _fail_extraction(settings: Settings, invoice_id: str, message: str) -> None:
    connection = connect_database(settings.data_dir)
    try:
        connection.execute(
            """UPDATE invoices SET extraction_status = 'failed', extraction_error = ?,
               updated_at = CURRENT_TIMESTAMP
               WHERE id = ? AND status = 'draft' AND extraction_status = 'running'""",
            (message[:500], invoice_id),
        )
        connection.commit()
    finally:
        connection.close()


def extraction_status(settings: Settings, invoice_id: str) -> dict | None:
    invoice = find_invoice(settings, invoice_id)
    if invoice is None:
        return None
    return {"status": invoice["extraction_status"], "error": invoice["extraction_error"]}


def review_data(settings: Settings, invoice_id: str):
    invoice = find_invoice(settings, invoice_id)
    if invoice is None:
        return None
    extraction = json.loads(invoice["extraction_json"]) if invoice["extraction_json"] else None
    connection = connect_database(settings.data_dir)
    try:
        lines = connection.execute(
            """SELECT invoice_lines.*, products.name AS product_name
               FROM invoice_lines LEFT JOIN products ON products.id = invoice_lines.product_id
               WHERE invoice_id = ? ORDER BY position""",
            (invoice_id,),
        ).fetchall()
        return {"invoice": invoice, "extraction": extraction, "lines": lines}
    finally:
        connection.close()


def _name_key(value: str) -> str:
    return " ".join(value.split()).casefold()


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
