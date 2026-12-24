import sqlite3
import unicodedata
from pathlib import Path

from app.values import product_key

DATABASE_FILENAME = "invoices.sqlite3"
SCHEMA_VERSION = 4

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

_CREATE_EXTRACTION_TABLES = """
CREATE TABLE suppliers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
) STRICT;
CREATE TABLE products (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    unit TEXT NOT NULL,
    name_key TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
) STRICT;
CREATE TABLE product_aliases (
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id) ON DELETE CASCADE,
    printed_key TEXT NOT NULL,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    PRIMARY KEY (supplier_id, printed_key)
) STRICT;
CREATE TABLE invoice_lines (
    id INTEGER PRIMARY KEY,
    invoice_id TEXT NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    printed_name TEXT NOT NULL DEFAULT '',
    printed_unit TEXT NOT NULL DEFAULT '',
    product_id INTEGER REFERENCES products(id),
    quantity TEXT,
    unit_price INTEGER,
    amount INTEGER,
    ai_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE (invoice_id, position)
) STRICT;
CREATE INDEX invoice_lines_by_product ON invoice_lines(product_id);
CREATE INDEX invoices_by_supplier_date ON invoices(supplier_id, invoice_date)
"""

_MIGRATE_TO_3 = """
ALTER TABLE invoices ADD COLUMN supplier_text TEXT NOT NULL DEFAULT '';
ALTER TABLE invoice_lines ADD COLUMN product_text TEXT NOT NULL DEFAULT '';
"""


# Drafts used to fall back to the AI supplier name at render time; store it instead.
_BACKFILL_SUPPLIER_TEXT = """
UPDATE invoices
SET supplier_text = COALESCE(json_extract(extraction_json, '$.supplier_name'), '')
WHERE status = 'draft' AND supplier_id IS NULL AND supplier_text = ''
  AND extraction_json IS NOT NULL
"""


def search_key(value: str | None) -> str:
    """Case- and composition-insensitive form; SQLite NOCASE only folds ASCII."""
    return unicodedata.normalize("NFC", value or "").casefold()


def connect_database(data_dir: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(data_dir / DATABASE_FILENAME)
    connection.row_factory = sqlite3.Row
    connection.create_function("search_key", 1, search_key, deterministic=True)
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
            connection.executescript(_CREATE_EXTRACTION_TABLES)
            connection.executescript(_MIGRATE_TO_3)
            connection.execute(f"PRAGMA user_version = 3")
        elif version == 1:
            connection.executescript(_CREATE_EXTRACTION_TABLES)
            connection.executescript(_MIGRATE_TO_3)
            connection.execute(f"PRAGMA user_version = 3")
        elif version == 2:
            connection.executescript(_MIGRATE_TO_3)
            connection.execute(f"PRAGMA user_version = 3")
        connection.commit()
        if version < 4:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(_BACKFILL_SUPPLIER_TEXT)
                for row in connection.execute("SELECT id, name, unit FROM products").fetchall():
                    connection.execute(
                        "UPDATE products SET name_key = ? WHERE id = ?",
                        (product_key(row["name"], row["unit"]), row["id"]),
                    )
                connection.execute("PRAGMA user_version = 4")
    finally:
        connection.close()
