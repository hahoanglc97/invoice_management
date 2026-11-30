"""Local, invoice-scoped chat and durable upload replies."""

import re
import unicodedata
from datetime import date
from uuid import UUID

from sqlalchemy import func, insert, select, text, update

from app.invoices import business as b
from app.invoices import review as review
from app.invoices.review_actions import Resolution, apply_resolution

SESSIONS = b.resource("chat_sessions", "user_id title updated_at created_at")
MESSAGES = b.resource("chat_messages", "chat_session_id sequence role body status metadata created_at completed_at", "metadata")
ATTACHMENTS = b.resource("message_attachments", "chat_message_id asset_id position original_filename")
EVIDENCE = b.resource("message_evidence", "chat_message_id invoice_id asset_id invoice_page_id invoice_item_id page_number bbox", "bbox")
STATUS = {"uploaded": "Chờ xử lý", "processing": "Đang xử lý", "needs_review": "Cần đối chiếu",
          "ready": "Sẵn sàng ghi nhận", "committed": "Đã ghi nhận", "failed": "Xử lý thất bại", "voided": "Đã hủy ghi nhận"}


def owned_session(connection, session_id, username, *, locked=False):
    statement = select(SESSIONS).where(
        SESSIONS.c.id == session_id, SESSIONS.c.user_id == text("(SELECT id FROM users WHERE username=:username)")
    ).params(username=username)
    result = connection.execute(statement.with_for_update() if locked else statement).mappings().one_or_none()
    if not result:
        raise b.BusinessError(404, "not_found", "Không tìm thấy cuộc trò chuyện.")
    return dict(result)


def append(connection, session, role, body, *, status="complete", metadata=None):
    sequence = connection.scalar(select(func.coalesce(func.max(MESSAGES.c.sequence), 0)).where(
        MESSAGES.c.chat_session_id == session["id"])) + 1
    record = b.result_row(connection, insert(MESSAGES).values(chat_session_id=session["id"], role=role,
        sequence=sequence, body=body, status=status, metadata=metadata or {},
        completed_at=func.now() if status != "pending" else None), MESSAGES)
    connection.execute(update(SESSIONS).where(SESSIONS.c.id == session["id"]).values(updated_at=func.now()))
    return record


def reply_reference(session, post, reply):
    return {"user_message_id": str(post["id"]), "assistant_message_id": str(reply["id"]),
            "stream_url": f'/api/chat/sessions/{session["id"]}/stream?message_id={reply["id"]}'}


def link_invoice(connection, message, invoice_id):
    connection.execute(text("INSERT INTO message_invoices VALUES (:message,:invoice) ON CONFLICT DO NOTHING"),
                       {"message": message["id"], "invoice": invoice_id})


def capture_evidence(connection, message, invoice_id):
    connection.execute(text("""
        INSERT INTO message_evidence(chat_message_id,invoice_id,asset_id,invoice_page_id,invoice_item_id,page_number,bbox)
        SELECT :message, e.invoice_id, e.asset_id, e.invoice_page_id, e.invoice_item_id, p.page_number,e.bbox
        FROM item_evidence e JOIN invoice_pages p ON p.id=e.invoice_page_id
        WHERE e.invoice_id=:invoice ORDER BY p.page_number,e.id LIMIT 4
    """), {"message": message["id"], "invoice": invoice_id})
    connection.execute(text("""
        INSERT INTO message_evidence(chat_message_id,invoice_id,asset_id,invoice_page_id,page_number,bbox)
        SELECT :message,p.invoice_id,p.asset_id,p.id,p.page_number,p.crop_bbox
        FROM invoice_pages p WHERE p.invoice_id=:invoice
        AND NOT EXISTS (
            SELECT 1 FROM message_evidence e
            WHERE e.chat_message_id=:message AND e.invoice_id=:invoice AND e.invoice_page_id=p.id
        ) ORDER BY p.page_number LIMIT 4
    """), {"message": message["id"], "invoice": invoice_id})


def add_upload(connection, session, caption, assets, documents):
    user = append(connection, session, "user", caption or "Đã gửi ảnh hóa đơn.")
    reply = append(connection, session, "assistant", "Đã nhận ảnh. Hóa đơn đang chờ xử lý.", status="pending")
    for index, asset in enumerate(assets, 1):
        connection.execute(insert(ATTACHMENTS).values(chat_message_id=user["id"], asset_id=asset["id"],
            position=index, original_filename=asset["original_filename"]))
    for document in documents:
        invoice_id = UUID(document["invoice_id"])
        link_invoice(connection, user, invoice_id)
        link_invoice(connection, reply, invoice_id)
        capture_evidence(connection, reply, invoice_id)
        connection.execute(text("INSERT INTO message_jobs VALUES (:message,:job)"),
                           {"message": reply["id"], "job": UUID(document["job_id"])})
    return reply_reference(session, user, reply)


def refresh_upload_reply(connection, job_id):
    messages = connection.execute(text("""
        SELECT m.id FROM chat_messages m JOIN message_jobs j ON j.chat_message_id=m.id
        WHERE j.job_id=:job AND m.status='pending' FOR UPDATE OF m
    """), {"job": job_id}).scalars()
    for message_id in messages:
        states = connection.execute(text("""
            SELECT j.status FROM processing_jobs j
            JOIN message_jobs m ON m.job_id=j.id WHERE m.chat_message_id=:id
        """), {"id": message_id}).scalars().all()
        if any(state in {"queued", "running"} for state in states):
            continue
        complete = states.count("completed")
        failed = len(states) - complete
        message = f"Đã xử lý {complete}/{len(states)} hóa đơn. Mở mục cần đối chiếu để kiểm tra dữ liệu."
        if failed:
            message += f" Có {failed} hóa đơn chưa xử lý được."
        connection.execute(update(MESSAGES).where(MESSAGES.c.id == message_id).values(
            body=message, status="complete" if complete else "failed", completed_at=func.now()))


def hydrate(connection, records):
    if not records:
        return []
    ids = [record["id"] for record in records]
    lookup = {record["id"]: {**dict(record), "attachments": [], "invoices": [], "evidence": []} for record in records}
    for group, query in (
        ("attachments", """SELECT a.* FROM message_attachments a WHERE a.chat_message_id=ANY(:ids) ORDER BY a.position"""),
        ("invoices", """SELECT m.chat_message_id,i.id,i.invoice_number,i.invoice_date,i.status,i.version,
             CASE WHEN i.status='committed' THEN i.total_amount END AS total_amount,
             CASE WHEN i.status='committed' THEN coalesce((
                SELECT jsonb_agg(summary ORDER BY summary.line_number) FROM (
                    SELECT li.line_number,coalesce(p.canonical_name,li.raw_product_name) AS product_name,
                           li.base_quantity::text AS quantity,p.base_unit,li.net_amount::text AS amount
                    FROM invoice_items li LEFT JOIN products p ON p.id=li.product_id
                    WHERE li.invoice_id=i.id ORDER BY li.line_number LIMIT 5
                ) summary
             ),'[]'::jsonb) ELSE '[]'::jsonb END AS items,
             (SELECT count(*) FROM review_tasks t WHERE t.invoice_id=i.id AND t.invoice_version=i.version
                 AND t.status='pending' AND t.severity='blocker') AS blockers,
             (SELECT j.id FROM processing_jobs j WHERE j.invoice_id=i.id ORDER BY j.invoice_version DESC LIMIT 1) AS job_id
             FROM message_invoices m JOIN invoices i ON i.id=m.invoice_id
             WHERE m.chat_message_id=ANY(:ids) ORDER BY i.created_at,i.id"""),
        ("evidence", """SELECT e.* FROM message_evidence e WHERE e.chat_message_id=ANY(:ids)
             ORDER BY e.page_number,e.id"""),
    ):
        for result in connection.execute(text(query), {"ids": ids}).mappings():
            row = dict(result)
            message_id = row.pop("chat_message_id")
            if group in {"attachments", "evidence"}:
                row["content_url"] = f'/api/assets/{row["asset_id"]}/content'
            lookup[message_id][group].append(row)
    return b.wire(list(lookup.values()))


def scoped_tasks(connection, invoice, ids):
    rows = connection.execute(select(review.TASKS).where(
        review.TASKS.c.id.in_(ids), review.TASKS.c.invoice_id == invoice["id"],
        review.TASKS.c.invoice_version == invoice["version"], review.TASKS.c.status == "pending",
    )).mappings()
    tasks = {row["id"]: dict(row) for row in rows}
    if len(tasks) != len(ids):
        raise b.conflict("Mục đối chiếu đã thay đổi hoặc không thuộc hóa đơn này.")
    return [tasks[key] for key in ids]


def fold(value):
    return "".join(ch for ch in unicodedata.normalize("NFD", value.casefold().replace("đ", "d"))
                   if not unicodedata.combining(ch))


def clarify(connection, invoice, task, answer):
    plain = fold(answer).strip().rstrip(".!")
    if re.search(r"\b(?:khong|chua|hoac|hay la|co le)\b|\?", plain):
        # Explicitly exclude tentative alternatives and negations.
        return None
    code = task["issue_code"]
    if code == "scale":
        matches = re.findall(r"\b(?:gia (?:ghi )?theo|tien (?:ghi )?theo|he so(?: la)?|don vi tien(?: la)?)\s+(nghin dong|ngan dong|1000|dong|vnd|1)\b", plain)
        if len(matches) != 1:
            if plain in {"nghin dong", "ngan dong", "1000", "1", "dong", "vnd"}:
                matches = [plain]
            else:
                return None
        return {"value": {"monetary_scale": "1000" if matches[0] in {"nghin dong", "ngan dong", "1000"} else "1"}}
    if code == "date":
        matches = re.findall(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})\b", plain)
        if len(matches) != 1:
            return None
        raw = matches[0]
        try:
            result = date.fromisoformat(raw) if "-" in raw else date(*reversed([int(part) for part in raw.split("/")]))
        except ValueError:
            return None
        return {"value": {"invoice_date": result.isoformat()}}
    if code == "quantity":
        unit = re.search(r"\b(?:don vi|quy cach)(?: la)?\s+([^,;.!]+)", plain)
        if not unit:
            return None
        item = b.row(connection, b.ITEMS, UUID(task["field_path"].split(".")[1]))
        raw = [dict(part) for part in item["raw_quantities"]]
        unconfirmed = [part for part in raw if not part.get("product_unit_id")]
        if not item["product_id"] or len(unconfirmed) != 1:
            return None
        candidates = connection.execute(select(b.UNITS.c.id, b.UNITS.c.unit_name).where(
            b.UNITS.c.product_id == item["product_id"], b.UNITS.c.is_active,
            b.UNITS.c.verification_status == "verified", b.UNITS.c.normalized_name == b.normalize(unit[1].strip()),
        ).limit(2)).all()
        if len(candidates) == 1:
            unconfirmed[0]["product_unit_id"] = str(candidates[0].id)
            return {"value": {"raw_quantities": raw}, "display": "Quy cách: " + candidates[0].unit_name}
    if code == "supplier":
        name = re.fullmatch(r"nhà cung cấp(?: là)?\s+(.+)", answer.strip(), re.IGNORECASE)
        candidates = review.supplier_candidates(connection, name[1].strip().rstrip(".!")) if name else []
        if len(candidates) == 1:
            return {"value": {"supplier_id": candidates[0]["id"]}, "display": "Nhà cung cấp: " + candidates[0]["name"]}
    if code == "source_confirmation" and plain.startswith("da doi chieu anh goc") and 20 <= len(answer) <= 1000:
        return {"reason": answer}
    return None


def find_official_invoice(connection, number):
    return [dict(invoice) for invoice in connection.execute(select(b.INVOICES).where(
        b.INVOICES.c.status == "committed",
        func.lower(func.unaccent(func.trim(b.INVOICES.c.invoice_number))) == b.normalize(number),
    ).limit(2)).mappings()]


def answer_text(connection, session, body, *, invoice=None, tasks=()):
    reply = "Bạn có thể tải ảnh, mở mục đối chiếu hoặc tìm hóa đơn đã ghi nhận bằng số hóa đơn."
    metadata = {}
    choices = []
    match = re.fullmatch(r"(?:tìm|mở|xem) hóa đơn(?: số)?\s+(.+?)\s*", body.strip(), re.IGNORECASE)
    if not invoice and match:
        matches = find_official_invoice(connection, match[1])
        if len(matches) == 1:
            invoice = matches[0]
        elif len(matches) > 1:
            reply = "Có nhiều hóa đơn cùng số. Hãy chọn hóa đơn cụ thể trong danh sách."
            choices = matches
        else:
            reply = "Không tìm thấy hóa đơn đã ghi nhận với số này."
    if invoice:
        reply = f'Hóa đơn {invoice["invoice_number"] or "chưa có số"} · {STATUS[invoice["status"]]}.'
        if tasks:
            proposals = [clarify(connection, invoice, task, body) for task in tasks]
            if all(proposals):
                metadata["proposal"] = {"invoice_id": str(invoice["id"]), "version": invoice["version"],
                    "answers": [{"task_id": str(task["id"]), "question": task["question"], **patch}
                                for task, patch in zip(tasks, proposals, strict=True)]}
                reply += " Hãy kiểm tra và xác nhận câu trả lời trước khi áp dụng."
            else:
                reply += " Chưa nhận diện được câu trả lời cho toàn bộ mục đã chọn. Hãy trả lời từng mục hoặc dùng biểu mẫu đối chiếu."
    response = append(connection, session, "assistant", reply, metadata=metadata)
    for linked in [invoice] if invoice else choices:
        link_invoice(connection, response, linked["id"])
        capture_evidence(connection, response, linked["id"])
    return response


def confirm_proposal(connection, invoice, original, *, commit, actor, correlation):
    version = original["version"]
    ids = [UUID(answer["task_id"]) for answer in original["answers"]]
    tasks = scoped_tasks(connection, invoice, ids)
    # Source verification is last so its version stays current after successful financial edits.
    pairs = sorted(zip(tasks, original["answers"], strict=True), key=lambda pair: pair[0]["issue_code"] == "source_confirmation")
    if commit:
        connection.execute(text("SELECT pg_advisory_xact_lock(42004)"))
    for index, (task, answer) in enumerate(pairs):
        task_id = connection.scalar(select(review.TASKS.c.id).where(
            review.TASKS.c.invoice_id == invoice["id"], review.TASKS.c.invoice_version == version,
            review.TASKS.c.issue_key == task["issue_key"], review.TASKS.c.status == "pending",
        ))
        if not task_id:
            raise b.conflict("Một mục đối chiếu đã thay đổi. Hãy gửi câu trả lời mới.")
        result = apply_resolution(connection, task_id, Resolution(
            value=answer.get("value", {}), reason=answer.get("reason"),
            commit_when_ready=commit and index == len(pairs) - 1), version, actor, correlation)
        version = result["version"]
    return result
