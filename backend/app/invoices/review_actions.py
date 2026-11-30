"""Shared typed resolution used by the review center and chat."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints
from sqlalchemy import func, text, update

from app.invoices import business as b
from app.invoices import review as r
from app.invoices.business_schemas import Input, ItemInput, ProductInput, SupplierInput

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class SourceEvidence(Input):
    item_id: UUID
    run_id: UUID
    source_id: str = Field(pattern=r"^p[1-9][0-9]?(?:-r[1-9][0-9]{0,3})?$")
    field_name: Literal["product", "quantity", "unit_price", "amount"]


class Resolution(Input):
    action: Literal["resolve", "dismiss"] = "resolve"
    value: dict = Field(default_factory=dict, max_length=12)
    reason: Reason | None = None
    evidence: list[SourceEvidence] = Field(default_factory=list, max_length=100)
    create_product: ProductInput | None = None
    create_supplier: SupplierInput | None = None
    create_item: ItemInput | None = None
    commit_when_ready: bool = False


class Void(Input):
    confirm: Literal[True]
    reason: Reason


def apply_resolution(connection, key, body: Resolution, expected, actor, correlation):
    task = b.row(connection, r.TASKS, key)
    invoice = b.checked_row(connection, b.INVOICES, task["invoice_id"], expected)
    if body.commit_when_ready:
        connection.execute(text("SELECT pg_advisory_xact_lock(42004)"))
    # Invoice lock first, then task lock, matching the refresh path.
    task = b.row(connection, r.TASKS, key, locked=True)
    if task["invoice_version"] != expected or task["status"] != "pending":
        raise b.conflict("Mục kiểm tra đã thay đổi hoặc đã được xử lý.")
    code = task["issue_code"]
    before = invoice
    evidence = []
    patch = dict(body.value)
    creations = sum(value is not None for value in (body.create_product, body.create_supplier, body.create_item))
    if creations > 1 or (creations and patch):
        raise b.invalid("Chỉ gửi một lựa chọn cho mỗi mục kiểm tra.")
    if code in {"duplicate", "adjustment_policy", "initial_review"}:
        raise b.conflict("Mục này cần kiểm tra lại dữ liệu gốc và không thể bỏ qua.")
    if body.action == "dismiss":
        if task["severity"] == "blocker" or not body.reason or patch or creations or body.evidence:
            raise b.conflict("Không thể bỏ qua mục bắt buộc.")
    elif code == "source_confirmation":
        if not body.reason or patch or creations:
            raise b.invalid("Hãy mô tả dữ liệu đã kiểm tra trên ảnh gốc.")
        evidence = r.map_evidence(connection, invoice, body.evidence, task["context"])
    else:
        if body.evidence:
            raise b.invalid("Chỉ đính nguồn trong mục đối chiếu ảnh.")
        if code == "product" and body.create_product:
            product = b.save_catalog(connection, "products", body.create_product.model_dump(), actor, correlation)
            patch = {"product_id": product["id"], "supplier_product_id": None}
        elif code == "supplier" and body.create_supplier:
            supplier = b.save_catalog(connection, "suppliers", body.create_supplier.model_dump(), actor, correlation)
            patch = {"supplier_id": supplier["id"]}
        elif code == "lines" and body.create_item:
            b.save_item(connection, invoice, body.create_item, actor, correlation)
            invoice = b.update_version(connection, b.INVOICES, invoice, {})
        elif creations:
            raise b.invalid("Danh mục cần tạo không phù hợp với câu hỏi.")
        if not (code == "lines" and body.create_item):
            invoice = r.revise(connection, invoice, task, patch, actor, correlation)
        if any(issue["issue_key"] == task["issue_key"] for issue in r.issues(
            connection, invoice, r.items_for(connection, invoice["id"])
        )):
            raise b.invalid("Giá trị đã nhập chưa giải quyết mục kiểm tra này.")
    result = b.result_row(connection, update(r.TASKS).where(r.TASKS.c.id == key).values(
        status="dismissed" if body.action == "dismiss" else "resolved", resolved_at=func.now(),
        resolution=b.wire({"reason": body.reason, "value": patch, "evidence": evidence,
                           "previous_version": before["version"], "invoice_version": invoice["version"]}),
    ), r.TASKS)
    b.audit(connection, r.TASKS, result["status"], actor, correlation, task, result)
    blockers = r.synchronize(connection, invoice)
    if not blockers:
        if body.commit_when_ready:
            invoice, blockers = r.publish(connection, invoice, actor, correlation)
        elif invoice["status"] != "ready":
            invoice = r.transition(connection, invoice, "ready", actor, correlation)
    payload = b.wire({"version": invoice["version"], "status": invoice["status"], "invoice_id": invoice["id"],
                      "resolved": result, "blockers": blockers})
    return payload
