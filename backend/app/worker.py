import logging
import signal
import subprocess
import threading
import time
from pathlib import Path

import psycopg
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.db import check_database, runtime_engine
from app.ingestion.extraction import ExtractionSettings, OpenAIExtraction, process_document
from app.ingestion.processing import claim, finish, renew
from app.core import operations
from app.conversation import query_worker
from app.core.storage import OriginalStorage, StorageError
from app.ingestion.worker_queue import open_listener, wait_for_work

HEARTBEAT = Path("/tmp/invoice-worker.heartbeat")
INTERVAL_SECONDS = 10
LOGGER = logging.getLogger(__name__)


def run_job(engine, storage, job, settings, provider):
    done = threading.Event()
    lost = threading.Event()

    def maintain_lease():
        while not done.wait(INTERVAL_SECONDS):
            try:
                if not renew(engine, job):
                    lost.set()
                    return
                HEARTBEAT.touch()
            except (SQLAlchemyError, OSError):
                lost.set()
                return

    heartbeat = threading.Thread(target=maintain_lease, daemon=True)
    heartbeat.start()
    try:
        ocr_results, runs = process_document(engine, storage, job, settings, provider=provider, lease_lost=lost.is_set)
        if not lost.is_set():
            finish(engine, job, ocr_results, runs)
    except (subprocess.SubprocessError, OSError, StorageError, ValueError) as error:
        LOGGER.warning("Extraction job %s failed (%s)", job["id"], type(error).__name__)
        if not lost.is_set():
            finish(engine, job, [], [], error="local_processing_error")
    finally:
        done.set()
        heartbeat.join()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    engine = runtime_engine(worker=True)
    storage = OriginalStorage(Settings.from_env().storage_root)
    environment = ExtractionSettings.from_env()
    provider = OpenAIExtraction(environment.api_key) if environment.api_key else None
    previous = None
    listener = None
    prefer_query = True
    try:
        while not stop.is_set():
            healthy = False
            job = None
            try:
                if listener is None:
                    listener = open_listener()
                if check_database(engine):
                    storage.check()
                    HEARTBEAT.touch()
                    healthy = True
                    query = query_worker.claim(engine) if prefer_query else None
                    job = None if query else claim(engine)
                    if not query and not job and not prefer_query:
                        query = query_worker.claim(engine)
                    if query or job:
                        with engine.connect() as connection:
                            snapshot = operations.current(connection)
                        settings, model = operations.effective(environment, snapshot["configuration"], snapshot["version"])
                    if query:
                        query_worker.run(engine, settings, query, provider.client if provider and model else None, model=model)
                        job = query
                        prefer_query = False
                    elif job:
                        run_job(engine, storage, job, settings, provider)
                        prefer_query = True
                    else:
                        wait_for_work(listener, engine, stop, HEARTBEAT, INTERVAL_SECONDS)
            except (SQLAlchemyError, psycopg.Error, OSError, StorageError) as error:
                LOGGER.warning("Worker dependencies unavailable (%s)", type(error).__name__)
                healthy = False
            if not healthy:
                HEARTBEAT.unlink(missing_ok=True)
                if listener is not None:
                    listener.close()
                    listener = None
            if healthy != previous:
                LOGGER.info("Worker dependencies %s", "ready" if healthy else "unavailable")
                previous = healthy
            if not healthy:
                stop.wait(INTERVAL_SECONDS)
    finally:
        if listener is not None:
            listener.close()
        HEARTBEAT.unlink(missing_ok=True)
        if provider:
            provider.client.close()
        engine.dispose()


def heartbeat_recent() -> bool:
    try:
        return 0 <= time.time() - HEARTBEAT.stat().st_mtime < 3 * INTERVAL_SECONDS
    except FileNotFoundError:
        return False


if __name__ == "__main__":
    main()
