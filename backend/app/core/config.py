import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import URL


def database_url(*, maintenance: bool = False) -> URL:
    return URL.create(
        "postgresql+psycopg",
        username="invoice_owner" if maintenance else "invoice_app",
        password=os.environ["POSTGRES_PASSWORD" if maintenance else "APP_DB_PASSWORD"],
        host=os.environ.get("DB_HOST", "db"),
        port=int(os.environ.get("DB_PORT", "5432")),
        database="invoices",
    )


@dataclass(frozen=True)
class Settings:
    origin: str
    storage_root: Path
    session_hours: int = 12

    def __post_init__(self) -> None:
        origin = urlsplit(self.origin)
        if (
            origin.scheme not in {"http", "https"}
            or not origin.hostname
            or origin.username
            or origin.password
            or self.origin != f"{origin.scheme}://{origin.netloc}"
            or (origin.scheme == "http" and origin.hostname not in {"127.0.0.1", "localhost", "::1"})
        ):
            raise ValueError("PUBLIC_ORIGIN must be an HTTPS origin or a loopback HTTP origin")
        if not 1 <= self.session_hours <= 168:
            raise ValueError("SESSION_HOURS must be between 1 and 168")

    @property
    def secure_cookie(self) -> bool:
        return self.origin.startswith("https://")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            os.environ.get("PUBLIC_ORIGIN", "http://127.0.0.1:8080"),
            Path(os.environ.get("STORAGE_ROOT", "/data")),
            int(os.environ.get("SESSION_HOURS", "12")),
        )
