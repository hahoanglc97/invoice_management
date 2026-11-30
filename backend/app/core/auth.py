import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.engine import Engine

COOKIE_NAME = "invoice_session"
PASSWORD_HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
DUMMY_HASH = PASSWORD_HASHER.hash(secrets.token_urlsafe(32))


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class AuthSession(BaseModel):
    username: str
    expires_at: datetime
    csrf_token: str


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token(token: str) -> str:
    return hmac.new(token.encode(), b"invoice-manager:csrf:v1", "sha256").hexdigest()


def login(engine: Engine, credentials: Login, hours: int) -> tuple[str, AuthSession] | None:
    with engine.connect() as connection:
        user = connection.execute(text(
            "SELECT id, username, password_hash FROM users WHERE singleton"
        )).mappings().one_or_none()
    matches = False
    try:
        matches = PASSWORD_HASHER.verify(user["password_hash"] if user else DUMMY_HASH, credentials.password)
    except VerifyMismatchError:
        pass
    if user is None or not matches or not hmac.compare_digest(
        user["username"].encode(), credentials.username.encode()
    ):
        return None
    token = secrets.token_urlsafe(32)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM auth_sessions WHERE expires_at <= now()"))
        expires = connection.execute(text("""
            INSERT INTO auth_sessions (id, user_id, token_digest, expires_at)
            VALUES (:id, :user, :digest, now() + :duration)
            RETURNING expires_at
        """), {"id": uuid4(), "user": user["id"], "digest": token_digest(token),
               "duration": timedelta(hours=hours)}).scalar_one()
    return token, AuthSession(username=user["username"], expires_at=expires, csrf_token=csrf_token(token))


def get_session(engine: Engine, token: str) -> AuthSession | None:
    with engine.connect() as connection:
        session = connection.execute(text("""
            SELECT u.username, s.expires_at FROM auth_sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_digest = :digest AND s.revoked_at IS NULL AND s.expires_at > now()
        """), {"digest": token_digest(token)}).mappings().one_or_none()
    if session is None:
        return None
    return AuthSession(**session, csrf_token=csrf_token(token))


def revoke(engine: Engine, token: str) -> None:
    with engine.begin() as connection:
        connection.execute(text("""
            UPDATE auth_sessions SET revoked_at = now()
            WHERE token_digest = :digest AND revoked_at IS NULL
        """), {"digest": token_digest(token)})
