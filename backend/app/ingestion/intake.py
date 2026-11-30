"""Authenticated document grouping and durable intake."""

import hashlib
import json
import re
from asyncio import Lock
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from app.invoices import business as b
from app.ingestion import processing as queue
from app.conversation.chat import add_upload, owned_session
from app.invoices.business_routes import IMAGE_TYPES, image_details, pagination
from app.invoices.business_schemas import InvoiceInput
from app.core.storage import MAX_ORIGINAL_BYTES

MAX_BATCH = 48 * 1024 * 1024


class PageSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    file_index: int = Field(ge=0, le=9)
    crop_bbox: tuple[int, int, int, int] | None = None
    rotation: Literal[0, 90, 180, 270] = 0


class Grouping(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    groups: list[Annotated[list[PageSpec], Field(min_length=1, max_length=10)]] = Field(min_length=1, max_length=10)
    vision_consent: bool = False


class Retry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    vision_consent: bool = False


def idempotency(request):
    key = request.headers.get("idempotency-key", "")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,100}", key):
        raise b.BusinessError(400, "idempotency_key_required", "Thiếu mã yêu cầu hợp lệ.")
    return key


def prepare(storage, files, grouping):
    prepared = []
    for file in files:
        if not isinstance(file, UploadFile) or file.content_type not in IMAGE_TYPES.values():
            raise b.BusinessError(415, "unsupported_image", "Chỉ hỗ trợ JPEG, PNG và WebP.")
        if not file.size or file.size > MAX_ORIGINAL_BYTES:
            raise b.BusinessError(413, "image_too_large", "Mỗi ảnh phải có dữ liệu và tối đa 12 MiB.")
        width, height = image_details(file.file, file.content_type)
        digest = hashlib.file_digest(file.file, "sha256").hexdigest()
        file.file.seek(0)
        prepared.append({"storage_key": digest, "sha256": digest, "mime_type": file.content_type,
                         "size_bytes": file.size, "width": width, "height": height,
                         "original_filename": (file.filename or "invoice").replace("\x00", "")[:255]})
    used = set()
    signatures = set()
    for group in grouping.groups:
        for page in group:
            if page.file_index >= len(files):
                raise b.invalid("Nhóm tham chiếu ảnh không có trong yêu cầu.")
            used.add(page.file_index)
            source = prepared[page.file_index]
            if page.crop_bbox:
                x0, y0, x1, y1 = page.crop_bbox
                if not (0 <= x0 < x1 <= source["width"] and 0 <= y0 < y1 <= source["height"]):
                    raise b.invalid("Vùng cắt nằm ngoài ảnh gốc.")
            signature = (source["sha256"], page.crop_bbox)
            if signature in signatures:
                raise b.invalid("Một ảnh hoặc vùng cắt được dùng lặp lại trong yêu cầu.")
            signatures.add(signature)
    if used != set(range(len(files))):
        raise b.invalid("Hãy xếp tất cả ảnh vào các nhóm hóa đơn.")
    digest = hashlib.sha256(json.dumps(
        [grouping.model_dump(mode="json"), [asset["sha256"] for asset in prepared]], sort_keys=True
    ).encode()).hexdigest()
    return prepared, digest


def build_intake(database, storage, require_session, require_write, image_slot: Lock):
    router = APIRouter(prefix="/api", dependencies=[Depends(require_session)])
    Write = Annotated[str, Depends(require_write)]

    def persist(files, grouping, key, actor, correlation, session_id, caption):
        assets, digest = prepare(storage, files, grouping)
        if session_id:
            digest = hashlib.sha256(json.dumps([digest, str(session_id), caption]).encode()).hexdigest()
        # Check for previous completion before installing identical blobs.
        with database.connect() as connection:
            if session_id:
                owned_session(connection, session_id, actor)
            replay = connection.execute(text("SELECT * FROM upload_requests WHERE idempotency_key = :key"),
                                        {"key": key}).mappings().one_or_none()
        if replay:
            if replay["request_digest"] != digest:
                raise b.conflict("Mã yêu cầu đã được dùng cho nội dung khác.")
            return replay["response"]
        for file, asset in zip(files, assets, strict=True):
            if storage.store_original(file.file) != asset["sha256"]:
                raise RuntimeError("staged image changed")
        with database.begin() as connection:
            queue.admit(connection, len(grouping.groups))
            session = owned_session(connection, session_id, actor, locked=True) if session_id else None
            ids = []
            for asset in assets:
                connection.execute(pg_insert(b.ASSETS).values(**asset).on_conflict_do_nothing(
                    index_elements=[b.ASSETS.c.sha256]))
                ids.append(connection.scalar(select(b.ASSETS.c.id).where(b.ASSETS.c.sha256 == asset["sha256"])))
            results = []
            for index, group in enumerate(grouping.groups):
                invoice = b.save_invoice(connection, InvoiceInput().model_dump(), actor, correlation)
                for number, page in enumerate(group, 1):
                    linked = b.result_row(connection, insert(b.PAGES).values(
                        invoice_id=invoice["id"], asset_id=ids[page.file_index], page_number=number,
                        rotation=page.rotation, crop_bbox=list(page.crop_bbox) if page.crop_bbox else None), b.PAGES)
                    b.audit(connection, b.PAGES, "attach", actor, correlation, after=linked)
                job = queue.enqueue(connection, invoice, f"upload:{key}:{index}", grouping.vision_consent, actor, correlation)
                results.append({"invoice_id": str(invoice["id"]), "job_id": str(job["id"])})
            response = {"asset_ids": [str(item) for item in ids], "documents": results}
            if session:
                response["chat"] = add_upload(connection, session, caption, [
                    {**asset, "id": asset_id} for asset, asset_id in zip(assets, ids, strict=True)
                ], results)
            connection.execute(text("INSERT INTO upload_requests VALUES (:key,:digest,CAST(:response AS jsonb),now())"),
                               {"key": key, "digest": digest, "response": json.dumps(response)})
        return response

    @router.post("/assets/upload", status_code=202)
    async def upload(request: Request, actor: Write, chat_session_id: UUID | None = None):
        key = idempotency(request)
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 9:
            raise b.BusinessError(411, "length_required", "Thiếu kích thước yêu cầu tải ảnh.")
        if int(length) > MAX_BATCH + 131072:
            raise b.BusinessError(413, "upload_too_large", "Tổng dung lượng ảnh vượt quá 48 MiB.")
        if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
            raise b.BusinessError(415, "multipart_required", "Cần gửi ảnh theo biểu mẫu tải lên.")
        if image_slot.locked():
            raise b.BusinessError(429, "image_slot_busy", "Đang xử lý một lượt tải ảnh khác.")
        async with image_slot:
            async with request.form(max_files=10, max_fields=2, max_part_size=65536) as form:
                files = form.getlist("files")
                if any(name not in {"files", "groups", "text"} for name in form) or not 1 <= len(files) <= 10:
                    raise b.invalid("Hãy chọn từ 1 đến 10 ảnh và nhóm chúng thành hóa đơn.")
                caption = form.get("text", "")
                if not isinstance(caption, str) or len(caption) > 4000 or (caption and not chat_session_id):
                    raise b.invalid("Ghi chú tải ảnh không hợp lệ.")
                raw = form.get("groups")
                try:
                    grouping = (Grouping.model_validate_json(raw) if isinstance(raw, str) else
                                Grouping(groups=[[PageSpec(file_index=0)]]) if len(files) == 1 else None)
                except ValidationError:
                    raise b.invalid("Thông tin nhóm ảnh không hợp lệ.") from None
                if grouping is None:
                    raise b.conflict("Hãy xác nhận nhóm và thứ tự trang trước khi tải nhiều ảnh.")
                if sum((file.size or 0) for file in files if isinstance(file, UploadFile)) > MAX_BATCH:
                    raise b.BusinessError(413, "upload_too_large", "Tổng dung lượng ảnh vượt quá 48 MiB.")
                return await run_in_threadpool(persist, files, grouping, key, actor, UUID(request.state.request_id),
                                               chat_session_id, caption.strip())

    @router.post("/invoices/{invoice_id}/retry", status_code=202)
    def retry(invoice_id: UUID, body: Retry, request: Request, actor: Write):
        key = "retry:" + idempotency(request)
        version = b.required_version(request.headers.get("if-match"))
        with database.begin() as connection:
            queue.admit(connection, 0)
            replay = connection.execute(select(queue.JOBS).where(queue.JOBS.c.idempotency_key == key)).mappings().one_or_none()
            if replay:
                if (replay["invoice_id"] != invoice_id or replay["payload"]["request_version"] != version
                        or replay["payload"]["vision_consent"] != body.vision_consent):
                    raise b.conflict("Mã yêu cầu đã được dùng cho nội dung khác.")
                return {"job_id": str(replay["id"]), "invoice_id": str(invoice_id)}
            invoice = b.row(connection, b.INVOICES, invoice_id, locked=True)
            if invoice["version"] != version:
                raise b.BusinessError(412, "stale_version", "Dữ liệu đã thay đổi. Hãy tải lại trước khi xử lý.")
            if invoice["status"] not in {"needs_review", "ready", "failed"}:
                raise b.conflict("Chỉ xử lý lại hóa đơn nháp hoặc đã lỗi.")
            queue.admit(connection, 1)
            job = queue.enqueue(connection, invoice, key, body.vision_consent, actor, UUID(request.state.request_id))
        return {"job_id": str(job["id"]), "invoice_id": str(invoice_id)}

    @router.get("/jobs")
    def jobs(invoice_id: UUID | None = None, cursor: UUID | None = None, limit: int = Query(50, ge=1, le=100)):
        statement = select(*(field for field in queue.JOBS.c if field.name not in {"payload", "idempotency_key", "lease_token"}))
        if invoice_id:
            statement = statement.where(queue.JOBS.c.invoice_id == invoice_id)
        with database.connect() as connection:
            return pagination(connection, statement, queue.JOBS.c.id, cursor, limit)

    @router.get("/invoices/{invoice_id}/extraction")
    def extraction(invoice_id: UUID, cursor: UUID | None = None, limit: int = Query(10, ge=1, le=20)):
        with database.connect() as connection:
            b.row(connection, b.INVOICES, invoice_id)
            return pagination(connection, select(queue.RUNS).where(queue.RUNS.c.invoice_id == invoice_id),
                              queue.RUNS.c.id, cursor, limit)

    @router.get("/jobs/{job_id}/ocr")
    def ocr(job_id: UUID):
        with database.connect() as connection:
            b.row(connection, queue.JOBS, job_id)
            return b.wire([dict(row) for row in connection.execute(
                select(queue.OCR).where(queue.OCR.c.job_id == job_id).order_by(queue.OCR.c.page_number)).mappings()])

    return router
