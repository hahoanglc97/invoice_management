"""Read-only reports, dashboard, and bounded exports."""
import csv
import io
import threading
from contextlib import suppress
from tempfile import SpooledTemporaryFile
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from pydantic import ValidationError
from sqlalchemy import text
from starlette.background import BackgroundTask

from app.invoices import business as b
from app.reporting import query_tools as tools
from app.reporting import reports as r


def build_reports(database, require_session):
    router = APIRouter(prefix="/api", dependencies=[Depends(require_session)])
    export_slot = threading.Lock()

    def scope_params(date_from: date | None = None, date_to: date | None = None,
                     supplier_id: UUID | None = None, product_id: UUID | None = None):
        try:
            return r.Scope(date_from=date_from, date_to=date_to, supplier_id=supplier_id, product_id=product_id)
        except ValidationError:
            raise b.invalid("Khoảng ngày không hợp lệ.") from None

    def supplier_filter(supplier_ids, scope):
        try:
            ids = [UUID(value) for value in supplier_ids.split(",")] if supplier_ids else []
        except ValueError:
            raise b.invalid("Mã nhà cung cấp không hợp lệ.") from None
        if len(ids) > 20 or (ids and scope.supplier_id):
            raise b.invalid("Bộ lọc nhà cung cấp không hợp lệ.")
        return ids

    @router.get("/reports/purchases")
    def purchases(scope: r.Scope = Depends(scope_params), view: Literal["items", "invoices"] = "invoices",
                  cursor: UUID | None = None, limit: int = Query(30, ge=1, le=100),
                  latest: bool = False, supplier_ids: str = Query("", max_length=750)):
        if latest and (view != "items" or not scope.product_id):
            raise b.invalid("Hãy chọn sản phẩm để xem giá mới nhất.")
        with database.connect() as connection:
            rows, next_cursor = r.records(connection, view, scope, limit=limit, cursor=cursor, latest=latest,
                                         supplier_ids=supplier_filter(supplier_ids, scope))
        return b.wire({"items": rows, "next_cursor": next_cursor})

    @router.get("/products/{product_id}/history")
    def history(product_id: UUID, args: r.Scope = Depends(scope_params), cursor: UUID | None = None,
                limit: int = Query(30, ge=1, le=100), latest: bool = False):
        values = args.model_dump(exclude={"product_id"}, exclude_none=True) | {"product_id": product_id, "cursor": cursor, "limit": limit}
        with database.connect() as connection:
            return tools.execute(connection, "get_latest_purchase_prices" if latest else "get_purchase_history", values)

    @router.get("/dashboard")
    def dashboard(scope: r.Scope = Depends(scope_params)):
        with database.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            summary = r.summary(connection, scope)
            where, params = r.condition(scope, items=bool(scope.product_id))
            source = r.ITEM_FROM if scope.product_id else r.INVOICE_FROM
            amounts = "li.net_amount" if scope.product_id else "i.total_amount"
            daily = connection.execute(text(f"""
                SELECT i.invoice_date, sum({amounts}) AS total_amount {source}
                WHERE {where} GROUP BY i.invoice_date ORDER BY i.invoice_date DESC LIMIT 90
            """), params).mappings().all()
            where, params = r.condition(scope)
            pending = connection.scalar(text("""SELECT count(*) FROM review_tasks t
                JOIN invoices i ON i.id=t.invoice_id WHERE t.status='pending' AND i.version=t.invoice_version
                AND i.status IN ('ready','needs_review')"""))
            failed = connection.scalar(text("SELECT count(*) FROM processing_jobs WHERE status='failed'"))
            recent = connection.execute(text(f"""
                SELECT {r.INVOICE_COLUMNS} {r.INVOICE_FROM} WHERE {where}
                ORDER BY i.invoice_date DESC,i.id LIMIT 10
            """), params).mappings().all()
            return b.wire({**summary, "pending_reviews": pending, "failed_jobs": failed,
                           "daily": [dict(row) for row in daily][::-1], "recent": [dict(row) for row in recent]})

    @router.get("/exports/purchases")
    def export(scope: r.Scope = Depends(scope_params), format: Literal["csv", "xlsx"] = "csv",
               view: Literal["items", "invoices"] = "invoices", latest: bool = False,
               supplier_ids: str = Query("", max_length=750)):
        if latest and (view != "items" or not scope.product_id):
            raise b.invalid("Hãy chọn sản phẩm để xuất giá mới nhất.")
        ids = supplier_filter(supplier_ids, scope)
        if not export_slot.acquire(blocking=False):
            raise b.BusinessError(429, "export_busy", "Đang xuất báo cáo. Vui lòng thử lại.")
        file = None
        sheet = None
        fields = tools.ITEM_VIEW if view == "items" else [
            ("invoice_date", "Ngày mua"), ("invoice_number", "Số hóa đơn"), ("supplier_name", "Nhà cung cấp"),
            ("total_amount", "Tiền (VND)")]
        fields = fields + [("invoice_id" if view == "items" else "id", "Mã hóa đơn")]
        try:
            file = SpooledTemporaryFile(max_size=512 * 1024, mode="w+b")
            if format == "csv":
                wrapper = io.TextIOWrapper(file, encoding="utf-8-sig", newline="", write_through=True)
                append = csv.writer(wrapper).writerow
            else:
                workbook = Workbook(write_only=True)
                sheet = workbook.create_sheet("Mua hàng")
                append = sheet.append
            append([label for _, label in fields])
            with database.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
                cursor = None
                count = 0
                while True:
                    rows, cursor = r.records(connection, view, scope, limit=500, cursor=cursor, latest=latest,
                                             supplier_ids=ids)
                    count += len(rows)
                    if count > 10000:
                        raise b.invalid("Hãy thu hẹp bộ lọc để xuất tối đa 10.000 dòng.")
                    for row in rows:
                        values = []
                        for field, _ in fields:
                            entry = row.get(field)
                            value = tools.display(entry) if entry is not None else ""
                            if isinstance(entry, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
                                value = "'" + value
                            if format == "xlsx":
                                value = ILLEGAL_CHARACTERS_RE.sub(lambda match: f"\\x{ord(match.group()):02x}", value)
                            values.append(value)
                        append(values)
                    if cursor is None:
                        break
            if format == "csv":
                wrapper.detach()
            else:
                workbook.save(file)
            file.seek(0)
        except BaseException:
            if sheet is not None and sheet._writer is not None:
                with suppress(OSError, ValueError):
                    if not sheet.closed:
                        sheet.close()
                    sheet._writer.cleanup()
            try:
                if file is not None:
                    file.close()
            finally:
                export_slot.release()
            raise

        def close():
            if not file.closed:
                file.close()
                export_slot.release()

        def chunks():
            try:
                while block := file.read(65536):
                    yield block
            finally:
                close()

        media = "text/csv; charset=utf-8" if format == "csv" else (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        return StreamingResponse(chunks(), media_type=media, background=BackgroundTask(close),
                                 headers={"Content-Disposition": f'attachment; filename="mua-hang.{format}"'})

    return router
