import hmac
import re
from asyncio import Lock
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.core.auth import COOKIE_NAME, AuthSession, Login, get_session, login, revoke
from app.invoices.business import BusinessError
from app.invoices.business_routes import build_router
from app.conversation.chat_routes import build_chat_router
from app.core.config import Settings
from app.core.db import check_database, runtime_engine
from app.ingestion.intake import build_intake
from app.core.operations import build_operations
from app.invoices.review_routes import build_review_router
from app.reporting.report_routes import build_reports
from app.core.storage import OriginalStorage, StorageError


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message


class Health(BaseModel):
    status: str


def error_response(request: Request, status: int, code: str, message: str, fields=None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "field_errors": fields or [],
                           "request_id": request.state.request_id}},
    )


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    database = engine if engine is not None else runtime_engine()
    storage = OriginalStorage(settings.storage_root)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            if engine is None:
                database.dispose()

    app = FastAPI(
        title="Quản lý hóa đơn", openapi_url="/api/openapi.json", redirect_slashes=False,
        docs_url=None, redoc_url=None, lifespan=lifespan,
    )

    @app.middleware("http")
    async def response_headers(request: Request, call_next):
        request.state.request_id = str(uuid4())
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(APIError)
    @app.exception_handler(BusinessError)
    async def domain_error(request: Request, error: APIError | BusinessError):
        return error_response(request, error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError):
        problems = error.errors()
        malformed = any(problem["type"] == "json_invalid" for problem in problems)
        fields = [{"path": ".".join(str(part) for part in problem["loc"]),
                   "code": problem["type"], "message": "Giá trị không hợp lệ."} for problem in problems]
        return error_response(request, 400 if malformed else 422, "invalid_request",
                              "Yêu cầu không hợp lệ.", fields)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        response = error_response(request, error.status_code, "http_error", "Không thể xử lý yêu cầu.")
        response.headers.update(error.headers or {})
        return response

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, error: SQLAlchemyError):
        return error_response(request, 503, "database_unavailable", "Cơ sở dữ liệu chưa sẵn sàng.")

    def require_origin(request: Request) -> None:
        if request.headers.getlist("origin") != [settings.origin]:
            raise APIError(403, "invalid_origin", "Nguồn gửi yêu cầu không hợp lệ.")

    def require_session(request: Request) -> tuple[str, AuthSession]:
        token = request.cookies.get(COOKIE_NAME, "")
        session = get_session(database, token) if re.fullmatch(r"[A-Za-z0-9_-]{43}", token) else None
        if session is None:
            raise APIError(401, "authentication_required", "Vui lòng đăng nhập.")
        return token, session

    def check_csrf(request, session):
        supplied = request.headers.get("x-csrf-token", "")
        if not re.fullmatch(r"[a-f0-9]{64}", supplied) or not hmac.compare_digest(supplied, session.csrf_token):
            raise APIError(403, "invalid_csrf", "Mã bảo vệ phiên không hợp lệ.")

    def require_write(request: Request, identity: tuple[str, AuthSession] = Depends(require_session)) -> str:
        require_origin(request)
        check_csrf(request, identity[1])
        return identity[1].username

    image_slot = Lock()
    app.include_router(build_router(database, storage, require_session, require_write, image_slot))
    app.include_router(build_intake(database, storage, require_session, require_write, image_slot))
    app.include_router(build_review_router(database, require_session, require_write))
    app.include_router(build_chat_router(database, require_session, require_write))
    app.include_router(build_reports(database, require_session))
    app.include_router(build_operations(database, storage, require_session, require_write))

    @app.post("/api/auth/login", response_model=AuthSession)
    def sign_in(credentials: Login, request: Request, response: Response):
        require_origin(request)
        result = login(database, credentials, settings.session_hours)
        if result is None:
            raise APIError(401, "invalid_credentials", "Tên đăng nhập hoặc mật khẩu không đúng.")
        token, session = result
        response.set_cookie(COOKIE_NAME, token, max_age=settings.session_hours * 3600, path="/api",
                            httponly=True, samesite="strict", secure=settings.secure_cookie)
        return session

    @app.get("/api/auth/me", response_model=AuthSession)
    def me(request: Request):
        return require_session(request)[1]

    @app.post("/api/auth/logout", status_code=204)
    def sign_out(request: Request):
        require_origin(request)
        token, session = require_session(request)
        check_csrf(request, session)
        revoke(database, token)
        response = Response(status_code=204)
        response.delete_cookie(COOKIE_NAME, path="/api", httponly=True, samesite="strict",
                               secure=settings.secure_cookie)
        return response

    @app.get("/api/health", response_model=Health)
    def health():
        return Health(status="ok")

    @app.get("/api/ready", response_model=Health)
    def ready():
        try:
            if check_database(database):
                storage.check()
                return Health(status="ready")
        except (SQLAlchemyError, OSError, StorageError):
            pass
        raise APIError(503, "not_ready", "Hệ thống chưa sẵn sàng.")

    return app
