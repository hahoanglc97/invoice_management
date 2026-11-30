"""Validated function registry. Results are rendered by the application, never by a model."""

from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import Field, ValidationError
from sqlalchemy import text

from app.invoices import business as b
from app.reporting import reports as r
from app.invoices.business_schemas import Input


class Purchase(r.Scope):
    product_name: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    supplier_name: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    cursor: UUID | None = None
    limit: r.PageLimit = 20
    supplier_ids: list[UUID] = Field(default_factory=list, max_length=20)


class Citation(Input):
    invoice_id: UUID
    invoice_item_id: UUID | None
    invoice_page_id: UUID
    asset_id: UUID
    page_number: int
    bbox: list[int] | None
    content_url: str


class Result(Input):
    title: str
    columns: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    link: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    invoice_ids: list[UUID] = Field(default_factory=list)
    next_cursor: UUID | None = None
    truncated: bool = False


TOOLS = {
    "search_products": (r.Lookup, "Tìm sản phẩm, trả cả biến thể"),
    "search_suppliers": (r.Lookup, "Tìm nhà cung cấp"),
    "get_purchase_history": (Purchase, "Lịch sử mua của một sản phẩm"),
    "get_latest_purchase_prices": (Purchase, "Quan sát giá vào ngày mua mới nhất"),
    "compare_supplier_prices": (Purchase, "So sánh giá mua trung bình theo trọng số giữa nhà cung cấp"),
    "get_purchase_summary": (Purchase, "Tổng tiền và số hóa đơn theo khoảng ngày"),
    "get_invoice_details": (r.InvoiceKey, "Chi tiết hóa đơn đã ghi nhận theo ID"),
    "get_invoice_evidence": (r.InvoiceKey, "Ảnh nguồn của hóa đơn đã ghi nhận"),
    "list_pending_reviews": (r.Pending, "Danh sách mục đối chiếu đang chờ"),
    "resolve_review_task": (r.Proposal, "Xem trước giá trị cho mục đối chiếu, không ghi dữ liệu"),
    "propose_invoice_update": (r.Proposal, "Xem trước chỉnh sửa hóa đơn, không ghi dữ liệu"),
}


def declarations():
    for name, (model, description) in TOOLS.items():
        schema = model.model_json_schema()
        # Constraints remain enforced by Pydantic; the provider receives the portable subset.
        def clean(spec):
            for key in ("default", "title", "format", "pattern", "minimum", "maximum",
                        "minLength", "maxLength", "maxItems"):
                spec.pop(key, None)
            for key in ("properties", "$defs"):
                for child in spec.get(key, {}).values():
                    clean(child)
            if "properties" in spec:
                spec["required"] = list(spec["properties"])
                spec["additionalProperties"] = False
            for child in spec.get("anyOf", []):
                clean(child)
            if isinstance(spec.get("items"), dict):
                clean(spec["items"])
        clean(schema)
        yield {"type": "function", "name": name, "description": description, "parameters": schema, "strict": True}


def display(value):
    if isinstance(value, Decimal):
        fixed = format(value, "f")
        return fixed.rstrip("0").rstrip(".") if "." in fixed else fixed
    return str(value) if value is not None else "—"


def table(title, records, columns, **extra):
    return Result(title=title, columns=[label for _, label in columns],
                  rows=[[display(row.get(key)) for key, _ in columns] for row in records], **extra)


def catalog(connection, name, q, limit, *, exact=False):
    fields = "id,canonical_name AS name,brand,variant,net_content,content_unit,base_unit" if name == "products" else "id,name"
    predicate = ("normalized_name=lower(unaccent(:q))" if exact else
                 "strpos(normalized_name,lower(unaccent(:q)))>0")
    return [dict(row) for row in connection.execute(text(
        f"SELECT {fields} FROM {name} WHERE {predicate} ORDER BY normalized_name,id LIMIT :limit"
    ), {"q": q.strip(), "limit": limit}).mappings()]


def scope_for(connection, args):
    values = args.model_dump(include=set(r.Scope.model_fields), exclude_none=True)
    for name, identifier, catalog_name in (("product_name", "product_id", "products"),
                                            ("supplier_name", "supplier_id", "suppliers")):
        if getattr(args, name):
            if identifier in values:
                raise b.invalid("Chỉ định tên hoặc mã cho mỗi bộ lọc.")
            matches = catalog(connection, catalog_name, getattr(args, name), 2, exact=True)
            if len(matches) != 1:
                raise b.invalid("Tên chưa khớp duy nhất. Hãy chọn đúng sản phẩm hoặc nhà cung cấp trong báo cáo.")
            values[identifier] = matches[0]["id"]
    return r.Scope.model_validate(values)


ITEM_VIEW = [("invoice_date", "Ngày mua"), ("supplier_name", "Nhà cung cấp"),
             ("product_name", "Sản phẩm"), ("variant", "Biến thể"), ("base_unit", "ĐVT"),
             ("base_quantity", "SL"), ("net_amount", "Tiền (VND)"), ("effective_unit_price", "Đơn giá (VND)")]
PRICE_VIEW = [("supplier_name", "Nhà cung cấp"), ("observations", "Số dòng"), ("base_quantity", "Tổng SL"),
              ("free_quantity", "SL miễn phí"), ("net_amount", "Tiền (VND)"), ("weighted_unit_price", "Bình quân (VND)")]
EMPTY = "Không tìm thấy dữ liệu mua hàng đã ghi nhận."


def purchase(connection, name, args):
    scope = scope_for(connection, args)
    if args.supplier_ids and name != "compare_supplier_prices":
        raise b.invalid("Danh sách nhà cung cấp chỉ dùng khi so sánh.")
    if name == "get_purchase_summary":
        row = r.summary(connection, scope)
        return table("Tổng hợp mua hàng" if row["invoice_count"] else EMPTY, [row], [
            ("invoice_count", "Hóa đơn"), ("supplier_count", "Nhà cung cấp"),
            ("product_count", "Sản phẩm"), ("total_amount", "Tiền (VND)"),
        ], link=r.report_link(scope, "items" if scope.product_id else "invoices"))
    if not scope.product_id:
        raise b.invalid("Hãy chọn đúng một sản phẩm để so sánh cùng đơn vị cơ sở.")
    if name == "compare_supplier_prices":
        if scope.supplier_id and args.supplier_ids:
            raise b.invalid("Chỉ dùng một kiểu bộ lọc nhà cung cấp.")
        rows, more = r.weighted(connection, scope, by_supplier=True, supplier_ids=args.supplier_ids, limit=args.limit)
        if rows:
            unit = connection.scalar(text("SELECT base_unit FROM products WHERE id=:id"), {"id": scope.product_id})
            for row in rows:
                row["base_unit"] = unit
        return table("Giá mua lịch sử theo nhà cung cấp" if rows else EMPTY, rows, PRICE_VIEW + [("base_unit", "ĐVT")],
                     link=r.report_link(scope, "items", supplier_ids=",".join(map(str, args.supplier_ids)) or None), truncated=more)
    latest = name == "get_latest_purchase_prices"
    rows, cursor = r.records(connection, "items", scope, limit=args.limit, cursor=args.cursor, latest=latest)
    citations = [entry for row in rows[:12] for entry in r.evidence(connection, row["invoice_id"], row["id"])][:24]
    return table(("Các lần mua vào ngày mới nhất" if latest else "Lịch sử mua hàng") if rows else EMPTY,
                 rows, ITEM_VIEW, link=r.report_link(scope, "items", latest="true" if latest else None),
                 citations=citations, invoice_ids=list(dict.fromkeys(row["invoice_id"] for row in rows[:12])),
                 next_cursor=cursor, truncated=cursor is not None)


def execute(connection, name, arguments):
    if name not in TOOLS:
        raise b.invalid("Công cụ không được hỗ trợ.")
    try:
        args = TOOLS[name][0].model_validate(arguments)
    except ValidationError:
        raise b.invalid("Tham số truy vấn không hợp lệ.") from None
    if name in {"search_products", "search_suppliers"}:
        if not args.q.strip():
            raise b.invalid("Hãy nhập từ khóa tìm kiếm.")
        rows = catalog(connection, "products" if name == "search_products" else "suppliers", args.q, args.limit)
        columns = [("id", "Mã"), ("name", "Tên")]
        if name == "search_products":
            columns.extend([("variant", "Biến thể"), ("net_content", "Dung lượng"), ("content_unit", "ĐVT")])
        return table("Kết quả tìm kiếm" if rows else "Không tìm thấy trong danh mục.", rows, columns)
    if isinstance(args, Purchase):
        return purchase(connection, name, args)
    if isinstance(args, r.InvoiceKey):
        headers, _ = r.records(connection, "invoices", r.Scope(), limit=1, invoice_id=args.invoice_id)
        if not headers:
            return Result(title=EMPTY)
        citations = r.evidence(connection, args.invoice_id)
        if name == "get_invoice_evidence":
            return Result(title="Ảnh nguồn hóa đơn" if citations else "Hóa đơn không có ảnh nguồn.",
                          citations=citations, invoice_ids=[args.invoice_id])
        rows, cursor = r.records(connection, "items", r.Scope(), limit=20, invoice_id=args.invoice_id)
        for row in rows:
            row["invoice_number"] = headers[0]["invoice_number"]
        return table("Chi tiết hóa đơn đã ghi nhận", rows, ITEM_VIEW, citations=citations,
                     invoice_ids=[args.invoice_id], truncated=cursor is not None)
    if isinstance(args, r.Pending):
        rows = connection.execute(text("""
            SELECT t.question,i.invoice_number,i.id FROM review_tasks t JOIN invoices i ON t.invoice_id=i.id
            WHERE t.status='pending' AND i.status IN ('ready','needs_review') AND i.version=t.invoice_version
              AND (CAST(:id AS uuid) IS NULL OR i.id=:id) ORDER BY t.created_at,t.id LIMIT :limit
        """), {"id": args.invoice_id, "limit": args.limit}).mappings().all()
        return table("Mục cần đối chiếu" if rows else "Không có mục đối chiếu đang chờ.", rows,
                     [("invoice_number", "Hóa đơn"), ("question", "Mục đối chiếu")], link="/kiem-tra")
    from app.invoices import review
    from app.invoices.business_schemas import InvoiceInput

    invoice = b.row(connection, b.INVOICES, args.invoice_id)
    if invoice["version"] != args.invoice_version or invoice["status"] not in {"needs_review", "ready"}:
        raise b.conflict("Chỉ xem trước chỉnh sửa cho đúng phiên bản hóa đơn nháp.")
    if name == "resolve_review_task" or args.task_id:
        if not args.task_id:
            raise b.invalid("Thiếu mục đối chiếu.")
        task = b.row(connection, review.TASKS, args.task_id)
        if ((task["invoice_id"], task["invoice_version"], task["status"], task["field_path"])
                != (args.invoice_id, args.invoice_version, "pending", args.field)):
            raise b.invalid("Mục đối chiếu không khớp.")
    b.changes(InvoiceInput, invoice, {args.field: args.value})
    return Result(title="Đề xuất đã được kiểm tra kiểu dữ liệu. Hãy mở hóa đơn để xác nhận.",
                  invoice_ids=[args.invoice_id])
