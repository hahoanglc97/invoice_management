"""Committed-only purchase queries shared by HTTP reports and conversational tools."""

from datetime import date
from decimal import Decimal, localcontext
from typing import Annotated
from urllib.parse import urlencode
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import text

from app.invoices.business import wire
from app.invoices.business_schemas import Input

PageLimit = Annotated[int, Field(ge=1, le=100, strict=True)]
Named = Annotated[str, Field(min_length=1, max_length=200)]


class Scope(Input):
    date_from: date | None = None
    date_to: date | None = None
    supplier_id: UUID | None = None
    product_id: UUID | None = None

    @model_validator(mode="after")
    def check_dates(self):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("invalid date range")
        return self


class Lookup(Input):
    q: Named
    limit: Annotated[int, Field(ge=1, le=20, strict=True)] = 10


class InvoiceKey(Input):
    invoice_id: UUID


class Pending(Input):
    invoice_id: UUID | None = None
    limit: Annotated[int, Field(ge=1, le=25, strict=True)] = 10


class Proposal(Input):
    invoice_id: UUID
    invoice_version: Annotated[int, Field(ge=1, strict=True)]
    task_id: UUID | None = None
    field: Annotated[str, Field(pattern=r"^(invoice_date|monetary_scale|supplier_id|notes)$")]
    value: Annotated[str, Field(min_length=1, max_length=1000)]


def condition(scope, *, items=False):
    filters = ["i.status = 'committed'"]
    params = scope.model_dump(include=set(Scope.model_fields), exclude_none=True)
    for field, predicate in {
        "date_from": "i.invoice_date >= :date_from",
        "date_to": "i.invoice_date <= :date_to",
        "supplier_id": "i.supplier_id = :supplier_id",
        "product_id": "li.product_id = :product_id" if items else
            "EXISTS (SELECT 1 FROM invoice_items x WHERE x.invoice_id=i.id AND x.product_id=:product_id)",
    }.items():
        if field in params:
            filters.append(predicate)
    return " AND ".join(filters), params


def report_link(scope, view, **extra):
    query = {**scope.model_dump(mode="json", include=set(Scope.model_fields), exclude_none=True), "view": view}
    query.update({key: value for key, value in extra.items() if value is not None})
    return "/bao-cao?" + urlencode(query)


ITEM_FROM = """
FROM invoice_items li JOIN invoices i ON i.id=li.invoice_id
JOIN products p ON p.id=li.product_id JOIN suppliers s ON s.id=i.supplier_id
"""
ITEM_COLUMNS = """
li.id, i.id AS invoice_id, i.invoice_number, i.invoice_date, i.supplier_id, s.name AS supplier_name,
li.product_id, p.canonical_name AS product_name, p.variant, p.base_unit, li.line_number,
li.base_quantity, li.net_amount, li.effective_unit_price, li.is_free_item
"""
INVOICE_FROM = "FROM invoices i JOIN suppliers s ON s.id=i.supplier_id"
INVOICE_COLUMNS = "i.id,i.invoice_number,i.invoice_date,i.supplier_id,s.name AS supplier_name,i.total_amount"


def records(connection, view, scope, *, limit, cursor=None, latest=False, invoice_id=None, supplier_ids=()):
    items = view == "items"
    where, args = condition(scope, items=items)
    source, columns, key = (ITEM_FROM, ITEM_COLUMNS, "li.id") if items else (INVOICE_FROM, INVOICE_COLUMNS, "i.id")
    if invoice_id is not None:
        where += " AND i.id=:invoice_id"
        args["invoice_id"] = invoice_id
    if supplier_ids:
        where += " AND i.supplier_id=ANY(:supplier_ids)"
        args["supplier_ids"] = list(supplier_ids)
    if latest:
        where += f" AND i.invoice_date=(SELECT max(i.invoice_date) {source} WHERE {where})"
    if cursor:
        where += f" AND {key}>:cursor"
        args["cursor"] = cursor
    rows = [dict(row) for row in connection.execute(text(
        f"SELECT {columns} {source} WHERE {where} ORDER BY {key} LIMIT :limit"
    ), {**args, "limit": limit + 1}).mappings()]
    return rows[:limit], rows[limit - 1]["id"] if len(rows) > limit else None


def evidence(connection, invoice_id, item_id=None):
    rows = [dict(row) for row in connection.execute(text("""
        SELECT e.invoice_id,e.invoice_item_id,e.invoice_page_id,e.asset_id,p.page_number,e.bbox
        FROM item_evidence e JOIN invoice_pages p ON p.id=e.invoice_page_id
        JOIN invoices i ON i.id=e.invoice_id
        WHERE i.status='committed' AND e.invoice_id=:invoice_id
            AND (CAST(:item_id AS uuid) IS NULL OR e.invoice_item_id=:item_id)
        ORDER BY p.page_number,e.id LIMIT 4
    """), {"invoice_id": invoice_id, "item_id": item_id}).mappings()]
    if not rows:
        rows = [dict(row) for row in connection.execute(text("""
            SELECT p.invoice_id,CAST(:item_id AS uuid) AS invoice_item_id,p.id AS invoice_page_id,
                p.asset_id,p.page_number,p.crop_bbox AS bbox
            FROM invoice_pages p JOIN invoices i ON i.id=p.invoice_id
            WHERE i.status='committed' AND p.invoice_id=:invoice_id ORDER BY p.page_number LIMIT 4
        """), {"invoice_id": invoice_id, "item_id": item_id}).mappings()]
    for row in rows:
        row["content_url"] = f'/api/assets/{row["asset_id"]}/content'
    return rows


def weighted(connection, scope, *, by_supplier=False, supplier_ids=(), limit=30):
    where, args = condition(scope, items=True)
    if supplier_ids:
        where += " AND i.supplier_id=ANY(:supplier_ids)"
        args["supplier_ids"] = supplier_ids
    group = " GROUP BY i.supplier_id,s.name ORDER BY s.name,i.supplier_id" if by_supplier else ""
    select_group = "i.supplier_id,s.name AS supplier_name," if by_supplier else ""
    args["limit"] = limit + 1
    output = [dict(row) for row in connection.execute(text(f"""
        SELECT {select_group} count(*) AS observations, sum(li.net_amount) AS net_amount,
            sum(li.base_quantity) AS base_quantity,
            coalesce(sum(li.base_quantity) FILTER(WHERE li.is_free_item),0) AS free_quantity
        {ITEM_FROM} WHERE {where} AND li.base_quantity>0 AND li.net_amount IS NOT NULL {group} LIMIT :limit
    """), args).mappings()]
    for row in output:
        with localcontext() as ctx:
            ctx.prec = 50
            row["weighted_unit_price"] = ((row["net_amount"] / row["base_quantity"]).quantize(Decimal("0.000000000001"))
                                          if row["base_quantity"] else None)
    return output[:limit], len(output) > limit


def summary(connection, scope):
    where, args = condition(scope)
    item_where, item_args = condition(scope, items=True)
    amount = "l.item_total" if scope.product_id else "h.invoice_total"
    return dict(connection.execute(text(f"""
        SELECT h.invoice_count,h.supplier_count,l.product_count,{amount} AS total_amount
        FROM (SELECT count(*) AS invoice_count,count(DISTINCT i.supplier_id) AS supplier_count,
                     coalesce(sum(i.total_amount),0) AS invoice_total {INVOICE_FROM} WHERE {where}) h
        CROSS JOIN (SELECT count(DISTINCT li.product_id) AS product_count,
                           coalesce(sum(li.net_amount),0) AS item_total {ITEM_FROM} WHERE {item_where}) l
    """), args | item_args).mappings().one())
