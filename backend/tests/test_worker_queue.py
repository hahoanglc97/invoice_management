import os
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine, text

from app.core.config import database_url
from app.ingestion.worker_queue import notify_worker, open_listener, wait_for_work


@unittest.skipUnless(os.getenv("RUN_POSTGRES_TESTS") == "1", "Requires disposable PostgreSQL")
class WorkerWakeupTest(unittest.TestCase):
    def test_notification_and_retry_deadline(self):
        # Only the fixture connection needs permission to create temporary tables.
        engine = create_engine(database_url(maintenance=True))
        self.addCleanup(engine.dispose)
        with open_listener() as listener, TemporaryDirectory() as directory:
            with engine.begin() as connection:
                connection.execute(text("CREATE TEMP TABLE processing_jobs "
                                        "(status text, available_at timestamptz, lease_expires_at timestamptz)"))
                connection.execute(text("CREATE TEMP TABLE chat_query_jobs (status text, lease_expires_at timestamptz)"))
                notify_worker(connection)
                self.assertEqual(list(listener.notifies(timeout=0.1)), [])
            heartbeat = Path(directory) / "heartbeat"
            stop = threading.Event()
            # Bound the test even if the committed signal is lost.
            timer = threading.Timer(3, stop.set)
            timer.start()
            try:
                wait_for_work(listener, engine, stop, heartbeat, 0.1)
                self.assertFalse(stop.is_set())
                with engine.begin() as connection:
                    connection.execute(text("INSERT INTO processing_jobs VALUES "
                                            "('queued', now() + interval '0.4 seconds', NULL)"))
                started = time.monotonic()
                wait_for_work(listener, engine, stop, heartbeat, 0.1)
                self.assertGreater(time.monotonic() - started, 0.1)
                self.assertFalse(stop.is_set())
                self.assertTrue(heartbeat.exists())
            finally:
                timer.cancel()
