"""PostgreSQL wake-ups for the serial OCR and chat worker."""

import time

import psycopg
from sqlalchemy import text

from app.core.config import database_url

CHANNEL = "invoice_worker_jobs"


def notify_worker(connection):
    # PostgreSQL delivers this only after the producer's transaction commits.
    connection.execute(text("SELECT pg_notify(:channel, '')"), {"channel": CHANNEL})


def open_listener():
    options = database_url().translate_connect_args(username="user", database="dbname")
    listener = psycopg.connect(**options, autocommit=True, connect_timeout=2)
    try:
        listener.execute(f"LISTEN {CHANNEL}")
        return listener
    except Exception:
        listener.close()
        raise


def wait_for_work(listener, engine, stop, heartbeat, interval):
    # A retry or an abandoned lease can become eligible without another upload.
    with engine.connect() as connection:
        seconds = connection.scalar(text("""
            SELECT extract(epoch FROM min(due) - now()) FROM (
                SELECT CASE WHEN status='queued' THEN available_at ELSE lease_expires_at END AS due
                FROM processing_jobs WHERE status IN ('queued','running')
                UNION ALL
                SELECT CASE WHEN status='queued' THEN now() ELSE lease_expires_at END
                FROM chat_query_jobs WHERE status IN ('queued','running')
            ) pending
        """))
    # Periodic reconciliation also covers producers running an older version.
    deadline = time.monotonic() + (300 if seconds is None else min(300, float(seconds)))
    while not stop.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        for _ in listener.notifies(timeout=min(interval, remaining), stop_after=1):
            return
        heartbeat.touch()
