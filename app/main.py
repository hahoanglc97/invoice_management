import ipaddress
import math
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import Settings
from app.database import initialize_database
from app.security import issue_session, valid_session, verify_password

SESSION_COOKIE = "invoice_session"
LOCK_FAILURES = 5
LOCK_SECONDS = 15 * 60


@dataclass
class LoginAttempt:
    failures: int = 0
    locked_until: float = 0


def create_app(settings: Settings | None = None) -> FastAPI:
    configured = settings or Settings.from_env()
    attempts: dict[str, LoginAttempt] = {}
    attempts_lock = threading.Lock()
    templates = Jinja2Templates(directory="app/templates")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        initialize_database(configured.data_dir)
        yield

    app = FastAPI(lifespan=lifespan)
    app.state.settings = configured

    @app.middleware("http")
    async def require_session(request: Request, call_next):
        path = request.url.path
        if path in {"/health", "/login"} or path.startswith("/static/"):
            return await call_next(request)
        token = request.cookies.get(SESSION_COOKIE, "")
        if not valid_session(token, configured.secret_key):
            if "application/json" in request.headers.get("accept", "") or path.startswith("/api/"):
                return JSONResponse({"detail": "Cần đăng nhập."}, status_code=401)
            return RedirectResponse("/login", status_code=303)
        return await call_next(request)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request):
        return templates.TemplateResponse(request, "login.html", {"error": ""})

    @app.post("/login", response_class=HTMLResponse)
    async def login(request: Request, password: str = Form(...)):
        address = _client_address(request, configured.bind)
        now = time.monotonic()
        with attempts_lock:
            attempt = attempts.setdefault(address, LoginAttempt())
            if attempt.locked_until > now:
                retry_after = max(1, math.ceil(attempt.locked_until - now))
                response = templates.TemplateResponse(
                    request,
                    "login.html",
                    {"error": "Đăng nhập tạm khóa. Vui lòng thử lại sau 15 phút."},
                    status_code=429,
                )
                response.headers["Retry-After"] = str(retry_after)
                return response
            if attempt.locked_until:
                attempt.failures = 0
                attempt.locked_until = 0

        if not verify_password(password, configured.password_hash):
            with attempts_lock:
                attempt = attempts.setdefault(address, LoginAttempt())
                attempt.failures += 1
                if attempt.failures >= LOCK_FAILURES:
                    attempt.locked_until = now + LOCK_SECONDS
                    response = templates.TemplateResponse(
                        request,
                        "login.html",
                        {"error": "Đăng nhập tạm khóa. Vui lòng thử lại sau 15 phút."},
                        status_code=429,
                    )
                    response.headers["Retry-After"] = str(LOCK_SECONDS)
                    return response
            return templates.TemplateResponse(
                request,
                "login.html",
                {"error": "Mật khẩu không đúng."},
                status_code=401,
            )

        with attempts_lock:
            attempts.pop(address, None)
        response = RedirectResponse("/", status_code=303)
        secure = _secure_cookie(configured.cookie_secure, request)
        response.set_cookie(
            SESSION_COOKIE,
            issue_session(configured.secret_key, configured.session_days),
            max_age=configured.session_days * 24 * 60 * 60,
            httponly=True,
            samesite="lax",
            secure=secure,
            path="/",
        )
        return response

    @app.post("/logout")
    async def logout():
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax")
        return response

    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request):
        return templates.TemplateResponse(request, "home.html", {})

    return app


def _secure_cookie(setting: str, request: Request) -> bool:
    if setting == "true":
        return True
    if setting == "false":
        return False
    forwarded = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
    return forwarded == "https"


def _client_address(request: Request, bind: str) -> str:
    try:
        if ipaddress.ip_address(bind).is_loopback:
            forwarded_address = request.headers.get("cf-connecting-ip", "").strip()
            if forwarded_address:
                try:
                    return str(ipaddress.ip_address(forwarded_address))
                except ValueError:
                    pass
    except ValueError:
        pass
    return request.client.host if request.client else "unknown"


app = create_app()
