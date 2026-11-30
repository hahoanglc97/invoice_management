"""Transaction boundaries for the serial extraction queue."""

from uuid import uuid4

from sqlalchemy import func, insert, select, text, update

from app.invoices import business as b
from app.ingestion.worker_queue import notify_worker

JOBS = b.resource("processing_jobs", "invoice_id invoice_version idempotency_key payload status attempts max_attempts "
                  "available_at lease_expires_at lease_token last_error created_at completed_at", "payload")
OCR = b.resource("ocr_runs", "job_id invoice_page_id asset_id page_number engine engine_version configuration raw_text "
                 "structured_output processing_time_ms status created_at", "configuration structured_output")
RUNS = b.resource("extraction_runs", "job_id invoice_id invoice_version model extraction_method schema_version prompt_version "
                  "input_metadata raw_response normalized_response findings status created_at",
                  "input_metadata raw_response normalized_response findings")
USAGE = b.resource("ai_api_usage", "job_id chat_job_id model operation request_id input_tokens output_tokens pricing_snapshot reserved_cost "
                   "estimated_cost status created_at", "pricing_snapshot")
MAX_PENDING = 50


def transition(connection, invoice, status, *, bump=False):
    values = {"status": status, "updated_at": func.now()}
    if bump:
        values["version"] = invoice["version"] + 1
    return b.result_row(connection, update(b.INVOICES).where(b.INVOICES.c.id == invoice["id"]).values(**values), b.INVOICES)


def admit(connection, count):
    connection.execute(text("SELECT pg_advisory_xact_lock(32003)"))
    queued = connection.scalar(select(func.count()).select_from(JOBS).where(JOBS.c.status.in_(["queued", "running"])))
    if queued + count > MAX_PENDING:
        raise b.BusinessError(429, "queue_full", "Hàng đợi hóa đơn đã đầy. Vui lòng thử lại.")


def enqueue(connection, invoice, key, vision_consent, actor, correlation):
    pages = [dict(page) for page in connection.execute(select(
        b.PAGES, b.ASSETS.c.storage_key, b.ASSETS.c.width, b.ASSETS.c.height,
    ).join(b.ASSETS, b.ASSETS.c.id == b.PAGES.c.asset_id).where(
        b.PAGES.c.invoice_id == invoice["id"]).order_by(b.PAGES.c.page_number)).mappings()]
    if not pages or len(pages) > 10:
        raise b.invalid("Cần từ 1 đến 10 trang để xử lý mỗi hóa đơn.")
    after = transition(connection, invoice, "uploaded", bump=True)
    job = b.result_row(connection, insert(JOBS).values(
        invoice_id=invoice["id"], invoice_version=after["version"], idempotency_key=key,
        payload={"pages": b.wire(pages), "vision_consent": vision_consent, "request_version": invoice["version"]},
    ), JOBS)
    b.audit(connection, b.INVOICES, "enqueue_extraction", actor, correlation, invoice, after)
    notify_worker(connection)
    return job


def claim(engine):
    with engine.begin() as connection:
        job = connection.execute(text("""
            SELECT * FROM processing_jobs
            WHERE (status = 'queued' AND available_at <= now())
                OR (status = 'running' AND lease_expires_at <= now())
            ORDER BY available_at, id FOR UPDATE SKIP LOCKED LIMIT 1
        """)).mappings().one_or_none()
        if not job:
            return None
        invoice = b.row(connection, b.INVOICES, job["invoice_id"], locked=True)
        if invoice["version"] != job["invoice_version"] or invoice["status"] not in {"uploaded", "processing"}:
            end_job(connection, job, "superseded", "invoice_changed")
            return None
        if job["attempts"] >= job["max_attempts"]:
            end_job(connection, job, "failed", "attempts_exhausted")
            audited_transition(connection, invoice, "failed", job["id"])
            return None
        if invoice["status"] == "uploaded":
            audited_transition(connection, invoice, "processing", job["id"])
        return b.result_row(connection, update(JOBS).where(JOBS.c.id == job["id"]).values(
            status="running", attempts=job["attempts"] + 1, lease_token=uuid4(),
            lease_expires_at=lease_expiry(),
        ), JOBS)


def lease_expiry():
    return text("now() + interval '40 seconds'")


def live_job(job):
    return (JOBS.c.id == job["id"], JOBS.c.status == "running", JOBS.c.lease_token == job["lease_token"],
            JOBS.c.lease_expires_at > func.now())


def renew(engine, job):
    with engine.begin() as connection:
        return connection.execute(update(JOBS).where(*live_job(job)).values(lease_expires_at=lease_expiry())).rowcount == 1


def end_job(connection, job, status, error=None):
    connection.execute(update(JOBS).where(JOBS.c.id == job["id"]).values(
        status=status, last_error=error, lease_token=None, lease_expires_at=None, completed_at=func.now()))
    from app.conversation.chat import refresh_upload_reply

    refresh_upload_reply(connection, job["id"])


def audited_transition(connection, invoice, status, job_id):
    changed = transition(connection, invoice, status)
    b.audit(connection, b.INVOICES, "extraction_" + status, "worker", job_id, invoice, changed)
    return changed


def finish(engine, job, ocr_results, runs, *, error=None):
    with engine.begin() as connection:
        current = connection.execute(select(JOBS).where(*live_job(job)).with_for_update()).mappings().one_or_none()
        if not current:
            return False
        invoice = b.row(connection, b.INVOICES, job["invoice_id"], locked=True)
        if invoice["version"] != job["invoice_version"] or invoice["status"] != "processing":
            end_job(connection, current, "superseded", "invoice_changed")
            return False
        if error and current["attempts"] < current["max_attempts"]:
            delay = 2 ** current["attempts"]
            connection.execute(update(JOBS).where(JOBS.c.id == current["id"]).values(
                status="queued", last_error=error, lease_token=None, lease_expires_at=None,
                available_at=func.now() + func.make_interval(0, 0, 0, 0, 0, 0, delay)))
            audited_transition(connection, invoice, "uploaded", job["id"])
            return False
        for entry in ocr_results:
            connection.execute(insert(OCR).values(job_id=job["id"], **entry))
        for entry in runs:
            connection.execute(insert(RUNS).values(job_id=job["id"], invoice_id=invoice["id"],
                                                   invoice_version=invoice["version"], **entry))
        end_job(connection, current, "failed" if error else "completed", error)
        changed = audited_transition(connection, invoice, "failed" if error else "needs_review", job["id"])
        if not error:
            from app.invoices.review import synchronize

            synchronize(connection, changed)
        return True
