"""Draft resolution and the single official publication service."""

import hashlib
import json
import unicodedata
from collections import defaultdict
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, insert, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.invoices import business as b
from app.invoices.business_schemas import InvoiceInput, ItemInput
from app.ingestion.processing import JOBS, OCR, RUNS

TASKS = b.resource("review_tasks", "invoice_id invoice_version issue_key issue_code field_path question severity "
                   "candidates context status resolution created_at resolved_at", "candidates context resolution")
EVIDENCE = b.resource("item_evidence", "invoice_id invoice_item_id extraction_run_id asset_id invoice_page_id "
                      "field_name source_id bbox created_at", "bbox")


def items_for(connection, invoice_id):
    return [dict(row) for row in connection.execute(select(b.ITEMS).where(
        b.ITEMS.c.invoice_id == invoice_id).order_by(b.ITEMS.c.line_number)).mappings()]


def supplier_candidates(connection, name):
    if not name:
        return []
    return b.wire([dict(row) for row in connection.execute(text("""
        SELECT id, name, tax_code, CASE WHEN normalized_name = lower(unaccent(:name))
                    THEN 'exact_name' ELSE 'supplier_alias' END AS match_type
        FROM suppliers WHERE is_active AND (
            normalized_name = lower(unaccent(:name)) OR EXISTS (
                SELECT 1 FROM jsonb_array_elements_text(aliases) AS alias
                WHERE lower(unaccent(alias)) = lower(unaccent(:name))
            )
        ) ORDER BY match_type, id LIMIT 12
    """), {"name": name.strip()}).mappings()])


def product_candidates(connection, supplier_id=None, name=None, code=None, barcode=None):
    return b.wire([dict(row) for row in connection.execute(text("""
        WITH candidates AS (
            SELECT p.id, m.id AS mapping_id, m.product_unit_id AS unit_id,
                CASE WHEN CAST(:code AS text) IS NOT NULL AND m.normalized_code = lower(unaccent(:code))
                THEN 2 ELSE 3 END AS rank, 1.0 AS score
            FROM supplier_products m JOIN products p ON p.id = m.product_id
            WHERE m.supplier_id = CAST(:supplier AS uuid) AND m.retired_at IS NULL
                AND m.verification_status = 'verified' AND p.is_active
                AND ((CAST(:code AS text) IS NOT NULL AND m.normalized_code = lower(unaccent(:code)))
                  OR (CAST(:name AS text) IS NOT NULL AND m.normalized_name = lower(unaccent(:name))))
            UNION ALL
            SELECT p.id, NULL, u.id, 1, 1.0 FROM product_units u JOIN products p ON p.id = u.product_id
            WHERE u.barcode = :barcode AND u.is_active AND u.verification_status = 'verified' AND p.is_active
            UNION ALL
            SELECT p.id, NULL, NULL,
                CASE WHEN p.normalized_name = lower(unaccent(:name)) THEN 4 ELSE 5 END,
                similarity(p.normalized_name, lower(unaccent(:name)))
            FROM products p WHERE p.is_active AND CAST(:name AS text) IS NOT NULL AND (p.normalized_name % lower(unaccent(:name)))
        ), ranked AS (
            SELECT DISTINCT ON (id) * FROM candidates ORDER BY id, rank, score DESC, mapping_id, unit_id
        )
        SELECT p.id, p.canonical_name, p.brand, p.variant, p.net_content, p.content_unit, p.base_unit,
               r.mapping_id, r.unit_id, r.rank
        FROM ranked r JOIN products p ON p.id=r.id ORDER BY r.rank, r.score DESC, p.id LIMIT 12
    """), {"supplier": supplier_id, "name": name, "code": code, "barcode": barcode}).mappings()])


def observed_name(run, field):
    entry = (run or {}).get("normalized_response", {}).get(field) or {}
    return entry.get("value") if entry.get("basis") == "observed" else None


def proposed_lines(connection, runs, supplier_id):
    candidates = []
    for run in runs:
        for index, line in enumerate(run["normalized_response"].get("items", [])[:10], 1):
            source = lambda key: observed_name({"normalized_response": line}, key)
            name, code = source("name"), source("code")
            if not name and not code:
                continue
            quantities = [{"quantity": part["amount"].get("parsed_decimal"),
                           "raw_unit": part["unit"].get("value") if part["unit"].get("basis") == "observed" else None}
                          for part in line.get("quantities", [])[:12]]
            candidates.append({
                "id": f'{run["id"]}:{index}', "line_number": index, "raw_product_name": name,
                "raw_product_code": code, "raw_packaging": source("packaging"),
                "raw_quantities": quantities,
                "printed_unit_price": line["unit_price"].get("parsed_decimal"),
                "printed_line_amount": line["line_amount"].get("parsed_decimal"),
                "suggestions": product_candidates(connection, supplier_id, name, code)[:4],
                "method": run["extraction_method"],
            })
            if len(candidates) == 12:
                return candidates
    return candidates


def latest_runs(connection, invoice_id):
    job_id = connection.scalar(select(JOBS.c.id).where(
        JOBS.c.invoice_id == invoice_id, JOBS.c.status == "completed",
    ).order_by(JOBS.c.invoice_version.desc()).limit(1))
    if not job_id:
        return []
    return [dict(row) for row in connection.execute(select(RUNS).where(
        RUNS.c.invoice_id == invoice_id,
        or_(RUNS.c.job_id == job_id, RUNS.c.findings.contains([{"code": "source_disagreement"}])),
    ).order_by(RUNS.c.created_at.desc()).limit(15)).mappings()]


def identity(invoice):
    number = invoice["invoice_number"]
    return " ".join(unicodedata.normalize("NFKC", number).casefold().split()) if number else None


def fingerprint(invoice, lines):
    if not all((invoice["supplier_id"], invoice["invoice_date"], invoice["total_amount"] is not None, lines)):
        return None
    if any(line["product_id"] is None or line["base_quantity"] is None or line["net_amount"] is None for line in lines):
        return None
    totals = defaultdict(lambda: [Decimal(0), Decimal(0)])
    for line in lines:
        entry = totals[str(line["product_id"])]
        entry[0] += line["base_quantity"]
        entry[1] += line["net_amount"]
    material = [str(invoice["supplier_id"]), invoice["invoice_date"].isoformat(), str(invoice["total_amount"]),
                sorted((product, str(qty), str(amount)) for product, (qty, amount) in totals.items())]
    return hashlib.sha256(json.dumps(material).encode()).hexdigest()


def duplicate_candidates(connection, invoice, lines):
    same_identity = ((b.INVOICES.c.supplier_id == invoice["supplier_id"]) &
                     (b.INVOICES.c.identity_key == identity(invoice))) if invoice["supplier_id"] and identity(invoice) else False
    digest = fingerprint(invoice, lines)
    exact = [dict(row) for row in connection.execute(select(
        b.INVOICES.c.id, b.INVOICES.c.invoice_number, b.INVOICES.c.invoice_date, b.INVOICES.c.status,
    ).where(b.INVOICES.c.id != invoice["id"], b.INVOICES.c.status.in_(["committed", "voided"]),
            or_(same_identity, b.INVOICES.c.fingerprint == digest if digest else False)).limit(12)).mappings()]
    if exact:
        return b.wire(exact)
    return b.wire([dict(row) for row in connection.execute(text("""
        SELECT DISTINCT i.id, i.invoice_number, i.invoice_date, i.status
        FROM invoice_pages current_page
        JOIN invoice_pages other ON current_page.asset_id = other.asset_id AND other.invoice_id <> current_page.invoice_id
        JOIN invoices i ON i.id = other.invoice_id AND i.status IN ('committed','voided')
        WHERE current_page.invoice_id = :id AND (
          current_page.crop_bbox IS NULL OR other.crop_bbox IS NULL OR (
            greatest((current_page.crop_bbox->>0)::integer,(other.crop_bbox->>0)::integer)
                < least((current_page.crop_bbox->>2)::integer,(other.crop_bbox->>2)::integer)
            AND greatest((current_page.crop_bbox->>1)::integer,(other.crop_bbox->>1)::integer)
                < least((current_page.crop_bbox->>3)::integer,(other.crop_bbox->>3)::integer)
          )
        ) LIMIT 12
    """), {"id": invoice["id"]}).mappings()])


def issues(connection, invoice, lines):
    result = []

    def add(code, path, question, candidates=None, context=None, severity="blocker"):
        result.append({"issue_key": code + ":" + path, "issue_code": code, "field_path": path,
                       "severity": severity, "question": question, "candidates": candidates or [],
                       "context": context or {}})

    remote = [run for run in latest_runs(connection, invoice["id"])
              if run["extraction_method"] != "local_ocr" and run["status"] == "completed"]
    if invoice["supplier_id"] is None:
        candidates = {row["id"]: row for run in remote
                      for row in supplier_candidates(connection, observed_name(run, "supplier_name"))}
        add("supplier", "supplier_id", "Nhà cung cấp nào đã phát hành hóa đơn?", list(candidates.values()))
    else:
        # Keep a catalog deactivation from racing a final validation.
        supplier = b.row(connection, b.SUPPLIERS, invoice["supplier_id"])
        if not supplier["is_active"]:
            add("supplier", "supplier_id", "Hãy chọn nhà cung cấp đang sử dụng.")
    if invoice["invoice_date"] is None:
        add("date", "invoice_date", "Ngày ghi trên hóa đơn là ngày nào?",
            list(dict.fromkeys(value for run in remote if (value := run["normalized_response"].get("parsed_date")))))
    if invoice["monetary_scale"] is None:
        add("scale", "monetary_scale", "Số tiền in dùng đồng hay nghìn đồng? Hãy xác nhận hệ số.")
    if not invoice["invoice_number"]:
        add("unnumbered", "invoice_number", "Chưa có số hóa đơn. Hãy đối chiếu nếu nguồn có ghi số.", severity="warning")
    if not lines:
        add("lines", "items", "Hãy nhập ít nhất một dòng hàng đã nhận.",
            proposed_lines(connection, remote, invoice["supplier_id"]))
    elif suggestions := proposed_lines(connection, remote, invoice["supplier_id"]):
        add("suggested_lines", "items", "Dòng hàng đề xuất để đối chiếu thêm.", suggestions, severity="warning")
    for line in lines:
        path = "items." + str(line["id"])
        product_id = line["product_id"]
        product = b.row(connection, b.PRODUCTS, product_id) if product_id else None
        mapping = b.row(connection, b.MAPPINGS, line["supplier_product_id"]) if line["supplier_product_id"] else None
        if (not product or not product["is_active"] or (mapping and (
            mapping["product_id"] != product_id or mapping["supplier_id"] != invoice["supplier_id"]
            or mapping["retired_at"] or mapping["verification_status"] != "verified"
        ))):
            add("product", path, "Hãy xác nhận sản phẩm, biến thể và mã nhà cung cấp.",
                product_candidates(connection, invoice["supplier_id"], line["raw_product_name"], line["raw_product_code"]))
        if not line["base_quantity"] or line["base_quantity"] <= 0:
            add("quantity", path, "Hãy xác nhận số lượng và quy cách của dòng hàng.")
        amount = line["net_amount"]
        raw = line["printed_line_amount"]
        scale = invoice["monetary_scale"]
        if (amount is None or amount != amount.to_integral_value()
                or (amount == 0 and not line["is_free_item"])
                or any(line[key] is not None and line[key] != line[key].to_integral_value()
                       for key in ("gross_amount", "discount_amount"))
                or (raw is not None and scale is not None and raw * scale not in (line["gross_amount"], amount))):
            add("amount", path, "Hãy kiểm tra giá trị dòng, chiết khấu và số tiền in. Hàng miễn phí cần xác nhận riêng.")
    net = [line["net_amount"] for line in lines]
    subtotal, total, adjustment = (invoice[key] for key in ("subtotal_amount", "total_amount", "adjustment_amount"))
    if (subtotal is None or total is None or adjustment is None or total != subtotal
            or (lines and None not in net and subtotal != sum(net))):
        add("totals", "totals", "Hãy đối chiếu tổng dòng hàng, tiền hàng và số tiền trên hóa đơn.")
    if adjustment not in (None, 0) or invoice["adjustment_details"]:
        add("adjustment_policy", "adjustment", "Hóa đơn có điều chỉnh chưa có chính sách xử lý. Giữ lại để đối chiếu.")
    if remote:
        conflicts = any(finding["code"] == "source_disagreement" for run in remote for finding in run["findings"])
        add("source_confirmation", "source", "Văn bản và ảnh không khớp. Hãy đối chiếu ảnh gốc và giải thích lựa chọn."
            if conflicts else "Hãy xác nhận dữ liệu đã đối chiếu với ảnh gốc.",
            context={"job_id": str(remote[0]["job_id"]), "run_ids": [str(run["id"]) for run in remote]})
    duplicates = duplicate_candidates(connection, invoice, lines)
    if duplicates:
        add("duplicate", "duplicate", "Có hóa đơn sổ mua trùng số, nội dung hoặc vùng ảnh. Cần xác minh trước khi ghi nhận.",
            duplicates)
    return result


def synchronize(connection, invoice, *, lines=None):
    key, version = invoice["id"], invoice["version"]
    base = (TASKS.c.invoice_id == key, TASKS.c.status == "pending")
    if invoice["status"] not in {"needs_review", "ready"}:
        connection.execute(update(TASKS).where(*base).values(status="superseded", resolved_at=func.now()))
        return []
    if lines is None:
        lines = items_for(connection, key)
    proposed = issues(connection, invoice, lines)
    proposed_keys = [issue["issue_key"] for issue in proposed]
    connection.execute(update(TASKS).where(*base, or_(
        TASKS.c.invoice_version != version, TASKS.c.issue_key.not_in(proposed_keys)
    )).values(status="superseded", resolved_at=func.now()))
    for issue in proposed:
        statement = pg_insert(TASKS).values(invoice_id=key, invoice_version=version, **issue)
        connection.execute(statement.on_conflict_do_update(
            index_elements=[TASKS.c.invoice_id, TASKS.c.invoice_version, TASKS.c.issue_key],
            set_={"question": issue["question"], "candidates": issue["candidates"], "context": issue["context"],
                  "status": "pending", "resolved_at": None},
            where=TASKS.c.status.in_(["pending", "superseded"]),
        ))
    return [dict(task) for task in connection.execute(select(TASKS).where(
        *base, TASKS.c.invoice_version == version, TASKS.c.severity == "blocker",
    ).order_by(TASKS.c.field_path)).mappings()]


def transition(connection, invoice, status, actor, correlation, **extra):
    after = b.result_row(connection, update(b.INVOICES).where(b.INVOICES.c.id == invoice["id"]).values(
        status=status, updated_at=func.now(), **extra
    ), b.INVOICES)
    b.audit(connection, b.INVOICES, status, actor, correlation, invoice, after)
    return after


def publish(connection, invoice, actor, correlation):
    # Serialize publication only; OCR and ordinary edits hold no global publication lock.
    connection.execute(text("SELECT pg_advisory_xact_lock(42004)"))
    lines = items_for(connection, invoice["id"])
    # Coordinate with catalog writes before evaluating active mappings and identities.
    if invoice["supplier_id"]:
        b.row(connection, b.SUPPLIERS, invoice["supplier_id"], locked=True)
    for product_id in sorted({line["product_id"] for line in lines if line["product_id"]}):
        b.row(connection, b.PRODUCTS, product_id, locked=True)
    blockers = synchronize(connection, invoice, lines=lines)
    if blockers:
        if invoice["status"] == "ready":
            invoice = transition(connection, invoice, "needs_review", actor, correlation)
        return invoice, blockers
    ready = invoice if invoice["status"] == "ready" else transition(connection, invoice, "ready", actor, correlation)
    save_confirmed_evidence(connection, ready)
    committed = transition(connection, ready, "committed", actor, correlation, committed_at=func.now(),
                           version=ready["version"] + 1, identity_key=identity(ready), fingerprint=fingerprint(ready, lines))
    return committed, []


def map_evidence(connection, invoice, specifications, context):
    observations = []
    run_ids = set(context.get("run_ids", []))
    for spec in specifications:
        if str(spec.run_id) not in run_ids:
            raise b.invalid("Nguồn trích xuất không thuộc lượt đối chiếu này.")
        item = b.row(connection, b.ITEMS, spec.item_id)
        run = b.row(connection, RUNS, spec.run_id)
        if item["invoice_id"] != invoice["id"] or run["invoice_id"] != invoice["id"]:
            raise b.invalid("Dòng hàng và nguồn phải thuộc hóa đơn hiện tại.")
        fields = []
        for line in run["normalized_response"].get("items", []):
            if spec.field_name == "quantity":
                fields.extend(part["amount"] for part in line.get("quantities", []))
            else:
                name = {"product": "name", "unit_price": "unit_price", "amount": "line_amount"}[spec.field_name]
                fields.append(line.get(name) or {})
        cited = [field for field in fields if field.get("basis") == "observed"
                 and spec.source_id in field.get("source_ids", [])]
        if not cited:
            raise b.invalid("Nguồn này không được dẫn cho trường đã chọn.")
        if spec.field_name == "quantity":
            printed = {Decimal(entry["quantity"]) for entry in item["raw_quantities"]}
            if not any(field.get("parsed_decimal") is None or Decimal(field["parsed_decimal"]) in printed for field in cited):
                raise b.invalid("Số lượng của nguồn đã chọn chưa khớp với dòng hàng.")
        job = b.row(connection, JOBS, run["job_id"])
        page_number = int(spec.source_id.split("-")[0][1:])
        page = next((entry for entry in job["payload"]["pages"] if entry["page_number"] == page_number), None)
        if not page:
            raise b.invalid("Trang nguồn không tồn tại.")
        actual_page = b.row(connection, b.PAGES, UUID(page["id"]))
        if actual_page["invoice_id"] != invoice["id"] or str(actual_page["asset_id"]) != page["asset_id"]:
            raise b.invalid("Trang nguồn đã được thay thế.")
        bbox = None
        if "-" in spec.source_id:
            ocr = connection.execute(select(OCR.c.structured_output).where(
                OCR.c.job_id == run["job_id"], OCR.c.page_number == page_number,
            )).scalar_one_or_none()
            bbox = next((entry["bbox"] for entry in (ocr or {}).get("rows", []) if entry["id"] == spec.source_id), None)
            if bbox is None or spec.source_id not in run["input_metadata"].get("source_ids", []):
                raise b.invalid("Không tìm thấy tọa độ OCR đã chọn.")
        elif spec.source_id not in run["input_metadata"].get("pages", []):
            raise b.invalid("Trang ảnh không có trong lượt trích xuất.")
        observations.append({"invoice_item_id": str(spec.item_id), "extraction_run_id": str(spec.run_id),
                             "asset_id": page["asset_id"], "invoice_page_id": page["id"],
                             "field_name": spec.field_name, "source_id": spec.source_id, "bbox": bbox})
    return observations


def save_confirmed_evidence(connection, invoice):
    resolution = connection.scalar(select(TASKS.c.resolution).where(
        TASKS.c.invoice_id == invoice["id"], TASKS.c.invoice_version == invoice["version"],
        TASKS.c.issue_code == "source_confirmation", TASKS.c.status == "resolved",
    ))
    for entry in (resolution or {}).get("evidence", []):
        connection.execute(insert(EVIDENCE).values(invoice_id=invoice["id"], **entry))


def revise(connection, invoice, task, patch, actor, correlation):
    code = task["issue_code"]
    header = {"supplier": {"supplier_id"}, "date": {"invoice_date"}, "scale": {"monetary_scale"},
              "totals": {"subtotal_amount", "total_amount", "adjustment_amount"}}
    item = {"product": {"product_id", "supplier_product_id"}, "quantity": {"raw_quantities"},
            "amount": {"gross_amount", "discount_amount", "is_free_item", "printed_line_amount"}}
    if code in header and patch and patch.keys() <= header[code]:
        return b.save_invoice(connection, b.changes(InvoiceInput, invoice, patch).model_dump(),
                              actor, correlation, before=invoice)
    if code in item and patch and patch.keys() <= item[code]:
        target = b.row(connection, b.ITEMS, UUID(task["field_path"].split(".")[1]))
        if target["invoice_id"] != invoice["id"]:
            raise b.invalid("Dòng hàng không thuộc hóa đơn.")
        b.save_item(connection, invoice, b.changes(ItemInput, target, patch), actor, correlation, before=target)
        return b.update_version(connection, b.INVOICES, invoice, {})
    raise b.invalid("Không thể dùng câu trả lời này cho mục kiểm tra đã chọn.")
