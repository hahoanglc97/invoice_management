import sqlite3
from pathlib import Path

DATABASE_FILENAME = "invoices.sqlite3"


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
        connection.execute("PRAGMA user_version")
    finally:
        connection.close()
