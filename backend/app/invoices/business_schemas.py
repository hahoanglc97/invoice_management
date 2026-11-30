import re
from datetime import date
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator


def parse_decimal(value):
    if isinstance(value, Decimal):
        return value
    if not isinstance(value, str) or not re.fullmatch(r"-?[0-9]{1,18}(?:\.[0-9]{1,6})?", value):
        raise ValueError("decimal string required")
    return Decimal(value)


Number = Annotated[Decimal, BeforeValidator(parse_decimal), Field(max_digits=24, decimal_places=6)]
Amount = Annotated[Number, Field(ge=0)]
Positive = Annotated[Number, Field(gt=0)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=False)


class ProductInput(Input):
    canonical_name: Label
    brand: Label | None = None
    variant: Label | None = None
    category: Label | None = None
    barcode: Label | None = None
    net_content: Positive | None = None
    content_unit: Label | None = None
    base_unit: Label
    is_active: bool = True

    @model_validator(mode="after")
    def paired_content(self):
        if (self.net_content is None) != (self.content_unit is None):
            raise ValueError("net content and unit must be paired")
        return self


class SupplierInput(Input):
    name: Label
    tax_code: Label | None = None
    phone: Label | None = None
    address: Notes | None = None
    aliases: list[Label] = Field(default_factory=list, max_length=30)
    notes: Notes | None = None
    is_active: bool = True


class UnitInput(Input):
    unit_name: Label
    conversion_factor: Positive
    barcode: Label | None = None
    retire_unit_id: UUID | None = None


class MappingInput(Input):
    product_id: UUID
    product_unit_id: UUID | None = None
    supplier_product_name: Label
    supplier_product_code: Label | None = None
    retire_mapping_id: UUID | None = None


class InvoiceInput(Input):
    supplier_id: UUID | None = None
    invoice_number: Label | None = None
    invoice_date: date | None = None
    notes: Notes | None = None
    subtotal_amount: Amount | None = None
    adjustment_amount: Number | None = None
    total_amount: Amount | None = None
    monetary_scale: Positive | None = None
    printed_totals: dict[str, Label] = Field(default_factory=dict, max_length=20)
    adjustment_details: dict[str, Label] = Field(default_factory=dict, max_length=20)


class QuantityInput(Input):
    quantity: Positive
    raw_unit: Label | None = None
    product_unit_id: UUID | None = None


class ItemInput(Input):
    line_number: int = Field(ge=1, le=10_000, strict=True)
    product_id: UUID | None = None
    supplier_product_id: UUID | None = None
    raw_product_name: Label | None = None
    raw_product_code: Label | None = None
    raw_packaging: Label | None = None
    raw_quantities: list[QuantityInput] = Field(default_factory=list, max_length=30)
    printed_unit_price: Amount | None = None
    printed_line_amount: Amount | None = None
    gross_amount: Amount | None = None
    discount_amount: Amount | None = None
    is_free_item: bool = False
