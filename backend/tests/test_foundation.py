import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.auth import COOKIE_NAME
from app.core.config import Settings, database_url
from app.core.db import runtime_engine
from app.main import create_app
from app.owner import create_owner
from app.core.storage import STORAGE_AREAS

ORIGIN = "https://example.test"
USERNAME = "chủ-cửa-hàng"
PASSWORD = "fixture-password-only"


@pytest.fixture
def client(tmp_path):
    if os.environ.get("RUN_POSTGRES_TESTS") != "1":
        pytest.skip("Set RUN_POSTGRES_TESTS=1 and provision an isolated PostgreSQL database")
    for directory in STORAGE_AREAS:
        (tmp_path / directory).mkdir()
    engine = runtime_engine()
    with TestClient(create_app(Settings(ORIGIN, tmp_path), engine), base_url=ORIGIN) as app_client:
        yield app_client
    engine.dispose()


def test_session_lifecycle_with_real_postgresql(client):
    assert client.get("/api/auth/me").status_code == 401
    credentials = {"username": USERNAME, "password": PASSWORD}

    response = client.post("/api/auth/login", json=credentials)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "invalid_origin"

    response = client.post("/api/auth/login", headers={"Origin": ORIGIN}, json={**credentials, "password": "bad"})
    assert response.status_code == 401

    response = client.post("/api/auth/login", headers={"Origin": ORIGIN}, json=credentials)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    cookie = response.headers["set-cookie"].lower()
    assert all(attribute in cookie for attribute in ("httponly", "secure", "samesite=strict", "path=/api"))
    original_cookie = client.cookies.get(COOKIE_NAME)
    csrf = response.json()["csrf_token"]
    assert client.get("/api/auth/me").json()["csrf_token"] == csrf
    assert client.post("/api/auth/logout", headers={"Origin": ORIGIN}).status_code == 403
    assert client.post("/api/auth/logout", headers={"Origin": "https://wrong.test", "X-CSRF-Token": csrf}).status_code == 403
    assert client.post("/api/auth/logout", headers={"Origin": ORIGIN, "X-CSRF-Token": csrf}).status_code == 204
    client.cookies.set(COOKIE_NAME, original_cookie)
    assert client.get("/api/auth/me").status_code == 401


def test_expired_session_is_rejected(client):
    response = client.post("/api/auth/login", headers={"Origin": ORIGIN},
                           json={"username": USERNAME, "password": PASSWORD})
    assert response.status_code == 200
    engine = create_engine(database_url(maintenance=True))
    try:
        with engine.begin() as connection:
            connection.execute(text("""
                UPDATE auth_sessions SET created_at = now() - interval '2 hours',
                                         expires_at = now() - interval '1 hour'
                WHERE revoked_at IS NULL
            """))
    finally:
        engine.dispose()
    assert client.get("/api/auth/me").status_code == 401


def test_readiness_and_single_owner(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/ready").json() == {"status": "ready"}
    with pytest.raises(ValueError, match="đã tồn tại"):
        create_owner("another-owner", PASSWORD)


def test_liveness_stays_available_if_readiness_fails(tmp_path):
    engine = create_engine("sqlite://")
    with TestClient(create_app(Settings(ORIGIN, tmp_path), engine)) as client:
        assert client.get("/api/health").status_code == 200
        response = client.get("/api/ready")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "not_ready"
    engine.dispose()


def test_unauthenticated_and_invalid_requests_use_safe_errors(tmp_path):
    engine = create_engine("sqlite://")
    with TestClient(create_app(Settings(ORIGIN, tmp_path), engine)) as client:
        result = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
        assert result.status_code == 403
        assert result.json()["error"]["code"] == "invalid_origin"
        result = client.post("/api/auth/login", headers={"Origin": ORIGIN}, json={"password": PASSWORD})
        assert result.status_code == 422
        assert PASSWORD not in result.text
        result = client.get("/api/auth/me")
        assert result.status_code == 401
        assert result.headers["cache-control"] == "no-store"
    engine.dispose()
