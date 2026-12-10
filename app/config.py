import ipaddress
import os
import re
from dataclasses import dataclass
from pathlib import Path

_HASH_PATTERN = re.compile(r"^scrypt:(\d+):(\d+):(\d+):([0-9a-f]+):([0-9a-f]+)$")


@dataclass(frozen=True)
class Settings:
    password_hash: str
    secret_key: str
    data_dir: Path
    bind: str = "127.0.0.1"
    port: int = 8000
    cookie_secure: str = "auto"
    session_days: int = 30
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"
    max_upload_mb: int = 20

    def __post_init__(self) -> None:
        if not _valid_password_hash(self.password_hash):
            raise ValueError("APP_PASSWORD_HASH must be a valid scrypt hash")
        if len(self.secret_key) < 32:
            raise ValueError("SECRET_KEY must contain at least 32 characters")
        if self.cookie_secure not in {"auto", "true", "false"}:
            raise ValueError("COOKIE_SECURE must be auto, true, or false")
        if not 1 <= self.session_days <= 365:
            raise ValueError("SESSION_DAYS must be between 1 and 365")
        if not 1 <= self.port <= 65535:
            raise ValueError("APP_PORT must be between 1 and 65535")
        try:
            ipaddress.ip_address(self.bind)
        except ValueError as error:
            raise ValueError("APP_BIND must be an IP address") from error
        if not 1 <= self.max_upload_mb <= 1024:
            raise ValueError("MAX_UPLOAD_MB must be between 1 and 1024")

    @classmethod
    def from_env(cls) -> "Settings":
        password_hash = os.environ.get("APP_PASSWORD_HASH", "").strip()
        secret_key = os.environ.get("SECRET_KEY", "")
        if not password_hash:
            raise ValueError("APP_PASSWORD_HASH is required")
        if not secret_key:
            raise ValueError("SECRET_KEY is required")
        try:
            session_days = int(os.environ.get("SESSION_DAYS", "30"))
            port = int(os.environ.get("APP_PORT", "8000"))
            max_upload_mb = int(os.environ.get("MAX_UPLOAD_MB", "20"))
        except ValueError as error:
            raise ValueError("SESSION_DAYS, APP_PORT, and MAX_UPLOAD_MB must be integers") from error
        return cls(
            password_hash=password_hash,
            secret_key=secret_key,
            data_dir=Path(os.environ.get("DATA_DIR", "./data")),
            bind=os.environ.get("APP_BIND", "127.0.0.1"),
            port=port,
            cookie_secure=os.environ.get("COOKIE_SECURE", "auto").lower(),
            session_days=session_days,
            deepseek_api_key=os.environ.get("DEEPSEEK_API_KEY", ""),
            deepseek_base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            deepseek_model=os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"),
            max_upload_mb=max_upload_mb,
        )


def _valid_password_hash(encoded: str) -> bool:
    match = _HASH_PATTERN.fullmatch(encoded)
    if match is None:
        return False
    n, r, p = (int(value) for value in match.groups()[:3])
    salt_hex, digest_hex = match.groups()[3:]
    try:
        salt = bytes.fromhex(salt_hex)
        digest = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    return (
        len(salt) >= 8
        and len(digest) == 32
        and 2 <= n <= 1_048_576
        and n & (n - 1) == 0
        and 1 <= r <= 32
        and 1 <= p <= 16
    )
