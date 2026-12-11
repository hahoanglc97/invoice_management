import json
import shutil
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.config import Settings
from app.database import connect_database
from app.extractor import ExtractedLine, ExtractionError, ExtractionResult, Extractor
from app.values import calculate_amount, name_key, parse_money, parse_quantity, product_key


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


def line_report(
    settings: Settings,
    *,
    date_from: str | None,
    date_to: str | None,
    supplier_id: int | None,
    product_id: int | None,
    query: str,
) -> dict:
    conditions = ["i.status = 'committed'"]
    parameters = []
    if date_from:
        conditions.append("i.invoice_date >= ?")
        parameters.append(date_from)
    if date_to:
        conditions.append("i.invoice_date <= ?")
        parameters.append(date_to)
    if supplier_id is not None:
        conditions.append("i.supplier_id = ?")
        parameters.append(supplier_id)
    if product_id is not None:
        conditions.append("il.product_id = ?")
        parameters.append(product_id)
    if query:
        conditions.append(
            """(i.number LIKE ? COLLATE NOCASE OR i.original_upload_name LIKE ? COLLATE NOCASE
               OR s.name LIKE ? COLLATE NOCASE OR p.name LIKE ? COLLATE NOCASE
               OR il.printed_name LIKE ? COLLATE NOCASE)"""
        )
        parameters.extend([f"%{query}%"] * 5)
    where = " AND ".join(conditions)
    connection = connect_database(settings.data_dir)
    try:
        rows = connection.execute(
            f"""SELECT i.id AS invoice_id, i.invoice_date, i.number AS invoice_number,
                       i.original_upload_name, s.name AS supplier_name,
                       COALESCE(NULLIF(p.name, ''), NULLIF(il.product_text, ''), il.printed_name) AS product_name,
                       il.printed_name, COALESCE(NULLIF(p.unit, ''), il.printed_unit, '') AS unit,
                       il.quantity, il.unit_price, il.amount, il.position
                FROM invoice_lines AS il
                JOIN invoices AS i ON i.id = il.invoice_id
                LEFT JOIN suppliers AS s ON s.id = i.supplier_id
                LEFT JOIN products AS p ON p.id = il.product_id
                WHERE {where}
                ORDER BY i.invoice_date DESC, i.created_at DESC, il.position""",
            parameters,
        ).fetchall()
        suppliers = connection.execute("SELECT id, name FROM suppliers ORDER BY name COLLATE NOCASE").fetchall()
        products = connection.execute(
            "SELECT id, name, unit FROM products ORDER BY name COLLATE NOCASE, unit COLLATE NOCASE"
        ).fetchall()
        return {"rows": rows, "total": sum(row["amount"] or 0 for row in rows),
                "suppliers": suppliers, "products": products}
    finally:
        connection.close()


def reopen_invoice(settings: Settings, invoice_id: str) -> bool:
    connection = connect_database(settings.data_dir)
    try:
        cursor = connection.execute(
            """UPDATE invoices SET status = 'draft', committed_at = NULL,
               updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'committed'""",
            (invoice_id,),
        )
        connection.commit()
        return cursor.rowcount == 1
    finally:
        connection.close()


def delete_invoice(settings: Settings, invoice_id: str) -> bool:
    connection = connect_database(settings.data_dir)
    try:
        invoice = connection.execute(
            "SELECT image_file_name FROM invoices WHERE id = ?", (invoice_id,)
        ).fetchone()
        if invoice is None:
            return False
        connection.execute("DELETE FROM invoices WHERE id = ?", (invoice_id,))
        connection.commit()
    finally:
        connection.close()
    shutil.rmtree(settings.data_dir / "invoices" / invoice["image_file_name"], ignore_errors=True)
    return True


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


def _requires_overwrite_confirmation(invoice, lines) -> bool:
    return bool(
        invoice["extraction_json"]
        or invoice["supplier_id"] is not None
        or invoice["supplier_text"]
        or invoice["number"]
        or invoice["invoice_date"]
        or invoice["printed_total"] is not None
        or invoice["note"]
        or lines
    )


def start_extraction(
    settings: Settings, invoice_id: str, *, retry: bool = False, confirm_overwrite: bool = False,
) -> bool:
    connection = connect_database(settings.data_dir)
    try:
        connection.execute("BEGIN IMMEDIATE")
        if retry and not confirm_overwrite:
            invoice = connection.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
            lines = connection.execute(
                "SELECT 1 FROM invoice_lines WHERE invoice_id = ? LIMIT 1", (invoice_id,)
            ).fetchall()
            if invoice is not None and _requires_overwrite_confirmation(invoice, lines):
                raise ValueError("Cần xác nhận trước khi ghi đè dữ liệu nháp.")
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
    except Exception as error:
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
                (name_key(result.supplier_name),),
            ).fetchone()
            if supplier:
                supplier_id = supplier["id"]
        connection.execute(
            """UPDATE invoices SET supplier_id = ?, supplier_text = '', number = ?, invoice_date = ?, printed_total = ?,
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
                    (supplier_id, name_key(line.name)),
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
            """SELECT invoice_lines.*, products.name AS product_name,
                      products.name || ' · ' || products.unit AS product_label
               FROM invoice_lines LEFT JOIN products ON products.id = invoice_lines.product_id
               WHERE invoice_id = ? ORDER BY position""",
            (invoice_id,),
        ).fetchall()
        supplier = None
        if invoice["supplier_id"]:
            supplier = connection.execute(
                "SELECT name FROM suppliers WHERE id = ?", (invoice["supplier_id"],)
            ).fetchone()
        form = {
            "supplier_id": str(invoice["supplier_id"] or ""),
            "supplier_text": invoice["supplier_text"] or (supplier["name"] if supplier else "") or (
                extraction.get("supplier_name", "") if extraction else ""
            ),
            "number": invoice["number"] or (extraction.get("invoice_number", "") if extraction else ""),
            "invoice_date": invoice["invoice_date"] or (extraction.get("invoice_date", "") if extraction else ""),
            "printed_total": str(invoice["printed_total"] if invoice["printed_total"] is not None else (
                extraction.get("total", "") if extraction else ""
            )),
            "note": invoice["note"],
            "lines": [
                {
                    "printed_name": line["printed_name"],
                    "printed_unit": line["printed_unit"],
                    "product_id": str(line["product_id"] or ""),
                    "product_text": line["product_label"] or line["product_text"],
                    "quantity": line["quantity"] or "",
                    "unit_price": str(line["unit_price"] if line["unit_price"] is not None else ""),
                    "amount": str(line["amount"] if line["amount"] is not None else ""),
                    "ai": json.loads(line["ai_json"] or "{}"),
                    "ai_json": line["ai_json"] or "{}",
                }
                for line in lines
            ],
        }
        if not form["lines"]:
            form["lines"] = [{"printed_name": "", "printed_unit": "", "product_id": "",
                               "product_text": "", "quantity": "", "unit_price": "", "amount": "", "ai": {}, "ai_json": "{}"}]
        warnings = _invoice_warnings(connection, invoice)
        return {
            "invoice": invoice,
            "extraction": extraction,
            "requires_overwrite_confirmation": _requires_overwrite_confirmation(invoice, lines),
            "lines": lines,
            "form": form,
            "errors": {},
            "warnings": warnings,
        }
    finally:
        connection.close()


def submitted_review_data(settings: Settings, invoice_id: str, form: dict, errors: dict):
    data = review_data(settings, invoice_id)
    if data is not None:
        data["form"] = form
        data["errors"] = errors
    return data


def parse_review_form(form_data) -> tuple[dict, dict]:
    values = {
        "supplier_id": form_data.get("supplier_id", "").strip(),
        "supplier_text": form_data.get("supplier_text", "").strip(),
        "number": form_data.get("number", "").strip(),
        "invoice_date": form_data.get("invoice_date", "").strip(),
        "printed_total": form_data.get("printed_total", "").strip(),
        "note": form_data.get("note", "").strip(),
        "lines": [],
    }
    errors = {}
    if values["invoice_date"]:
        try:
            parsed_date = date.fromisoformat(values["invoice_date"])
            if parsed_date.isoformat() != values["invoice_date"]:
                raise ValueError
        except ValueError:
            errors["invoice_date"] = "Nhập ngày hóa đơn hợp lệ."
    if values["printed_total"]:
        try:
            values["printed_total_value"] = parse_money(values["printed_total"])
        except ValueError as error:
            errors["printed_total"] = str(error)
    else:
        values["printed_total_value"] = None
    raw_columns = {
        key: form_data.getlist(f"line_{key}")
        for key in ("printed_name", "printed_unit", "product_id", "product_text", "quantity", "unit_price", "amount", "ai_json")
    }
    max_lines = max((len(column) for column in raw_columns.values()), default=0)
    for index in range(max_lines):
        raw = {key: column[index] if index < len(column) else "" for key, column in raw_columns.items()}
        line = {key: value.strip() for key, value in raw.items()}
        try:
            ai_values = json.loads(line["ai_json"] or "{}")
            line["ai_json"] = ExtractedLine.model_validate(ai_values).model_dump_json()
            line["ai"] = json.loads(line["ai_json"])
        except (ValueError, TypeError):
            line["ai_json"] = "{}"
            line["ai"] = {}
        quantity = price = amount = None
        if line["quantity"]:
            try:
                quantity = parse_quantity(line["quantity"])
            except ValueError as error:
                errors[f"lines.{index}.quantity"] = str(error)
        if line["unit_price"]:
            try:
                price = parse_money(line["unit_price"])
            except ValueError as error:
                errors[f"lines.{index}.unit_price"] = str(error)
        if line["amount"]:
            try:
                amount = parse_money(line["amount"])
            except ValueError as error:
                errors[f"lines.{index}.amount"] = str(error)
        line.update(quantity_value=quantity, unit_price_value=price, amount_value=amount)
        if line["product_id"]:
            try:
                line["product_id_value"] = int(line["product_id"])
            except ValueError:
                errors[f"lines.{index}.product_id"] = "Chọn sản phẩm trong danh sách gợi ý."
        else:
            line["product_id_value"] = None
        values["lines"].append(line)
    return values, errors


def save_draft(settings: Settings, invoice_id: str, values: dict) -> bool:
    connection = connect_database(settings.data_dir)
    try:
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute(
            "SELECT status FROM invoices WHERE id = ?", (invoice_id,)
        ).fetchone()
        if current is None or current["status"] != "draft":
            connection.rollback()
            return False
        supplier_id = _existing_id(connection, "suppliers", values["supplier_id"])
        connection.execute(
            """UPDATE invoices SET supplier_id = ?, supplier_text = ?, number = ?, invoice_date = ?,
               printed_total = ?, note = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?""",
            (supplier_id, values["supplier_text"], values["number"], values["invoice_date"] or None,
             values["printed_total_value"], values["note"], invoice_id),
        )
        connection.execute("DELETE FROM invoice_lines WHERE invoice_id = ?", (invoice_id,))
        for index, line in enumerate(values["lines"]):
            if not any(line[key] for key in ("printed_name", "printed_unit", "product_id", "product_text", "quantity", "unit_price", "amount")):
                continue
            product_id = _existing_id(connection, "products", line["product_id"])
            connection.execute(
                """INSERT INTO invoice_lines
                   (invoice_id, position, printed_name, printed_unit, product_id, product_text,
                    quantity, unit_price, amount, ai_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (invoice_id, index, line["printed_name"], line["printed_unit"], product_id,
                 line["product_text"], line["quantity_value"], line["unit_price_value"],
                 line["amount_value"], line.get("ai_json", "{}")),
            )
        connection.commit()
        return True
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def commit_draft(settings: Settings, invoice_id: str) -> dict:
    connection = connect_database(settings.data_dir)
    errors = {}
    try:
        connection.execute("BEGIN IMMEDIATE")
        invoice = connection.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if invoice is None or invoice["status"] != "draft":
            connection.rollback()
            return {"invoice": "Chỉ có thể ghi nhận nháp."}
        if not invoice["supplier_id"]:
            errors["supplier_id"] = "Chọn nhà cung cấp."
        if not invoice["invoice_date"]:
            errors["invoice_date"] = "Nhập ngày hóa đơn."
        lines = connection.execute(
            "SELECT * FROM invoice_lines WHERE invoice_id = ? ORDER BY position", (invoice_id,)
        ).fetchall()
        if not lines:
            errors["lines"] = "Thêm ít nhất một dòng hàng."
        for index, line in enumerate(lines):
            if not line["product_id"]:
                errors[f"lines.{index}.product_id"] = "Chọn sản phẩm."
            if line["quantity"] is None:
                errors[f"lines.{index}.quantity"] = "Nhập số lượng."
            if line["amount"] is None and line["quantity"] is not None and line["unit_price"] is not None:
                try:
                    amount = calculate_amount(line["quantity"], line["unit_price"])
                except ValueError as error:
                    errors[f"lines.{index}.amount"] = str(error)
                else:
                    connection.execute("UPDATE invoice_lines SET amount = ? WHERE id = ?", (amount, line["id"]))
            if line["amount"] is None and (line["quantity"] is None or line["unit_price"] is None):
                errors[f"lines.{index}.amount"] = "Nhập thành tiền hoặc đủ số lượng và đơn giá để tự tính."
        if errors:
            connection.commit()
            return errors
        connection.execute(
            "UPDATE invoices SET status = 'committed', committed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (invoice_id,),
        )
        for line in lines:
            if line["printed_name"]:
                connection.execute(
                    """INSERT INTO product_aliases(supplier_id, printed_key, product_id)
                       VALUES (?, ?, ?) ON CONFLICT(supplier_id, printed_key)
                       DO UPDATE SET product_id = excluded.product_id""",
                    (invoice["supplier_id"], name_key(line["printed_name"]), line["product_id"]),
                )
        connection.commit()
        return {}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _existing_id(connection, table: str, value: str):
    if not value:
        return None
    if table not in {"suppliers", "products"}:
        raise ValueError("Unsupported catalog table")
    row = connection.execute(f"SELECT id FROM {table} WHERE id = ?", (value,)).fetchone()
    return row["id"] if row else None


def create_supplier(settings: Settings, name: str) -> dict:
    name = " ".join(name.split()).strip()
    if not name:
        raise ValueError("Nhập tên nhà cung cấp.")
    key = name_key(name)
    connection = connect_database(settings.data_dir)
    try:
        connection.execute(
            "INSERT OR IGNORE INTO suppliers(name, name_key, created_at) VALUES (?, ?, CURRENT_TIMESTAMP)",
            (name, key),
        )
        connection.commit()
        row = connection.execute("SELECT id, name FROM suppliers WHERE name_key = ?", (key,)).fetchone()
        return {"id": row["id"], "label": row["name"]}
    finally:
        connection.close()


def create_product(settings: Settings, name: str, unit: str) -> dict:
    name, unit = " ".join(name.split()).strip(), " ".join(unit.split()).strip()
    if not name or not unit:
        raise ValueError("Nhập tên sản phẩm và đơn vị tính.")
    key = product_key(name, unit)
    connection = connect_database(settings.data_dir)
    try:
        connection.execute(
            "INSERT OR IGNORE INTO products(name, unit, name_key, created_at) VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
            (name, unit, key),
        )
        connection.commit()
        row = connection.execute("SELECT id, name, unit FROM products WHERE name_key = ?", (key,)).fetchone()
        return {"id": row["id"], "label": f"{row['name']} · {row['unit']}"}
    finally:
        connection.close()


def search_catalog(settings: Settings, kind: str, query: str) -> list[dict]:
    if kind == "suppliers":
        table, columns, label = "suppliers", "id, name", "name"
    elif kind == "products":
        table, columns, label = "products", "id, name, unit", "name || ' · ' || unit"
    else:
        raise ValueError("Unknown catalog")
    connection = connect_database(settings.data_dir)
    try:
        rows = connection.execute(
            f"SELECT {columns} FROM {table} WHERE {label} LIKE ? COLLATE NOCASE ORDER BY name LIMIT 20",
            (f"%{query.strip()}%",),
        ).fetchall()
        return [
            {"id": row["id"], "label": row["name"] if kind == "suppliers" else f"{row['name']} · {row['unit']}"}
            for row in rows
        ]
    finally:
        connection.close()


def _invoice_warnings(connection, invoice):
    warnings = []
    lines = connection.execute(
        "SELECT COALESCE(SUM(amount), 0) AS total FROM invoice_lines WHERE invoice_id = ?", (invoice["id"],)
    ).fetchone()
    if invoice["printed_total"] is not None and lines["total"] != invoice["printed_total"]:
        warnings.append({"kind": "total", "message": "Tổng dòng hàng khác tổng hóa đơn."})
    duplicate = None
    if invoice["supplier_id"] and invoice["number"]:
        duplicate = connection.execute(
            """SELECT id FROM invoices WHERE status = 'committed' AND id <> ?
               AND supplier_id = ? AND number = ? LIMIT 1""",
            (invoice["id"], invoice["supplier_id"], invoice["number"]),
        ).fetchone()
    if duplicate:
        warnings.append({"kind": "duplicate", "message": "Trùng số hóa đơn với hóa đơn đã ghi nhận.", "invoice_id": duplicate["id"]})
    return warnings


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
