import calendar
import ipaddress
import json
import math
import threading
import time
from datetime import date, datetime, timedelta, timezone
from contextlib import asynccontextmanager
from dataclasses import dataclass
from io import BytesIO
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from openpyxl import Workbook
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import Settings
from app.extractor import DeepSeekExtractor, Extractor
from app.database import initialize_database
from app.images import InvalidInvoiceImage, InvoiceImageTooLarge, render_invoice_images
from app.invoices import (
    asset_path,
    create_draft,
    delete_invoice,
    create_product,
    create_supplier,
    extraction_status,
    find_invoice,
    list_invoices,
    line_report,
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
    templates.env.finalize = lambda value: "" if value is None else value
    templates.env.filters["money"] = _format_money
    templates.env.filters["invoice_date"] = _format_invoice_date
    templates.env.filters["upload_time"] = _format_upload_time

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

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon():
        return FileResponse("app/static/favicon.svg", media_type="image/svg+xml")

    @app.middleware("http")
    async def require_session(request: Request, call_next):
        path = request.url.path
        if path in {"/health", "/login", "/favicon.ico"} or path.startswith("/static/"):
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

    @app.get("/lines", response_class=HTMLResponse)
    async def committed_lines(request: Request):
        filters = _line_filters(request, validate_range=False)
        report = line_report(configured, **filters["query"])
        export_query = urlencode(filters["values"])
        return templates.TemplateResponse(
            request,
            "lines.html",
            {**filters, **report, "export_query": export_query},
            status_code=422 if filters["date_error"] else 200,
        )

    @app.get("/lines.xlsx")
    async def export_committed_lines(request: Request):
        filters = _line_filters(request)
        report = line_report(configured, **filters["query"])
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Dòng hàng"
        sheet.append(["Ngày", "Nhà cung cấp", "Số hóa đơn", "Sản phẩm", "Tên in", "Số lượng", "Đơn vị", "Đơn giá (đ)", "Thành tiền (đ)"])
        for row in report["rows"]:
            quantity = float(row["quantity"]) if row["quantity"] is not None else None
            sheet.append([
                date.fromisoformat(row["invoice_date"]), row["supplier_name"], row["invoice_number"],
                row["product_name"], row["printed_name"], quantity, row["unit"],
                row["unit_price"], row["amount"],
            ])
        for cells in sheet.iter_rows(min_row=2):
            for cell in cells:
                if isinstance(cell.value, str):
                    cell.data_type = "s"  # never evaluate invoice text as a formula
        total_row = sheet.max_row + 1
        sheet.append(["Tổng", None, None, None, None, None, None, None, report["total"]])
        sheet.freeze_panes = "A2"
        if total_row > 2:
            sheet.auto_filter.ref = f"A1:I{total_row - 1}"
        for row_index in range(2, total_row + 1):
            sheet.cell(row_index, 1).number_format = "dd/mm/yyyy"
            sheet.cell(row_index, 6).number_format = "0.###"
            sheet.cell(row_index, 8).number_format = "#,##0"
            sheet.cell(row_index, 9).number_format = "#,##0"
        for column, width in enumerate((13, 28, 18, 24, 24, 14, 14, 18, 20), start=1):
            sheet.column_dimensions[chr(64 + column)].width = width
        output = BytesIO()
        workbook.save(output)
        start = filters["date_from"] or "tat-ca"
        end = filters["date_to"] or "tat-ca"
        return Response(
            output.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="dong-hang-{start}-{end}.xlsx"' },
        )

    @app.get("/upload", response_class=HTMLResponse)
    async def upload_page(request: Request):
        return templates.TemplateResponse(
            request, "upload.html", {"error": "", "max_upload_mb": configured.max_upload_mb}
        )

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
        data["save_result"] = request.query_params.get("saved", "")
        return templates.TemplateResponse(request, "review.html", data)

    @app.post("/invoices/{invoice_id}", response_class=HTMLResponse)
    async def update_invoice(request: Request, invoice_id: str):
        invoice = find_invoice(configured, invoice_id)
        if invoice is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy hóa đơn.")
        if invoice["status"] != "draft":
            raise HTTPException(status_code=409, detail="Chỉ có thể sửa nháp.")
        if invoice["extraction_status"] in {"pending", "running"}:
            raise HTTPException(status_code=409, detail="Hãy chờ trích xuất xong trước khi sửa nháp.")
        form_data = await request.form()
        action = form_data.get("action", "save")
        if action not in {"save", "commit"}:
            raise HTTPException(status_code=400, detail="Thao tác không hợp lệ.")
        values, errors = parse_review_form(form_data)
        if not errors:
            errors = save_draft(configured, invoice_id, values, commit=action == "commit")
            if errors is None:
                raise HTTPException(status_code=409, detail="Trạng thái hóa đơn đã thay đổi. Hãy tải lại trang.")
            if not errors:
                return RedirectResponse(f"/invoices/{invoice_id}?saved={action}", status_code=303)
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
        try:
            started = start_extraction(
                configured, invoice_id, retry=True, confirm_overwrite=confirm_overwrite,
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        if not started:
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


def _format_money(value: int | None) -> str:
    return "—" if value is None else f"{value:,}".replace(",", ".")


def _format_upload_time(value: str) -> str:
    uploaded = datetime.fromisoformat(value)
    if uploaded.tzinfo is None:
        uploaded = uploaded.replace(tzinfo=timezone.utc)
    return uploaded.astimezone(ZoneInfo("Asia/Ho_Chi_Minh")).strftime("%d/%m/%Y %H:%M:%S")


def _format_invoice_date(value: str) -> str:
    return date.fromisoformat(value).strftime("%d/%m/%Y")


def _line_filters(request: Request, *, validate_range: bool = True) -> dict:
    today = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date()
    first_day_date = today.replace(day=1)
    first_day = first_day_date.isoformat()
    previous_month_last_day = first_day_date - timedelta(days=1)
    previous_month_first_day = previous_month_last_day.replace(day=1)

    def parse_date(name: str, default: str) -> str | None:
        raw = request.query_params.get(name, default).strip()
        if not raw:
            return None
        try:
            parsed = date.fromisoformat(raw)
        except ValueError:
            raise HTTPException(status_code=422, detail="Ngày lọc không hợp lệ.") from None
        if parsed.isoformat() != raw:
            raise HTTPException(status_code=422, detail="Ngày lọc không hợp lệ.")
        return raw

    def parse_id(name: str) -> int | None:
        raw = request.query_params.get(name, "").strip()
        if not raw:
            return None
        try:
            value = int(raw)
        except ValueError:
            raise HTTPException(status_code=422, detail="Bộ lọc không hợp lệ.") from None
        if value < 1:
            raise HTTPException(status_code=422, detail="Bộ lọc không hợp lệ.") from None
        return value

    if request.query_params.get("period") == "month":
        try:
            year = int(request.query_params.get("year", ""))
            month = int(request.query_params.get("month", ""))
            start = date(year, month, 1)
            end = date(year, month, calendar.monthrange(year, month)[1])
        except (ValueError, OverflowError):
            raise HTTPException(status_code=422, detail="Tháng hoặc năm không hợp lệ.") from None
        date_from, date_to = start.isoformat(), end.isoformat()
    else:
        date_from = parse_date("from", first_day)
        date_to = parse_date("to", today.isoformat())
    date_error = ""
    if date_from and date_to and date_from > date_to:
        date_error = "Ngày bắt đầu phải trước hoặc bằng ngày kết thúc."
        if validate_range:
            raise HTTPException(status_code=422, detail=date_error)
    supplier_id = parse_id("supplier")
    product_id = parse_id("product")
    query = request.query_params.get("q", "").strip()
    common_filters = {"supplier": supplier_id or "", "product": product_id or "", "q": query}
    this_month_url = "/lines?" + urlencode({"from": first_day, "to": today.isoformat(), **common_filters})
    previous_month_url = "/lines?" + urlencode(
        {"from": previous_month_first_day.isoformat(), "to": previous_month_last_day.isoformat(), **common_filters}
    )
    return {
        "date_error": date_error,
        "date_from": date_from or "",
        "date_to": date_to or "",
        "supplier_filter": str(supplier_id or ""),
        "product_filter": str(product_id or ""),
        "quick_query": query,
        "values": {"from": date_from or "", "to": date_to or "", "supplier": supplier_id or "", "product": product_id or "", "q": query},
        "query": {"date_from": date_from, "date_to": date_to, "supplier_id": supplier_id, "product_id": product_id, "query": query},
        "this_month_active": date_from == first_day and date_to == today.isoformat(),
        "previous_month_active": date_from == previous_month_first_day.isoformat() and date_to == previous_month_last_day.isoformat(),
        "this_month_url": this_month_url,
        "previous_month_url": previous_month_url,
    }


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
        {"error": message, "max_upload_mb": request.app.state.settings.max_upload_mb},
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
