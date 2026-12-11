from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.security import hash_password, verify_password


def test_health_is_public_and_application_pages_require_a_session(app_factory):
    app = app_factory()
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        login_page = client.get("/login")
        assert login_page.status_code == 200
        assert "Đăng nhập" in login_page.text
        response = client.get("/", follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/login"
        assert client.get("/", headers={"Accept": "application/json"}).status_code == 401
        assert client.get("/invoices/1/image", follow_redirects=False).status_code == 303
        assert app.state.settings.data_dir.exists()
        database = app.state.settings.data_dir / "invoices.sqlite3"
        assert database.is_file()


def test_login_sets_signed_thirty_day_http_only_cookie_and_logout_clears_it(app_factory):
    with TestClient(app_factory()) as client:
        response = client.post(
            "/login",
            data={"password": "correct horse battery staple"},
            follow_redirects=False,
        )

        assert response.status_code == 303
        assert response.headers["location"] == "/"
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie
        assert "samesite=lax" in cookie
        assert "max-age=2592000" in cookie
        assert "secure" not in cookie
        assert client.get("/").status_code == 200

        logout = client.post("/logout", follow_redirects=False)
        assert logout.status_code == 303
        assert "max-age=0" in logout.headers["set-cookie"].lower()
        assert client.get("/", follow_redirects=False).status_code == 303


def test_wrong_password_is_rejected_then_fifth_failure_locks_client(app_factory, monkeypatch):
    import app.main as main

    now = 1_000.0
    monkeypatch.setattr(main.time, "monotonic", lambda: now)
    client = TestClient(app_factory(), client=("192.0.2.10", 1234))

    for _ in range(4):
        assert client.post("/login", data={"password": "wrong"}).status_code == 401

    locked = client.post("/login", data={"password": "wrong"})
    assert locked.status_code == 429
    assert locked.headers["retry-after"] == "900"
    assert client.post(
        "/login", data={"password": "correct horse battery staple"}
    ).status_code == 429

    now += 901
    assert client.post(
        "/login", data={"password": "correct horse battery staple"}, follow_redirects=False
    ).status_code == 303


def test_forwarded_client_ip_is_trusted_only_for_loopback_bind(app_factory):
    app = app_factory(bind="127.0.0.1")
    first = TestClient(app, client=("192.0.2.10", 1234))
    second = TestClient(app, client=("192.0.2.11", 1234))
    for _ in range(5):
        first.post("/login", data={"password": "wrong"}, headers={"CF-Connecting-IP": "198.51.100.4"})
    assert second.post(
        "/login", data={"password": "wrong"}, headers={"CF-Connecting-IP": "198.51.100.4"}
    ).status_code == 429

    non_loopback = TestClient(app_factory(bind="0.0.0.0"), client=("192.0.2.12", 1234))
    for attempt in range(5):
        non_loopback.post(
            "/login", data={"password": "wrong"},
            headers={"CF-Connecting-IP": f"203.0.113.{attempt + 1}"},
        )
    assert non_loopback.post(
        "/login", data={"password": "correct horse battery staple"}, headers={"CF-Connecting-IP": "203.0.113.5"}
    ).status_code == 429


def test_cookie_secure_setting_supports_auto_true_and_false(app_factory):
    for secure_setting, forwarded, expected in (
        ("auto", "https", True),
        ("auto", "http", False),
        ("true", "http", True),
        ("false", "https", False),
    ):
        client = TestClient(app_factory(cookie_secure=secure_setting))
        response = client.post(
            "/login",
            data={"password": "correct horse battery staple"},
            headers={"X-Forwarded-Proto": forwarded},
            follow_redirects=False,
        )
        assert response.status_code == 303, (secure_setting, forwarded, response.text)
        assert ("secure" in response.headers["set-cookie"].lower()) is expected


def test_hash_uses_compose_safe_scrypt_format_and_verifies_password():
    encoded = hash_password("example password")

    assert encoded.startswith("scrypt:")
    assert "$" not in encoded
    assert verify_password("example password", encoded)
    assert not verify_password("other password", encoded)


def test_password_hash_command_prompts_twice_and_prints_env_line(monkeypatch, capsys):
    from app import password_hash

    answers = iter(("example password", "example password"))
    monkeypatch.setattr(password_hash, "getpass", lambda _prompt: next(answers))

    password_hash.main()

    output = capsys.readouterr().out.strip()
    assert output.startswith("APP_PASSWORD_HASH=scrypt:")
    assert "$" not in output


def test_session_token_expires_and_secret_rotation_invalidates_it(app_factory, monkeypatch):
    import app.security as security

    now = 1_900_000_000
    monkeypatch.setattr(security.time, "time", lambda: now)
    client = TestClient(app_factory())
    client.post(
        "/login", data={"password": "correct horse battery staple"}, follow_redirects=False
    )
    token = client.cookies.get("invoice_session")
    assert token

    expired_client = TestClient(app_factory(secret_key="changed-secret-key-that-is-at-least-32-bytes"))
    expired_client.cookies.set("invoice_session", token)
    assert expired_client.get("/", follow_redirects=False).status_code == 303

    monkeypatch.setattr(security.time, "time", lambda: now + 30 * 24 * 60 * 60)
    assert client.get("/", follow_redirects=False).status_code == 303


def test_startup_requires_password_hash_and_secret(monkeypatch):
    monkeypatch.setattr("app.config.os.environ", {})

    try:
        Settings.from_env()
    except ValueError as error:
        assert "APP_PASSWORD_HASH" in str(error)
    else:
        raise AssertionError("missing password hash must stop startup")

    monkeypatch.setattr(
        "app.config.os.environ",
        {"APP_PASSWORD_HASH": hash_password("password")},
    )
    try:
        Settings.from_env()
    except ValueError as error:
        assert "SECRET_KEY" in str(error)
    else:
        raise AssertionError("missing secret key must stop startup")
