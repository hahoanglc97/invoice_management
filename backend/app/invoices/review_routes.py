"""Owner-scoped review, resolution, publication, and void routes."""

import hashlib
import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text

from app.invoices import business as b
from app.invoices import review as r
from app.invoices.business_routes import pagination, stamp
from app.invoices.review_actions import Resolution, Void, apply_resolution
from app.ingestion.intake import idempotency

def request_identity(connection, request, operation, key, version, body):
    token = idempotency(request)
    digest = hashlib.sha256(json.dumps(
        [str(key), version, body], sort_keys=True, separators=(",", ":")
    ).encode()).hexdigest()
    connection.execute(text("SELECT pg_advisory_xact_lock(42005, hashtext(:key))"), {"key": operation + ":" + token})
    previous = connection.execute(text("""
        SELECT request_digest, response FROM review_requests WHERE operation=:operation AND idempotency_key=:key
    """), {"operation": operation, "key": token}).mappings().one_or_none()
    if previous and previous["request_digest"] != digest:
        raise b.conflict("Mã yêu cầu đã được dùng cho một thao tác khác.")
    return token, digest, (previous["response"] if previous else None)


def remember(connection, operation, token, digest, payload):
    connection.execute(text("""
        INSERT INTO review_requests(operation,idempotency_key,request_digest,response)
        VALUES (:operation,:key,:digest,CAST(:response AS jsonb))
    """), {"operation": operation, "key": token, "digest": digest, "response": json.dumps(payload)})


def build_review_router(database, require_session, require_write):
    router = APIRouter(prefix="/api", dependencies=[Depends(require_session)])
    Write = Annotated[str, Depends(require_write)]

    def version(request):
        return b.required_version(request.headers.get("if-match"))

    def correlation(request):
        return UUID(request.state.request_id)

    @router.get("/resolution/products")
    def products(supplier_id: UUID | None = None, name: str | None = Query(None, max_length=200),
                 code: str | None = Query(None, max_length=200), barcode: str | None = Query(None, max_length=80)):
        with database.connect() as connection:
            return {"items": r.product_candidates(connection, supplier_id, name, code, barcode)}

    @router.get("/resolution/suppliers")
    def suppliers(name: str = Query(min_length=1, max_length=200)):
        with database.connect() as connection:
            return {"items": r.supplier_candidates(connection, name)}

    @router.get("/reviews")
    def reviews(invoice_id: UUID | None = None,
                status: Literal["pending", "resolved", "dismissed", "superseded"] = "pending",
                severity: Literal["blocker", "warning"] | None = None,
                cursor: UUID | None = None, limit: int = Query(50, ge=1, le=100)):
        statement = select(r.TASKS, b.INVOICES.c.invoice_number).join(
            b.INVOICES, b.INVOICES.c.id == r.TASKS.c.invoice_id).where(r.TASKS.c.status == status)
        if status == "pending":
            statement = statement.where(r.TASKS.c.invoice_version == b.INVOICES.c.version,
                                        b.INVOICES.c.status.in_(["needs_review", "ready"]))
        if invoice_id:
            statement = statement.where(r.TASKS.c.invoice_id == invoice_id)
        if severity:
            statement = statement.where(r.TASKS.c.severity == severity)
        with database.connect() as connection:
            return pagination(connection, statement, r.TASKS.c.id, cursor, limit)

    @router.post("/invoices/{key}/review")
    def prepare(key: UUID, request: Request, response: Response, actor: Write):
        with database.begin() as connection:
            invoice = b.checked_row(connection, b.INVOICES, key, version(request))
            blockers = r.synchronize(connection, invoice)
            status = "needs_review" if blockers else "ready"
            if invoice["status"] != status:
                invoice = r.transition(connection, invoice, status, actor, correlation(request))
        return stamp(response, {"version": invoice["version"], "status": invoice["status"], "blockers": blockers})

    @router.post("/reviews/{key}/resolve")
    def resolve(key: UUID, body: Resolution, request: Request, response: Response, actor: Write):
        expected = version(request)
        with database.begin() as connection:
            token, digest, replay = request_identity(connection, request, "resolve", key, expected, body.model_dump(mode="json"))
            if replay is not None:
                return stamp(response, replay)
            payload = apply_resolution(connection, key, body, expected, actor, correlation(request))
            remember(connection, "resolve", token, digest, payload)
        return stamp(response, payload)

    @router.post("/invoices/{key}/commit")
    def commit(key: UUID, request: Request, response: Response, actor: Write):
        expected = version(request)
        with database.begin() as connection:
            token, digest, replay = request_identity(connection, request, "commit", key, expected, None)
            if replay is not None:
                return stamp(response, replay)
            invoice = b.checked_row(connection, b.INVOICES, key, expected)
            invoice, blockers = r.publish(connection, invoice, actor, correlation(request))
            if not blockers:
                remember(connection, "commit", token, digest, b.wire(invoice))
        if blockers:
            return JSONResponse(status_code=409, content={"error": {
                "code": "review_blocked", "message": "Còn mục bắt buộc cần kiểm tra.",
                "request_id": request.state.request_id,
                "field_errors": [{"path": task["field_path"], "code": task["issue_code"], "message": task["question"]}
                                 for task in blockers],
            }})
        return stamp(response, invoice)

    @router.post("/invoices/{key}/void")
    def void(key: UUID, body: Void, request: Request, response: Response, actor: Write):
        expected = version(request)
        with database.begin() as connection:
            token, digest, replay = request_identity(connection, request, "void", key, expected, body.model_dump(mode="json"))
            if replay is not None:
                return stamp(response, replay)
            invoice = b.row(connection, b.INVOICES, key, locked=True)
            if invoice["version"] != expected:
                raise b.BusinessError(412, "stale_version", "Hóa đơn đã thay đổi. Hãy tải lại.")
            if invoice["status"] != "committed":
                raise b.conflict("Chỉ có thể hủy ghi nhận hóa đơn đã ghi nhận.")
            after = r.transition(connection, invoice, "voided", actor, correlation(request),
                                 version=expected + 1, void_reason=body.reason, voided_at=func.now())
            remember(connection, "void", token, digest, b.wire(after))
        return stamp(response, after)

    @router.get("/invoices/{key}/evidence")
    def evidence(key: UUID):
        with database.connect() as connection:
            b.row(connection, b.INVOICES, key)
            return b.wire([dict(row) for row in connection.execute(select(r.EVIDENCE).where(
                r.EVIDENCE.c.invoice_id == key).order_by(r.EVIDENCE.c.id).limit(100)).mappings()])

    return router
