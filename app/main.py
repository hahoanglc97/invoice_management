import ipaddress
import json
import math
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import Settings
from app.extractor import DeepSeekExtractor, Extractor
from app.database import initialize_database
from app.images import InvalidInvoiceImage, InvoiceImageTooLarge, render_invoice_images
from app.invoices import (
    asset_path,
    commit_draft,
    create_draft,
    delete_invoice,
    create_product,
    create_supplier,
    extraction_status,
    find_invoice,
    list_invoices,
    parse_review_form,
    recover_interrupted_extractions,
    review_data,
    reopen_invoice,
    run_extraction,
    save_draft,
    search_catalog,
    start_extraction,
    submitted_review_data,
)
from app.security import issue_session, valid_session, verify_password

SESSION_COOKIE = "invoice_session"
LOCK_FAILURES = 5
LOCK_SECONDS = 15 * 60


@dataclass
class LoginAttempt:
    failures: int = 0
    locked_until: float = 0


def create_app(settings: Settings | None = None, *, extractor: Extractor | None = None) -> FastAPI:
    configured = settings or Settings.from_env()
    attempts: dict[str, LoginAttempt] = {}
    attempts_lock = threading.Lock()
    templates = Jinja2Templates(directory="app/templates")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        initialize_database(configured.data_dir)
        recover_interrupted_extractions(configured)
        yield

    app = FastAPI(lifespan=lifespan)
    app.state.settings = configured
    app.state.extractor = extractor or DeepSeekExtractor(
        configured.deepseek_api_key, configured.deepseek_base_url, configured.deepseek_model
    )
    app.mount("/static", StaticFiles(directory="app/static"), name="static")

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
        invoices = list_invoices(configured)
        return templates.TemplateResponse(
            request,
            "home.html",
            {
                "drafts": [invoice for invoice in invoices if invoice["status"] == "draft"],
                "committed": [invoice for invoice in invoices if invoice["status"] == "committed"],
            },
        )

    @app.get("/upload", response_class=HTMLResponse)
    async def upload_page(request: Request):
        return templates.TemplateResponse(request, "upload.html", {"error": ""})

    @app.post("/upload", response_class=HTMLResponse)
    async def upload_invoice(
        request: Request,
        background_tasks: BackgroundTasks,
        file: UploadFile | None = File(None),
        send_to_ai: str = Form("true"),
    ):
        if file is None:
            return _upload_error(request, templates, "Vui lòng chọn ảnh hóa đơn.", 400)
        if send_to_ai not in {"true", "false"}:
            return _upload_error(request, templates, "Lựa chọn trích xuất AI không hợp lệ.", 400)
        max_bytes = configured.max_upload_mb * 1024 * 1024
        original = await file.read(max_bytes + 1)
        if len(original) > max_bytes:
            return _upload_error(
                request,
                templates,
                f"Ảnh vượt quá giới hạn {configured.max_upload_mb} MB.",
                413,
            )
        try:
            display_jpeg, ai_jpeg, mime_type = render_invoice_images(original)
        except InvoiceImageTooLarge:
            return _upload_error(request, templates, "Ảnh có độ phân giải quá lớn.", 400)
        except InvalidInvoiceImage as error:
            message = str(error) or "Tệp tải lên không phải ảnh JPEG, PNG hoặc HEIC/HEIF hợp lệ."
            return _upload_error(request, templates, message, 400)

        invoice_id = create_draft(
            configured,
            original=original,
            original_name=file.filename,
            mime_type=mime_type,
            display_jpeg=display_jpeg,
            ai_jpeg=ai_jpeg,
            send_to_ai=send_to_ai == "true",
        )
        if send_to_ai == "true" and start_extraction(configured, invoice_id):
            background_tasks.add_task(run_extraction, configured, app.state.extractor, invoice_id)
        return RedirectResponse(f"/invoices/{invoice_id}", status_code=303)

    @app.get("/invoices/{invoice_id}", response_class=HTMLResponse)
    async def review_shell(request: Request, invoice_id: str):
        data = review_data(configured, invoice_id)
        if data is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy hóa đơn.")
        return templates.TemplateResponse(request, "review.html", data)

    @app.post("/invoices/{invoice_id}", response_class=HTMLResponse)
    async def update_invoice(request: Request, invoice_id: str):
        invoice = find_invoice(configured, invoice_id)
        if invoice is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy hóa đơn.")
        if invoice["status"] != "draft":
            raise HTTPException(status_code=409, detail="Chỉ có thể sửa nháp.")
        form_data = await request.form()
        action = form_data.get("action", "save")
        if action not in {"save", "commit"}:
            raise HTTPException(status_code=400, detail="Thao tác không hợp lệ.")
        values, errors = parse_review_form(form_data)
        if not errors:
            if not save_draft(configured, invoice_id, values):
                raise HTTPException(status_code=409, detail="Nháp không còn tồn tại.")
            if action == "commit":
                errors = commit_draft(configured, invoice_id)
                if not errors:
                    return RedirectResponse(f"/invoices/{invoice_id}", status_code=303)
            else:
                return RedirectResponse(f"/invoices/{invoice_id}", status_code=303)
        data = submitted_review_data(configured, invoice_id, values, errors)
        return templates.TemplateResponse(request, "review.html", data, status_code=422)

    @app.post("/invoices/{invoice_id}/reopen")
    async def reopen_committed_invoice(invoice_id: str):
        invoice = find_invoice(configured, invoice_id)
        if invoice is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy hóa đơn.")
        if invoice["status"] != "committed" or not reopen_invoice(configured, invoice_id):
            raise HTTPException(status_code=409, detail="Chỉ có thể mở lại hóa đơn đã ghi nhận.")
        return RedirectResponse(f"/invoices/{invoice_id}", status_code=303)

    @app.post("/invoices/{invoice_id}/delete")
    async def remove_invoice(invoice_id: str):
        if not delete_invoice(configured, invoice_id):
            raise HTTPException(status_code=404, detail="Không tìm thấy hóa đơn.")
        return RedirectResponse("/", status_code=303)

    @app.get("/invoices/{invoice_id}/status")
    async def invoice_extraction_status(invoice_id: str):
        status = extraction_status(configured, invoice_id)
        if status is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy hóa đơn.")
        return status

    @app.post("/invoices/{invoice_id}/extract")
    async def retry_extraction(
        invoice_id: str,
        background_tasks: BackgroundTasks,
        confirm_overwrite: bool = Form(False),
    ):
        invoice = find_invoice(configured, invoice_id)
        if invoice is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy hóa đơn.")
        if invoice["status"] != "draft":
            raise HTTPException(status_code=409, detail="Chỉ có thể trích xuất lại nháp.")
        if invoice["extraction_json"] and not confirm_overwrite:
            raise HTTPException(status_code=409, detail="Cần xác nhận trước khi ghi đè dữ liệu nháp.")
        if not start_extraction(configured, invoice_id, retry=True):
            raise HTTPException(status_code=409, detail="Hóa đơn chưa thể trích xuất lại.")
        background_tasks.add_task(run_extraction, configured, app.state.extractor, invoice_id)
        return RedirectResponse(f"/invoices/{invoice_id}", status_code=303)

    @app.get("/api/suppliers")
    async def search_suppliers(q: str = ""):
        return search_catalog(configured, "suppliers", q)

    @app.get("/api/products")
    async def search_products(q: str = ""):
        return search_catalog(configured, "products", q)

    @app.post("/api/suppliers")
    async def quick_create_supplier(request: Request):
        payload = await _json_payload(request)
        if not isinstance(payload.get("name"), str):
            raise HTTPException(status_code=422, detail="Nhập tên nhà cung cấp.")
        try:
            return create_supplier(configured, payload["name"])
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.post("/api/products")
    async def quick_create_product(request: Request):
        payload = await _json_payload(request)
        if not isinstance(payload.get("name"), str) or not isinstance(payload.get("unit"), str):
            raise HTTPException(status_code=422, detail="Nhập tên sản phẩm và đơn vị tính.")
        try:
            return create_product(
                configured, payload["name"], payload["unit"]
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.get("/invoices/{invoice_id}/image")
    async def invoice_image(invoice_id: str):
        return _invoice_file(configured, invoice_id, "display")

    @app.get("/invoices/{invoice_id}/original")
    async def invoice_original(invoice_id: str):
        invoice = find_invoice(configured, invoice_id)
        if invoice is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy hóa đơn.")
        path = asset_path(configured, invoice, "original")
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Không tìm thấy ảnh gốc.")
        return FileResponse(
            path,
            media_type=invoice["image_mime_type"],
            filename=invoice["original_upload_name"],
            content_disposition_type="attachment",
            headers={"Cache-Control": "private, no-store"},
        )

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


async def _json_payload(request: Request) -> dict:
    try:
        payload = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Dữ liệu JSON không hợp lệ.") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Dữ liệu JSON không hợp lệ.")
    return payload


def _upload_error(request: Request, templates: Jinja2Templates, message: str, status_code: int):
    return templates.TemplateResponse(
        request,
        "upload.html",
        {"error": message},
        status_code=status_code,
    )


def _invoice_file(settings: Settings, invoice_id: str, asset_name: str) -> FileResponse:
    invoice = find_invoice(settings, invoice_id)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy hóa đơn.")
    path = asset_path(settings, invoice, asset_name)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh hóa đơn.")
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store"},
    )


app = create_app()
