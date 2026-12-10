import sqlite3
from pathlib import Path

DATABASE_FILENAME = "invoices.sqlite3"
SCHEMA_VERSION = 1

_CREATE_INVOICES = """
CREATE TABLE invoices (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('draft', 'committed')),
    supplier_id INTEGER,
    number TEXT NOT NULL DEFAULT '',
    invoice_date TEXT,
    printed_total INTEGER CHECK (printed_total IS NULL OR printed_total BETWEEN 0 AND 10000000000000),
    note TEXT NOT NULL DEFAULT '',
    image_file_name TEXT NOT NULL UNIQUE,
    image_mime_type TEXT NOT NULL CHECK (image_mime_type IN ('image/jpeg', 'image/png', 'image/heic')),
    original_upload_name TEXT NOT NULL,
    send_to_ai INTEGER NOT NULL CHECK (send_to_ai IN (0, 1)),
    extraction_status TEXT NOT NULL CHECK (extraction_status IN ('pending', 'running', 'done', 'failed', 'skipped')),
    extraction_error TEXT,
    extraction_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    committed_at TEXT,
    CHECK (status <> 'committed' OR (supplier_id IS NOT NULL AND invoice_date IS NOT NULL))
) STRICT
"""


def connect_database(data_dir: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(data_dir / DATABASE_FILENAME)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    connection = connect_database(data_dir)
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError("Database schema is newer than this application")
        if version == 0:
            connection.execute(_CREATE_INVOICES)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.commit()
    finally:
        connection.close()
