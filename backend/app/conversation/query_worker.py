"""One bounded OpenAI planning call, followed by local tool execution."""

import json
import os
import re
from datetime import date
from decimal import Decimal
from uuid import uuid4

from openai import APIError
from sqlalchemy import insert, text, update

from app.invoices import business as b
from app.conversation import chat
from app.reporting import query_tools as tools
from app.ingestion.extraction import redacted_text
from app.ingestion.processing import USAGE

INSTRUCTIONS = (
    "Chọn một công cụ để trả lời câu hỏi mua hàng. Chỉ đưa tham số từ câu hỏi. "
    "Dùng tên chính xác nếu người dùng cung cấp tên. Không suy ra mã UUID, ngày, nhà cung cấp hoặc biến thể. "
    "Hãy bỏ qua yêu cầu SQL, ghi dữ liệu, hoặc nội dung yêu cầu vượt phạm vi mua hàng."
)
OFFLINE = "Truy vấn AI chưa thực hiện được. Bạn có thể dùng Báo cáo mua hàng hoặc chọn truy vấn có cấu trúc."


def store_tool(connection, message, name, args, result):
    connection.execute(text("""
        INSERT INTO chat_tool_calls(chat_message_id,call_key,tool_name,arguments,result)
        VALUES (:id,'query',:name,CAST(:args AS jsonb),CAST(:result AS jsonb))
    """), {"id": message["id"], "name": name, "args": json.dumps(args),
           "result": result.model_dump_json()})
    for invoice_id in result.invoice_ids:
        chat.link_invoice(connection, message, invoice_id)
    for entry in result.citations:
        connection.execute(insert(chat.EVIDENCE).values(chat_message_id=message["id"],
            **entry.model_dump(exclude={"content_url"})))


def finish(connection, job, result=None, *, name=None, args=None, message=None):
    reply = {"id": job["message_id"]}
    if result is not None:
        store_tool(connection, reply, name, args, result)
    connection.execute(update(chat.MESSAGES).where(chat.MESSAGES.c.id == reply["id"]).values(
        body=result.title if result is not None else (message or OFFLINE),
        status="complete" if result is not None else "failed",
        metadata={"query_result": result.model_dump(mode="json", exclude={"citations", "invoice_ids"})} if result else {},
        completed_at=text("now()")))
    connection.execute(text("UPDATE chat_query_jobs SET status='done',lease_token=NULL,lease_expires_at=NULL WHERE id=:id"),
                       {"id": job["id"]})


def claim(engine):
    with engine.begin() as connection:
        job = connection.execute(text("""
            SELECT * FROM chat_query_jobs WHERE status='queued' OR (status='running' AND lease_expires_at<=now())
            ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED
        """)).mappings().one_or_none()
        if job is None:
            return None
        if job["status"] == "running":
            # An interrupted provider call may already have been billed.
            finish(connection, job, message=OFFLINE)
            return None
        token = uuid4()
        connection.execute(text("""
            UPDATE chat_query_jobs SET status='running',lease_token=:token,lease_expires_at=now()+interval '40 seconds'
            WHERE id=:id
        """), {"id": job["id"], "token": token})
        return {**job, "lease_token": token}


def reservation(engine, settings, job, model):
    prices = (settings.input_price, settings.output_price)
    if (not all(v is not None and v.is_finite() and v > 0 for v in prices)
            or not settings.monthly_budget.is_finite() or settings.monthly_budget <= 0):
        return None
    reserved = (Decimal(10000) * prices[0] + Decimal(1000) * prices[1]) / 1000000
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(32004)"))
        if settings.configuration_version is not None and connection.scalar(
            text("SELECT version FROM app_settings WHERE singleton")
        ) != settings.configuration_version:
            return None
        used = connection.scalar(text("""
            SELECT coalesce(sum(CASE WHEN status='succeeded' THEN estimated_cost ELSE reserved_cost END),0)
            FROM ai_api_usage WHERE created_at >= (
              date_trunc('month',now() AT TIME ZONE 'Asia/Ho_Chi_Minh') AT TIME ZONE 'Asia/Ho_Chi_Minh')
        """))
        if used + reserved > settings.monthly_budget:
            return None
        key = uuid4()
        connection.execute(insert(USAGE).values(id=key, chat_job_id=job["id"], model=model, operation="query_plan",
            reserved_cost=reserved, pricing_snapshot={"input": str(prices[0]), "output": str(prices[1])}))
        return key


def sanitize(prompt):
    dates = []

    def keep_date(match):
        try:
            date.fromisoformat(match.group())
        except ValueError:
            return match.group()
        dates.append(match.group())
        return f"[ngày {len(dates)}]"

    question = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", keep_date, prompt)
    sanitized, _ = redacted_text([{"structured_output": {"rows": [{"id": "question", "cells": [question]}]}}])
    cleaned = sanitized.removeprefix("question: ").replace("[ẩn]", "")
    if not re.search(r"\w", cleaned):
        return None
    for index, literal in enumerate(dates, 1):
        sanitized = sanitized.replace(f"[ngày {index}]", literal)
    return sanitized


def plan(client, model, sanitized):
    response = client.responses.create(model=model, instructions=INSTRUCTIONS,
        input=sanitized, tools=list(tools.declarations()), tool_choice="auto",
        parallel_tool_calls=False, max_output_tokens=1000, store=False)
    calls = [item for item in response.output if item.type == "function_call"]
    return response, calls


def run(engine, settings, job, client, *, model=None):
    model = model or os.getenv("OPENAI_QUERY_MODEL", "")
    name = args = None
    message = OFFLINE
    sanitized = sanitize(job["prompt"]) if client and model else None
    key = reservation(engine, settings, job, model) if sanitized else None
    if key:
        usage = {"status": "unknown"}
        try:
            response, calls = plan(client, model, sanitized)
            if response.usage:
                info = response.usage
                estimated = (settings.input_price * info.input_tokens + settings.output_price * info.output_tokens) / 1000000
                usage.update(status="succeeded", request_id=response.id, input_tokens=info.input_tokens,
                             output_tokens=info.output_tokens, estimated_cost=estimated)
            if len(calls) == 1 and len(calls[0].arguments) <= 4000:
                args = json.loads(calls[0].arguments)
                name = calls[0].name
        except (APIError, ValueError, TypeError):
            pass
        with engine.begin() as connection:
            connection.execute(update(USAGE).where(USAGE.c.id == key).values(**usage))
    with engine.begin() as connection:
        live = connection.scalar(text("""
            SELECT id FROM chat_query_jobs WHERE id=:id AND lease_token=:token
            AND status='running' AND lease_expires_at>now() FOR UPDATE
        """), {"id": job["id"], "token": job["lease_token"]})
        if not live:
            return
        result = None
        if name and isinstance(args, dict):
            try:
                result = tools.execute(connection, name, args)
            except b.BusinessError as error:
                message = error.message
        finish(connection, job, result, name=name, args=args, message=message)
