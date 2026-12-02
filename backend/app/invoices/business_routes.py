from datetime import date
from io import BytesIO
from tempfile import TemporaryFile
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Path, Query, Request, Response
from PIL import Image, UnidentifiedImageError
from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from starlette.concurrency import run_in_threadpool
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse

from app.invoices import business as b
from app.invoices import review
from app.ingestion.processing import JOBS
from app.invoices.business_schemas import InvoiceInput, ItemInput, MappingInput, ProductInput, SupplierInput, UnitInput
from app.core.storage import MAX_ORIGINAL_BYTES
from app.core.images import HEIC_MIME, IMAGE_TYPES

CatalogKind = Literal["products", "suppliers"]
DraftStatus = Literal["uploaded", "processing", "needs_review", "ready", "committed", "failed", "voided"]
Limit = Annotated[int, Query(ge=1, le=100)]
PageNumber = Annotated[int, Path(ge=1, le=100)]
SUPPORTED_IMAGES = "Chỉ hỗ trợ JPEG, PNG, WebP và HEIC/HEIF."


def upload_mime(mime, filename=""):
    if mime in (HEIC_MIME, "image/heif") or (
        mime in (None, "", "application/octet-stream") and (filename or "").lower().endswith((".heic", ".heif"))
    ):
        return HEIC_MIME
    if mime not in IMAGE_TYPES.values():
        raise b.BusinessError(415, "unsupported_image", SUPPORTED_IMAGES)
    return mime


def pagination(connection, statement, key, cursor, limit):
    if cursor:
        statement = statement.where(key > cursor)
    rows = [dict(row) for row in connection.execute(statement.order_by(key).limit(limit + 1)).mappings()]
    return b.wire({"items": rows[:limit], "next_cursor": rows[limit - 1]["id"] if len(rows) > limit else None})


def invoice_filters(statement, status, supplier_id, date_from, date_to):
    if date_from and date_to and date_from > date_to:
        raise b.invalid("Khoảng ngày không hợp lệ.")
    if status:
        statement = statement.where(b.INVOICES.c.status == status)
    if supplier_id:
        statement = statement.where(b.INVOICES.c.supplier_id == supplier_id)
    if date_from:
        statement = statement.where(b.INVOICES.c.invoice_date >= date_from)
    if date_to:
        statement = statement.where(b.INVOICES.c.invoice_date <= date_to)
    return statement


def stamp(response, record):
    response.headers["ETag"] = f'"{record["version"]}"'
    return b.wire(record)


def image_details(file, mime):
    try:
        with Image.open(file, formats=tuple(IMAGE_TYPES)) as image:
            width, height = image.size
            if IMAGE_TYPES[image.format] != mime or width * height > 20_000_000 or getattr(image, "is_animated", False):
                raise b.invalid("Ảnh phải đúng định dạng, có một khung và tối đa 20 triệu điểm ảnh.")
            image.verify()
        file.seek(0)
        # Decode one validated image at a time to reject truncated JPEG and WebP data.
        with Image.open(file, formats=tuple(IMAGE_TYPES)) as image:
            image.load()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, ValueError) as error:
        raise b.invalid("Không thể đọc ảnh hóa đơn.") from error
    file.seek(0)
    return width, height


def build_router(database, storage, require_session, require_write, image_slot):
    router = APIRouter(prefix="/api", dependencies=[Depends(require_session)])
    Write = Annotated[str, Depends(require_write)]

    def actor_context(request, actor):
        return actor, UUID(request.state.request_id)

    def version(request):
        return b.required_version(request.headers.get("if-match"))

    def catalog_list(kind: CatalogKind, q: str = Query("", max_length=200), active: bool | None = None,
                     cursor: UUID | None = None, limit: Limit = 50):
        relation = b.CATALOG[kind][0]
        statement = select(relation)
        if q.strip():
            statement = statement.where(func.strpos(relation.c.normalized_name, b.normalize(q)) > 0)
        if active is not None:
            statement = statement.where(relation.c.is_active == active)
        with database.connect() as connection:
            return pagination(connection, statement, relation.c.id, cursor, limit)

    def catalog_detail(kind: CatalogKind, key: UUID, response: Response):
        relation = b.CATALOG[kind][0]
        with database.connect() as connection:
            record = b.row(connection, relation, key)
            child, parent, field = ((b.UNITS, b.UNITS.c.product_id, "units") if kind == "products"
                                    else (b.MAPPINGS, b.MAPPINGS.c.supplier_id, "mappings"))
            record[field] = [dict(item) for item in connection.execute(
                select(child).where(parent == key).order_by(child.c.id)).mappings()]
            if kind == "products":
                record["mappings"] = [dict(item) for item in connection.execute(select(
                    b.MAPPINGS, b.SUPPLIERS.c.name.label("supplier_name")
                ).join(b.SUPPLIERS, b.MAPPINGS.c.supplier_id == b.SUPPLIERS.c.id).where(
                    b.MAPPINGS.c.product_id == key).order_by(b.MAPPINGS.c.id)).mappings()]
        return stamp(response, record)

    @router.post("/products", status_code=201)
    def create_product(body: ProductInput, request: Request, response: Response, actor: Write):
        with database.begin() as connection:
            result = b.save_catalog(connection, "products", body.model_dump(), *actor_context(request, actor))
        return stamp(response, result)

    @router.post("/suppliers", status_code=201)
    def create_supplier(body: SupplierInput, request: Request, response: Response, actor: Write):
        with database.begin() as connection:
            result = b.save_catalog(connection, "suppliers", body.model_dump(), *actor_context(request, actor))
        return stamp(response, result)

    def patch_catalog(kind: CatalogKind, key: UUID, request: Request, response: Response, actor: Write,
                      patch: dict = Body()):
        relation, schema = b.CATALOG[kind]
        with database.begin() as connection:
            current = b.checked_row(connection, relation, key, version(request))
            result = b.save_catalog(connection, kind, b.changes(schema, current, patch).model_dump(),
                                    *actor_context(request, actor), before=current)
        return stamp(response, result)

    # Both catalogs share filtering and optimistic update behavior.
    for kind in b.CATALOG:
        def register_catalog_aliases(kind):
            def listing(q: str = Query("", max_length=200), active: bool | None = None,
                        cursor: UUID | None = None, limit: Limit = 50):
                return catalog_list(kind, q, active, cursor, limit)

            def detail(key: UUID, response: Response):
                return catalog_detail(kind, key, response)

            def patch(key: UUID, request: Request, response: Response, actor: Write, body: dict = Body()):
                return patch_catalog(kind, key, request, response, actor, body)

            router.add_api_route(f"/{kind}", listing, methods=["GET"], name=f"list_{kind}")
            router.add_api_route(f"/{kind}/{{key}}", detail, methods=["GET"], name=f"get_{kind}")
            router.add_api_route(f"/{kind}/{{key}}", patch, methods=["PATCH"], name=f"patch_{kind}")

        register_catalog_aliases(kind)

    @router.post("/products/{key}/units", status_code=201)
    def create_unit(key: UUID, body: UnitInput, request: Request, response: Response, actor: Write):
        with database.begin() as connection:
            current = b.checked_row(connection, b.PRODUCTS, key, version(request))
            unit = b.add_unit(connection, current, body.model_dump(), *actor_context(request, actor))
            parent = b.update_version(connection, b.PRODUCTS, current, {})
        response.headers["ETag"] = f'"{parent["version"]}"'
        return b.wire(unit)

    @router.post("/suppliers/{key}/mappings", status_code=201)
    def create_mapping(key: UUID, body: MappingInput, request: Request, response: Response, actor: Write):
        with database.begin() as connection:
            current = b.checked_row(connection, b.SUPPLIERS, key, version(request))
            mapping = b.add_mapping(connection, current, body.model_dump(), *actor_context(request, actor))
            parent = b.update_version(connection, b.SUPPLIERS, current, {})
        response.headers["ETag"] = f'"{parent["version"]}"'
        return b.wire(mapping)

    @router.get("/invoices")
    def list_invoices(q: str = Query("", max_length=200), status: DraftStatus | None = None,
                      supplier_id: UUID | None = None, date_from: date | None = None, date_to: date | None = None,
                      cursor: UUID | None = None, limit: Limit = 50):
        item_count = select(func.count()).where(b.ITEMS.c.invoice_id == b.INVOICES.c.id).scalar_subquery()
        pending = select(func.count()).where(review.TASKS.c.invoice_id == b.INVOICES.c.id,
            review.TASKS.c.invoice_version == b.INVOICES.c.version, review.TASKS.c.status == "pending").scalar_subquery()
        statement = select(b.INVOICES, b.SUPPLIERS.c.name.label("supplier_name"), item_count.label("item_count"),
                           pending.label("pending_review_count")).outerjoin(
            b.SUPPLIERS, b.SUPPLIERS.c.id == b.INVOICES.c.supplier_id)
        statement = invoice_filters(statement, status, supplier_id, date_from, date_to)
        if q.strip():
            statement = statement.where(func.strpos(func.lower(b.INVOICES.c.invoice_number), q.strip().lower()) > 0)
        with database.connect() as connection:
            return pagination(connection, statement, b.INVOICES.c.id, cursor, limit)

    @router.post("/invoices", status_code=201)
    def create_invoice(body: InvoiceInput, request: Request, response: Response, actor: Write):
        with database.begin() as connection:
            invoice = b.save_invoice(connection, body.model_dump(), *actor_context(request, actor))
            review.synchronize(connection, invoice)
        return stamp(response, invoice)

    @router.get("/invoices/{key}")
    def invoice_detail(key: UUID, response: Response):
        with database.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            invoice = b.row(connection, b.INVOICES, key)
            invoice.update(b.invoice_issues(connection, invoice))
            invoice["pages"] = [dict(page) for page in connection.execute(select(
                b.PAGES, b.ASSETS.c.width, b.ASSETS.c.height
            ).join(b.ASSETS, b.PAGES.c.asset_id == b.ASSETS.c.id).where(
                b.PAGES.c.invoice_id == key).order_by(b.PAGES.c.page_number)).mappings()]
        return stamp(response, invoice)

    @router.patch("/invoices/{key}")
    def patch_invoice(key: UUID, request: Request, response: Response, actor: Write, patch: dict = Body()):
        with database.begin() as connection:
            before = b.checked_row(connection, b.INVOICES, key, version(request))
            invoice = b.save_invoice(connection, b.changes(InvoiceInput, before, patch).model_dump(),
                                     *actor_context(request, actor), before=before)
            review.synchronize(connection, invoice)
        return stamp(response, invoice)

    @router.delete("/invoices/{key}", status_code=204)
    def delete_invoice(key: UUID, request: Request, actor: Write):
        with database.begin() as connection:
            before = b.checked_row(connection, b.INVOICES, key, version(request))
            if connection.scalar(select(JOBS.c.id).where(JOBS.c.invoice_id == key).limit(1)):
                raise b.conflict("Hóa đơn có lịch sử xử lý cần được giữ lại.")
            if connection.scalar(select(review.TASKS.c.id).where(
                review.TASKS.c.invoice_id == key, review.TASKS.c.resolution.is_not(None)
            ).limit(1)):
                raise b.conflict("Hóa đơn có lịch sử đối chiếu cần được giữ lại.")
            for relation in (b.PAGES, b.ITEMS):
                removed = connection.execute(delete(relation).where(relation.c.invoice_id == key).returning(*relation.c))
                for child in removed.mappings():
                    b.audit(connection, relation, "delete", *actor_context(request, actor), before=dict(child))
            connection.execute(delete(b.INVOICES).where(b.INVOICES.c.id == key))
            b.audit(connection, b.INVOICES, "delete", *actor_context(request, actor), before=before)
        return Response(status_code=204)

    @router.get("/invoice-items")
    def list_items(invoice_id: UUID | None = None, product_id: UUID | None = None, status: DraftStatus = "committed",
                   supplier_id: UUID | None = None, date_from: date | None = None, date_to: date | None = None,
                   cursor: UUID | None = None, limit: Limit = 50):
        statement = select(b.ITEMS, b.PRODUCTS.c.canonical_name, b.PRODUCTS.c.base_unit, b.INVOICES.c.invoice_date,
                           b.SUPPLIERS.c.name.label("supplier_name"), b.INVOICES.c.version.label("invoice_version")).join(
            b.INVOICES, b.INVOICES.c.id == b.ITEMS.c.invoice_id).outerjoin(
            b.PRODUCTS, b.PRODUCTS.c.id == b.ITEMS.c.product_id).outerjoin(
            b.SUPPLIERS, b.SUPPLIERS.c.id == b.INVOICES.c.supplier_id)
        statement = invoice_filters(statement, status, supplier_id, date_from, date_to)
        if invoice_id:
            statement = statement.where(b.ITEMS.c.invoice_id == invoice_id)
        if product_id:
            statement = statement.where(b.ITEMS.c.product_id == product_id)
        with database.connect() as connection:
            return pagination(connection, statement, b.ITEMS.c.id, cursor, limit)

    @router.post("/invoices/{key}/items", status_code=201)
    def create_item(key: UUID, body: ItemInput, request: Request, response: Response, actor: Write):
        with database.begin() as connection:
            invoice = b.checked_row(connection, b.INVOICES, key, version(request))
            item = b.save_item(connection, invoice, body, *actor_context(request, actor))
            parent = b.update_version(connection, b.INVOICES, invoice, {})
            review.synchronize(connection, parent)
        response.headers["ETag"] = f'"{parent["version"]}"'
        return b.wire({**item, "invoice_version": parent["version"]})

    def item_parent(connection, key, request):
        original = b.row(connection, b.ITEMS, key)
        parent = b.checked_row(connection, b.INVOICES, original["invoice_id"], version(request))
        return b.row(connection, b.ITEMS, key), parent

    @router.patch("/invoice-items/{key}")
    def patch_item(key: UUID, request: Request, response: Response, actor: Write, patch: dict = Body()):
        with database.begin() as connection:
            before, invoice = item_parent(connection, key, request)
            item = b.save_item(connection, invoice, b.changes(ItemInput, before, patch),
                               *actor_context(request, actor), before=before)
            parent = b.update_version(connection, b.INVOICES, invoice, {})
            review.synchronize(connection, parent)
        response.headers["ETag"] = f'"{parent["version"]}"'
        return b.wire({**item, "invoice_version": parent["version"]})

    @router.delete("/invoice-items/{key}")
    def delete_item(key: UUID, request: Request, response: Response, actor: Write):
        with database.begin() as connection:
            before, invoice = item_parent(connection, key, request)
            connection.execute(delete(b.ITEMS).where(b.ITEMS.c.id == key))
            b.audit(connection, b.ITEMS, "delete", *actor_context(request, actor), before=before)
            parent = b.update_version(connection, b.INVOICES, invoice, {})
            review.synchronize(connection, parent)
        return stamp(response, parent)

    def store_page(file, mime, size, name, key, page_number, expected, audit_context):
        width, height = image_details(file, mime)
        digest = storage.store_original(file)
        with database.begin() as connection:
            invoice = b.checked_row(connection, b.INVOICES, key, expected)
            statement = pg_insert(b.ASSETS).values(
                storage_key=digest, sha256=digest, mime_type=mime, size_bytes=size, width=width,
                height=height, original_filename=name).on_conflict_do_nothing(index_elements=[b.ASSETS.c.sha256])
            connection.execute(statement)
            asset_id = connection.scalar(select(b.ASSETS.c.id).where(b.ASSETS.c.sha256 == digest))
            page_filter = (b.PAGES.c.invoice_id == key, b.PAGES.c.page_number == page_number)
            old = connection.execute(select(b.PAGES).where(*page_filter)).mappings().one_or_none()
            if old and old["asset_id"] == asset_id:
                return invoice
            if old:
                connection.execute(delete(b.PAGES).where(*page_filter))
            new = b.result_row(connection, insert(b.PAGES).values(
                invoice_id=key, page_number=page_number, asset_id=asset_id), b.PAGES)
            b.audit(connection, b.PAGES, "replace" if old else "attach", *audit_context,
                    before=dict(old) if old else None, after=new)
            parent = b.update_version(connection, b.INVOICES, invoice, {})
            review.synchronize(connection, parent)
            return parent

    @router.put("/invoices/{key}/pages/{page_number}/content")
    async def attach_page(key: UUID, page_number: PageNumber, request: Request, response: Response, actor: Write):
        expected = version(request)
        mime = upload_mime(request.headers.get("content-type"))
        if image_slot.locked():
            raise b.BusinessError(429, "image_slot_busy", "Đang lưu một ảnh khác. Vui lòng thử lại.")
        async with image_slot:
            size = 0
            with TemporaryFile(dir=storage.root / "temporary") as file:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_ORIGINAL_BYTES:
                        raise b.BusinessError(413, "image_too_large", "Ảnh vượt quá 12 MiB.")
                    file.write(chunk)
                file.seek(0)
                extension = mime.removeprefix("image/")
                parent = await run_in_threadpool(store_page, file, mime, size, f"page-{page_number}.{extension}", key,
                                                 page_number, expected, actor_context(request, actor))
        return stamp(response, parent)

    @router.delete("/invoices/{key}/pages/{page_number}")
    def remove_page(key: UUID, page_number: PageNumber, request: Request, response: Response, actor: Write):
        with database.begin() as connection:
            invoice = b.checked_row(connection, b.INVOICES, key, version(request))
            old = connection.execute(delete(b.PAGES).where(
                b.PAGES.c.invoice_id == key, b.PAGES.c.page_number == page_number).returning(*b.PAGES.c)).mappings().one_or_none()
            if old is None:
                raise b.BusinessError(404, "not_found", "Không tìm thấy trang hóa đơn.")
            b.audit(connection, b.PAGES, "detach", *actor_context(request, actor), before=dict(old))
            parent = b.update_version(connection, b.INVOICES, invoice, {})
            review.synchronize(connection, parent)
        return stamp(response, parent)

    @router.get("/assets/{key}/content")
    async def asset_content(key: UUID, preview: bool = False):
        asset = await run_in_threadpool(linked_asset, key)
        if preview and asset["mime_type"] == HEIC_MIME:
            async with image_slot:
                return await run_in_threadpool(read_asset, asset, True)
        return await run_in_threadpool(read_asset, asset, False)

    def linked_asset(key):
        with database.connect() as connection:
            asset = b.row(connection, b.ASSETS, key)
            linked = connection.scalar(select(b.PAGES.c.id).where(b.PAGES.c.asset_id == key).limit(1))
            if not linked:
                linked = connection.scalar(text("""
                    SELECT 1 FROM message_attachments WHERE asset_id=:asset
                    UNION ALL SELECT 1 FROM message_evidence WHERE asset_id=:asset LIMIT 1
                """), {"asset": key})
        if not linked:
            raise b.BusinessError(404, "not_found", "Không tìm thấy ảnh hóa đơn.")
        return asset

    def read_asset(asset, preview):
        try:
            file = storage.open_original(asset["storage_key"])
            if preview:
                with file, Image.open(file, formats=("HEIF",)) as image, BytesIO() as output:
                    # Preserve the decoded source coordinates used by evidence boxes.
                    image.convert("RGB").save(output, "JPEG", quality=90)
                    return Response(output.getvalue(), media_type="image/jpeg")
        except OSError:
            raise b.BusinessError(503, "image_unavailable", "Ảnh hóa đơn hiện không khả dụng.") from None

        def chunks():
            with file:
                while chunk := file.read(64 * 1024):
                    yield chunk

        return StreamingResponse(chunks(), media_type=asset["mime_type"], background=BackgroundTask(file.close), headers={
            "Content-Length": str(asset["size_bytes"]), "Content-Disposition": "inline",
        })

    return router
