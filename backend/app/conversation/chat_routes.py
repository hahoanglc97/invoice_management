"""Authenticated chat HTTP and bounded server-sent events."""

import asyncio
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field, StringConstraints
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from app.invoices import business as b
from app.conversation import chat
from app.core.auth import get_session
from app.invoices.business_schemas import Input
from app.invoices.review_routes import remember, request_identity
from app.reporting import query_tools
from app.conversation import query_worker
from app.ingestion.worker_queue import notify_worker


class QuerySelection(Input):
    name: Annotated[str, StringConstraints(max_length=80)]
    arguments: dict = Field(max_length=12)


class SessionInput(Input):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] = "Cuộc trò chuyện mới"


class MessageInput(Input):
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] = ""
    invoice_id: UUID | None = None
    invoice_version: int | None = Field(default=None, ge=1, strict=True)
    review_task_ids: list[UUID] = Field(default_factory=list, max_length=10)
    asset_ids: list[UUID] = Field(default_factory=list, max_length=10)
    query: QuerySelection | None = None
    hosted_query: bool = Field(default=False, strict=True)


class Confirmation(Input):
    commit_when_ready: bool = Field(default=False, strict=True)


def build_chat_router(database, require_session, require_write):
    router = APIRouter(prefix="/api/chat", dependencies=[Depends(require_session)])
    Owner = Annotated[tuple, Depends(require_session)]
    Write = Annotated[str, Depends(require_write)]
    slots = asyncio.Semaphore(8)

    @router.post("/sessions", status_code=201)
    def create_session(body: SessionInput, actor: Write):
        with database.begin() as connection:
            user_id = connection.scalar(text("SELECT id FROM users WHERE username=:name"), {"name": actor})
            return b.wire(b.result_row(connection, insert(chat.SESSIONS).values(
                user_id=user_id, title=body.title), chat.SESSIONS))

    @router.get("/sessions")
    def sessions(identity: Owner, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=10000)):
        with database.connect() as connection:
            records = connection.execute(text("""
                SELECT id,title,created_at,updated_at FROM chat_sessions
                WHERE user_id=(SELECT id FROM users WHERE username=:username)
                ORDER BY updated_at DESC,id LIMIT :limit OFFSET :offset
            """), {"username": identity[1].username, "limit": limit + 1, "offset": offset}).mappings().all()
            return b.wire({"items": [dict(row) for row in records[:limit]],
                           "next_offset": offset + limit if len(records) > limit else None})

    @router.get("/sessions/{session_id}/messages")
    def messages(session_id: UUID, identity: Owner, before: int | None = Query(None, ge=1),
                 limit: int = Query(30, ge=1, le=50)):
        with database.connect() as connection:
            chat.owned_session(connection, session_id, identity[1].username)
            statement = select(chat.MESSAGES).where(chat.MESSAGES.c.chat_session_id == session_id)
            if before is not None:
                statement = statement.where(chat.MESSAGES.c.sequence < before)
            records = connection.execute(statement.order_by(chat.MESSAGES.c.sequence.desc()).limit(limit + 1)).mappings().all()
            return {"items": chat.hydrate(connection, records[:limit][::-1]),
                    "next_before": records[limit - 1]["sequence"] if len(records) > limit else None}

    @router.post("/sessions/{session_id}/messages", status_code=202)
    def post(session_id: UUID, body: MessageInput, request: Request, actor: Write):
        if not body.text and not body.asset_ids and not body.query:
            raise b.invalid("Hãy nhập tin nhắn hoặc đính kèm ảnh.")
        if body.query or body.hosted_query:
            if (body.invoice_id or body.invoice_version or body.review_task_ids or body.asset_ids
                    or (body.query and body.hosted_query) or (body.hosted_query and not 1 <= len(body.text) <= 1000)):
                raise b.invalid("Hãy gửi truy vấn riêng với mục đối chiếu và hình ảnh.")
        if body.review_task_ids and (not body.invoice_id or not body.invoice_version or not body.text
                                     or len(set(body.review_task_ids)) != len(body.review_task_ids)):
            raise b.invalid("Mục đối chiếu cần tin nhắn, hóa đơn và phiên bản cụ thể.")
        if body.invoice_version and not body.invoice_id:
            raise b.invalid("Thiếu hóa đơn cần đối chiếu.")
        payload = body.model_dump(mode="json")
        # Phase 5 idempotency records already exclude the later query options.
        if body.query is None:
            payload.pop("query")
        if not body.hosted_query:
            payload.pop("hosted_query")
        with database.begin() as connection:
            token, digest, replay = request_identity(connection, request, "chat_message", session_id, None, payload)
            session = chat.owned_session(connection, session_id, actor, locked=True)
            if replay is not None:
                return replay
            invoice = b.row(connection, b.INVOICES, body.invoice_id) if body.invoice_id else None
            if invoice and body.invoice_version is not None and invoice["version"] != body.invoice_version:
                raise b.BusinessError(412, "stale_version", "Hóa đơn đã thay đổi. Hãy tải lại trước khi trả lời.")
            tasks = chat.scoped_tasks(connection, invoice, body.review_task_ids) if body.review_task_ids else []
            user = chat.append(connection, session, "user", body.text or (
                "Đã chọn truy vấn mua hàng." if body.query else "Đã đính kèm ảnh."))
            if invoice:
                chat.link_invoice(connection, user, invoice["id"])
            for index, asset_id in enumerate(body.asset_ids, 1):
                if not invoice or not connection.scalar(select(b.PAGES.c.id).where(
                    b.PAGES.c.invoice_id == invoice["id"], b.PAGES.c.asset_id == asset_id).limit(1)):
                    raise b.invalid("Ảnh đính kèm không thuộc hóa đơn đã chọn.")
                asset = b.row(connection, b.ASSETS, asset_id)
                connection.execute(insert(chat.ATTACHMENTS).values(chat_message_id=user["id"], asset_id=asset_id,
                    position=index, original_filename=asset["original_filename"]))
            if body.query:
                result = query_tools.execute(connection, body.query.name, body.query.arguments)
                reply = chat.append(connection, session, "assistant", result.title,
                    metadata={"query_result": result.model_dump(mode="json", exclude={"citations", "invoice_ids"})})
                query_worker.store_tool(connection, reply, body.query.name, body.query.arguments, result)
            elif body.hosted_query:
                connection.execute(text("SELECT pg_advisory_xact_lock(62006)"))
                if connection.scalar(text("SELECT count(*) FROM chat_query_jobs WHERE status <> 'done'")) >= 10:
                    raise b.BusinessError(429, "query_queue_full", "Hàng đợi truy vấn đã đầy.")
                reply = chat.append(connection, session, "assistant", "Đang chờ truy vấn mua hàng.", status="pending")
                connection.execute(text("INSERT INTO chat_query_jobs(message_id,prompt) VALUES (:id,:prompt)"),
                                   {"id": reply["id"], "prompt": body.text})
                notify_worker(connection)
            else:
                reply = chat.answer_text(connection, session, body.text, invoice=invoice, tasks=tasks)
            payload = chat.reply_reference(session, user, reply)
            remember(connection, "chat_message", token, digest, payload)
            return payload

    @router.post("/sessions/{session_id}/messages/{message_id}/confirm", status_code=202)
    def confirm(session_id: UUID, message_id: UUID, body: Confirmation, request: Request, actor: Write):
        with database.begin() as connection:
            token, digest, replay = request_identity(connection, request, "chat_confirm", message_id, None,
                                                     {"session": str(session_id), **body.model_dump()})
            session = chat.owned_session(connection, session_id, actor, locked=True)
            message = b.row(connection, chat.MESSAGES, message_id, locked=True)
            if message["chat_session_id"] != session_id or message["role"] != "assistant":
                raise b.BusinessError(404, "not_found", "Không tìm thấy câu trả lời.")
            if replay is not None:
                return replay
            proposal = message["metadata"].get("proposal")
            if not proposal or message["metadata"].get("applied"):
                raise b.conflict("Câu trả lời không còn chờ xác nhận.")
            invoice = b.checked_row(connection, b.INVOICES, UUID(proposal["invoice_id"]), proposal["version"])
            result = chat.confirm_proposal(connection, invoice, proposal, commit=body.commit_when_ready,
                                           actor=actor, correlation=UUID(request.state.request_id))
            connection.execute(update(chat.MESSAGES).where(chat.MESSAGES.c.id == message_id).values(
                metadata={**message["metadata"], "applied": True}))
            user = chat.append(connection, session, "user", "Đã xác nhận câu trả lời đối chiếu.")
            reply = chat.append(connection, session, "assistant",
                "Hóa đơn đã được ghi nhận vào sổ mua hàng." if result["status"] == "committed" else
                f'Đã áp dụng câu trả lời. Còn {len(result["blockers"])} mục bắt buộc cần đối chiếu.')
            for entry in (user, reply):
                chat.link_invoice(connection, entry, invoice["id"])
            chat.capture_evidence(connection, reply, invoice["id"])
            payload = chat.reply_reference(session, user, reply)
            remember(connection, "chat_confirm", token, digest, payload)
            return payload

    def snapshot(session_id, message_id, username):
        with database.connect() as connection:
            chat.owned_session(connection, session_id, username)
            message = b.row(connection, chat.MESSAGES, message_id)
            if message["chat_session_id"] != session_id or message["role"] != "assistant":
                raise b.BusinessError(404, "not_found", "Không tìm thấy câu trả lời.")
            return chat.hydrate(connection, [message])[0]

    def event(kind, payload):
        return f"event: {kind}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

    @router.get("/sessions/{session_id}/stream")
    async def stream(session_id: UUID, message_id: UUID, request: Request, identity: Owner):
        if slots.locked():
            raise b.BusinessError(429, "stream_capacity", "Có quá nhiều phiên theo dõi. Hãy thử lại.")
        token, owner = identity
        initial = await run_in_threadpool(snapshot, session_id, message_id, owner.username)
        if slots.locked():
            raise b.BusinessError(429, "stream_capacity", "Có quá nhiều phiên theo dõi. Hãy thử lại.")
        await slots.acquire()

        async def events():
            try:
                current = initial
                previous = None
                for tick in range(30):
                    if await request.is_disconnected():
                        return
                    if tick:
                        if tick % 5 == 0 and not await run_in_threadpool(get_session, database, token):
                            yield event("failed", {"code": "authentication_required", "message": "Phiên đăng nhập đã hết hạn."})
                            return
                        current = await run_in_threadpool(snapshot, session_id, message_id, owner.username)
                    if current["status"] != "pending":
                        if current["status"] == "complete":
                            yield event("reset", {"text": ""})
                            for index in range(0, len(current["body"]), 32):
                                yield event("delta", {"text": current["body"][index:index + 32]})
                                await asyncio.sleep(.025)
                        yield event("failed" if current["status"] == "failed" else "final", current)
                        return
                    progress = {"invoices": current["invoices"]}
                    if progress != previous:
                        yield event("progress", progress)
                        previous = progress
                    else:
                        yield ": heartbeat\n\n"
                    await asyncio.sleep(2)
            except (b.BusinessError, SQLAlchemyError):
                yield event("failed", {"code": "stream_unavailable", "message": "Tạm thời chưa theo dõi được. Hãy thử lại."})
            finally:
                slots.release()

        return StreamingResponse(events(), media_type="text/event-stream", headers={
            "X-Accel-Buffering": "no", "Cache-Control": "no-store",
        })

    return router
