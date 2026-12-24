import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MAX_MONEY = 10_000_000_000_000
MAX_QUANTITY = Decimal("1e9")


def parse_money(value: str) -> int | None:
    """Parse whole-đồng input with optional grouping and currency suffix."""
    text = value.strip()
    if not text:
        return None
    text = re.sub(r"\s*(?:đ|vnd)$", "", text, flags=re.IGNORECASE).strip()
    separators = set(re.findall(r"[., ]", text))
    if len(separators) > 1:
        raise ValueError("Dùng một loại dấu phân cách cho số tiền.")
    if not re.fullmatch(r"\d+(?:[., ]\d+)*", text):
        raise ValueError("Nhập số tiền bằng các chữ số và dấu phân cách hàng nghìn.")
    amount = int(re.sub(r"[., ]", "", text))
    if amount > MAX_MONEY:
        raise ValueError("Số tiền không được vượt quá 10¹³ đồng.")
    return amount


def parse_quantity(value: str) -> str | None:
    """Parse non-negative decimal quantity to canonical text."""
    text = value.strip()
    if not text:
        return None
    if not re.fullmatch(r"\d+(?:[.,]\d{1,4})?", text):
        raise ValueError("Nhập số lượng với tối đa 4 chữ số thập phân.")
    try:
        quantity = Decimal(text.replace(",", "."))
    except InvalidOperation as error:
        raise ValueError("Số lượng không hợp lệ.") from error
    if quantity > MAX_QUANTITY:
        raise ValueError("Số lượng không được vượt quá 1 tỷ.")
    return format(quantity.normalize(), "f")


def calculate_amount(quantity: str, unit_price: int) -> int:
    amount = int((Decimal(quantity) * unit_price).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if amount > MAX_MONEY:
        raise ValueError("Thành tiền không được vượt quá 10¹³ đồng.")
    return amount


def name_key(value: str) -> str:
    return " ".join(value.split()).casefold()


def product_key(name: str, unit: str) -> str:
    return f"{name_key(name)}\x1f{name_key(unit)}"
