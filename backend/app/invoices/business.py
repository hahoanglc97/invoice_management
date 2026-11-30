import re
from decimal import Decimal, localcontext
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import column, func, insert, select, table, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError

from app.invoices.business_schemas import InvoiceInput, ItemInput, ProductInput, SupplierInput

LIMIT = Decimal("1e18")
PRECISION = Decimal("0.000001")


class BusinessError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message


def invalid(message):
    return BusinessError(422, "invalid_business_data", message)


def conflict(message):
    return BusinessError(409, "business_conflict", message)


def resource(name, fields, json_fields=""):
    json_names = set(json_fields.split())
    return table(name, *(column(field, JSONB if field in json_names else None)
                         for field in ("id " + fields).split()))


PRODUCTS = resource("products", "canonical_name normalized_name brand variant category barcode net_content content_unit "
                    "base_unit attributes is_active version created_at updated_at", "attributes")
SUPPLIERS = resource("suppliers", "name normalized_name tax_code phone address aliases notes is_active version created_at updated_at", "aliases")
UNITS = resource("product_units", "product_id unit_name normalized_name conversion_factor barcode is_base verification_status "
                 "verified_at is_active created_at")
MAPPINGS = resource("supplier_products", "supplier_id product_id product_unit_id supplier_product_code normalized_code "
                    "supplier_product_name normalized_name verification_status verified_at retired_at first_seen_at last_seen_at")
INVOICES = resource("invoices", "supplier_id invoice_number invoice_date notes subtotal_amount adjustment_amount total_amount "
                    "monetary_scale printed_totals adjustment_details currency status version committed_at voided_at void_reason identity_key fingerprint created_at updated_at",
                    "printed_totals adjustment_details")
ITEMS = resource("invoice_items", "invoice_id line_number product_id supplier_product_id raw_product_name raw_product_code "
                 "raw_packaging raw_quantities conversion_snapshot printed_unit_price printed_line_amount base_quantity "
                 "gross_amount discount_amount net_amount effective_unit_price is_free_item created_at updated_at",
                 "raw_quantities conversion_snapshot")
ASSETS = resource("file_assets", "storage_key sha256 original_filename mime_type size_bytes width height created_at")
PAGES = resource("invoice_pages", "invoice_id asset_id page_number rotation crop_bbox transform_metadata created_at", "crop_bbox transform_metadata")
AUDIT = resource("audit_events", "entity_type entity_id action actor before_data after_data correlation_id created_at", "before_data after_data")
CATALOG = {"products": (PRODUCTS, ProductInput), "suppliers": (SUPPLIERS, SupplierInput)}


def wire(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, UUID):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: wire(item) for key, item in value.items()}
    if isinstance(value, list):
        return [wire(item) for item in value]
    return value


def row(connection, relation, key, *, locked=False):
    statement = select(relation).where(relation.c.id == key)
    result = connection.execute(statement.with_for_update() if locked else statement).mappings().one_or_none()
    if result is None:
        raise BusinessError(404, "not_found", "Không tìm thấy dữ liệu.")
    return dict(result)


def result_row(connection, statement, relation):
    try:
        return dict(connection.execute(statement.returning(*relation.c)).mappings().one())
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) == "23505":
            raise conflict("Tên đơn vị, mã hoặc số dòng đang được sử dụng.") from None
        raise


def required_version(value):
    if value is None:
        raise BusinessError(428, "version_required", "Cần gửi phiên bản hiện tại.")
    if not re.fullmatch(r'"[1-9][0-9]{0,18}"', value):
        raise invalid("Phiên bản không hợp lệ.")
    return int(value[1:-1])


def checked_row(connection, relation, key, version):
    current = row(connection, relation, key, locked=True)
    if current["version"] != version:
        raise BusinessError(412, "stale_version", "Dữ liệu đã thay đổi. Hãy tải lại trước khi lưu.")
    if relation is INVOICES and current["status"] not in {"needs_review", "ready"}:
        raise conflict("Chỉ có thể sửa hóa đơn nháp.")
    return current


def audit(connection, relation, action, actor, correlation, before=None, after=None):
    target = after if after is not None else before
    connection.execute(insert(AUDIT).values(
        entity_type=relation.name, entity_id=target["id"], action=action, actor=actor,
        before_data=wire(before), after_data=wire(after), correlation_id=correlation,
    ))


def changes(schema, before, patch):
    unknown = patch.keys() - schema.model_fields.keys()
    if unknown:
        raise invalid("Yêu cầu chứa trường không được phép.")
    current = {name: before[name] for name in schema.model_fields if name in before}
    try:
        return schema.model_validate({**current, **patch})
    except ValidationError:
        raise invalid("Giá trị chỉnh sửa không hợp lệ.") from None


def normalize(value):
    return func.lower(func.unaccent(value.strip()))


def update_version(connection, relation, current, values):
    if relation is INVOICES and current["status"] == "ready":
        values = {**values, "status": "needs_review"}
    return result_row(connection, update(relation).where(relation.c.id == current["id"]).values(
        **values, version=current["version"] + 1, updated_at=func.now()), relation)


def save_catalog(connection, kind, values, actor, correlation, before=None):
    relation = CATALOG[kind][0]
    name = "canonical_name" if relation is PRODUCTS else "name"
    if before and relation is PRODUCTS and before["base_unit"] != values["base_unit"]:
        raise conflict("Đơn vị cơ sở không thể thay đổi. Hãy tạo sản phẩm riêng.")
    values["normalized_name"] = normalize(values[name])
    if before:
        after = update_version(connection, relation, before, values)
    else:
        after = result_row(connection, insert(relation).values(**values), relation)
        if relation is PRODUCTS:
            unit = result_row(connection, insert(UNITS).values(
                product_id=after["id"], unit_name=after["base_unit"], normalized_name=normalize(after["base_unit"]),
                conversion_factor=Decimal(1), is_base=True), UNITS)
            audit(connection, UNITS, "create", actor, correlation, after=unit)
    audit(connection, relation, "update" if before else "create", actor, correlation, before, after)
    return after


def active_reference(connection, relation, key, previous=None):
    if key is None:
        return
    entry = row(connection, relation, key, locked=True)
    if not entry["is_active"] and key != previous:
        raise invalid("Không thể chọn dữ liệu danh mục đã ngừng sử dụng.")


def save_invoice(connection, values, actor, correlation, before=None):
    active_reference(connection, SUPPLIERS, values["supplier_id"], before["supplier_id"] if before else None)
    if before and before["supplier_id"] != values["supplier_id"]:
        linked = connection.scalar(select(ITEMS.c.id).where(
            ITEMS.c.invoice_id == before["id"], ITEMS.c.supplier_product_id.is_not(None)).limit(1))
        if linked:
            raise conflict("Hãy bỏ liên kết mã nhà cung cấp trên các dòng hàng trước khi đổi nhà cung cấp.")
    after = (update_version(connection, INVOICES, before, values) if before else
             result_row(connection, insert(INVOICES).values(**values), INVOICES))
    audit(connection, INVOICES, "update" if before else "create", actor, correlation, before, after)
    return after


def add_unit(connection, product, values, actor, correlation):
    if not product["is_active"]:
        raise conflict("Sản phẩm đã ngừng sử dụng.")
    retire_id = values.pop("retire_unit_id")
    if retire_id:
        previous = row(connection, UNITS, retire_id)
        if previous["product_id"] != product["id"] or previous["is_base"] or not previous["is_active"]:
            raise conflict("Chỉ có thể thay thế quy cách đang dùng của sản phẩm này.")
        retired = result_row(connection, update(UNITS).where(UNITS.c.id == retire_id).values(is_active=False), UNITS)
        audit(connection, UNITS, "retire", actor, correlation, previous, retired)
    new = result_row(connection, insert(UNITS).values(
        **values, product_id=product["id"], normalized_name=normalize(values["unit_name"])), UNITS)
    audit(connection, UNITS, "create", actor, correlation, after=new)
    return new


def add_mapping(connection, supplier, values, actor, correlation):
    if not supplier["is_active"]:
        raise conflict("Nhà cung cấp đã ngừng sử dụng.")
    active_reference(connection, PRODUCTS, values["product_id"])
    if values["product_unit_id"]:
        unit = row(connection, UNITS, values["product_unit_id"])
        if unit["product_id"] != values["product_id"] or not unit["is_active"]:
            raise invalid("Quy cách không thuộc sản phẩm hoặc đã ngừng sử dụng.")
    retire_id = values.pop("retire_mapping_id")
    if retire_id:
        previous = row(connection, MAPPINGS, retire_id)
        if previous["supplier_id"] != supplier["id"] or previous["retired_at"] is not None:
            raise conflict("Liên kết cần thay thế không thuộc nhà cung cấp này hoặc đã ngừng sử dụng.")
        retired = result_row(connection, update(MAPPINGS).where(MAPPINGS.c.id == retire_id).values(retired_at=func.now()), MAPPINGS)
        audit(connection, MAPPINGS, "retire", actor, correlation, previous, retired)
    code = values["supplier_product_code"]
    new = result_row(connection, insert(MAPPINGS).values(
        **values, supplier_id=supplier["id"], normalized_code=normalize(code) if code else None,
        normalized_name=normalize(values["supplier_product_name"])), MAPPINGS)
    audit(connection, MAPPINGS, "create", actor, correlation, after=new)
    return new


def calculate_quantity(connection, product_id, quantities, previous):
    prior = {entry["product_unit_id"]: entry for entry in previous}
    snapshots = []
    base_unit = row(connection, PRODUCTS, product_id)["base_unit"] if product_id else None
    for quantity in quantities:
        unit_id = quantity.product_unit_id
        if unit_id is None:
            continue
        unit = row(connection, UNITS, unit_id)
        old = prior.get(str(unit_id))
        if unit["product_id"] != product_id or unit["verification_status"] != "verified" or (not unit["is_active"] and old is None):
            raise invalid("Quy cách không hợp lệ cho sản phẩm đã chọn.")
        factor = Decimal(old["conversion_factor"]) if old else unit["conversion_factor"]
        snapshots.append({
            "product_unit_id": str(unit_id), "unit_name": old["unit_name"] if old else unit["unit_name"],
            "conversion_factor": wire(factor), "quantity": wire(quantity.quantity),
            "base_unit": old["base_unit"] if old else base_unit,
        })
    if not snapshots or len(snapshots) != len(quantities):
        return snapshots, None
    with localcontext() as context:
        context.prec = 60
        total = sum((Decimal(entry["quantity"]) * Decimal(entry["conversion_factor"]) for entry in snapshots), Decimal(0))
        if total >= LIMIT or total != total.quantize(PRECISION):
            raise invalid("Số lượng quy đổi vượt phạm vi hoặc độ chính xác cho phép.")
    return snapshots, total


def save_item(connection, invoice, body: ItemInput, actor, correlation, before=None):
    product_id = body.product_id
    active_reference(connection, PRODUCTS, product_id, before["product_id"] if before else None)
    if body.supplier_product_id:
        mapping = row(connection, MAPPINGS, body.supplier_product_id)
        if (mapping["supplier_id"] != invoice["supplier_id"] or mapping["product_id"] != product_id
                or mapping["verification_status"] != "verified"
                or (mapping["retired_at"] is not None and (not before or before["supplier_product_id"] != mapping["id"]))):
            raise invalid("Mã nhà cung cấp không khớp với sản phẩm và hóa đơn.")
    previous = before["conversion_snapshot"] if before and before["product_id"] == product_id else []
    snapshot, normalized = calculate_quantity(connection, product_id, body.raw_quantities, previous)
    gross, discount = body.gross_amount, body.discount_amount
    if body.is_free_item:
        if gross not in (None, 0) or discount not in (None, 0):
            raise invalid("Hàng miễn phí phải có giá trị bằng 0.")
        if normalized is None:
            raise invalid("Hãy xác nhận số lượng và quy cách của hàng miễn phí.")
        gross = discount = Decimal(0)
    if gross is not None and discount is not None and discount > gross:
        raise invalid("Chiết khấu dòng không thể lớn hơn tiền hàng.")
    values = body.model_dump(exclude={"raw_quantities", "gross_amount", "discount_amount"})
    values.update(raw_quantities=[value.model_dump(mode="json") for value in body.raw_quantities],
                  conversion_snapshot=snapshot, base_quantity=normalized, gross_amount=gross, discount_amount=discount,
                  net_amount=gross - discount if gross is not None and discount is not None else None)
    statement = (update(ITEMS).where(ITEMS.c.id == before["id"]).values(**values, updated_at=func.now())
                 if before else insert(ITEMS).values(**values, invoice_id=invoice["id"]))
    after = result_row(connection, statement, ITEMS)
    audit(connection, ITEMS, "update" if before else "create", actor, correlation, before, after)
    return after


def invoice_issues(connection, invoice):
    counts, known, identified, quantified, line_total = connection.execute(select(
        func.count(), func.count(ITEMS.c.net_amount), func.count(ITEMS.c.product_id),
        func.count(ITEMS.c.base_quantity), func.sum(ITEMS.c.net_amount)
    ).where(ITEMS.c.invoice_id == invoice["id"])).one()
    issues = []
    if invoice["supplier_id"] is None or invoice["invoice_date"] is None:
        issues.append("Cần xác nhận nhà cung cấp và ngày hóa đơn.")
    if invoice["monetary_scale"] is None:
        issues.append("Chưa xác nhận hệ số tiền tệ.")
    if counts == 0 or known < counts:
        issues.append("Chưa đủ giá trị dòng hàng để đối chiếu.")
    if identified < counts or quantified < counts:
        issues.append("Có dòng hàng chưa xác nhận sản phẩm hoặc số lượng quy đổi.")
    if counts and known == counts and invoice["subtotal_amount"] is not None and line_total != invoice["subtotal_amount"]:
        issues.append("Cộng tiền hàng không khớp với tổng các dòng.")
    subtotal, adjustment, total = (invoice[key] for key in ("subtotal_amount", "adjustment_amount", "total_amount"))
    if None not in (subtotal, adjustment, total) and subtotal + adjustment != total:
        issues.append("Tổng hóa đơn không khớp với tiền hàng và điều chỉnh.")
    return {"item_count": counts, "issues": issues}
