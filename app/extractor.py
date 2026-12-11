import base64
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Protocol

from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExtractionError(Exception):
    """A provider or response error safe to show to the owner."""


class ExtractedLine(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    unit: str | None = None
    quantity: str | None = None
    unit_price: int | None = None
    amount: int | None = None

    @field_validator("name", "unit", mode="before")
    @classmethod
    def clean_text(cls, value):
        if not isinstance(value, str):
            return None
        value = " ".join(value.split()).strip()
        return value or None

    @field_validator("quantity", mode="before")
    @classmethod
    def clean_quantity(cls, value):
        if value is None or value == "":
            return None
        try:
            quantity = Decimal(str(value).replace(",", "."))
        except (InvalidOperation, ValueError):
            return None
        if not quantity.is_finite() or quantity < 0 or quantity > Decimal("1e9"):
            return None
        if quantity.as_tuple().exponent < -4:
            return None
        return format(quantity.normalize(), "f")

    @field_validator("unit_price", "amount", mode="before")
    @classmethod
    def clean_money(cls, value):
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, int):
            amount = value
        elif isinstance(value, str) and re.fullmatch(r"\d+", value.strip()):
            amount = int(value.strip())
        else:
            return None
        return amount if 0 <= amount <= 10_000_000_000_000 else None


class ExtractionResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    supplier_name: str | None = None
    invoice_number: str | None = None
    invoice_date: date | None = None
    total: int | None = None
    lines: list[ExtractedLine] = Field(default_factory=list, max_length=100)

    @field_validator("supplier_name", "invoice_number", mode="before")
    @classmethod
    def clean_header_text(cls, value):
        if not isinstance(value, str):
            return None
        value = " ".join(value.split()).strip()
        return value or None

    @field_validator("invoice_date", mode="before")
    @classmethod
    def clean_date(cls, value):
        if value is None or value == "":
            return None
        try:
            parsed = date.fromisoformat(value) if isinstance(value, str) else None
        except ValueError:
            return None
        return parsed

    @field_validator("total", mode="before")
    @classmethod
    def clean_total(cls, value):
        return ExtractedLine.clean_money(value)

    @field_validator("lines", mode="before")
    @classmethod
    def retain_useful_lines(cls, value):
        if not isinstance(value, list):
            return []
        return [line for line in value[:100] if isinstance(line, dict)]

    @field_validator("lines")
    @classmethod
    def drop_empty_lines(cls, value):
        return [line for line in value if line.name is not None or line.amount is not None]


class Extractor(Protocol):
    def extract(self, jpeg_bytes: bytes) -> tuple[ExtractionResult, str]: ...


SYSTEM_PROMPT = """Đọc ảnh hóa đơn mua hàng tiếng Việt và trả về duy nhất một đối tượng JSON.
Trường cần có: supplier_name, invoice_number, invoice_date (YYYY-MM-DD), total (số nguyên đồng),
lines gồm name, unit, quantity (chuỗi số thập phân), unit_price và amount (số nguyên đồng).
Tiền in theo nghìn đồng phải nhân 1000 để đổi sang đồng. Hàng tặng có giá và thành tiền bằng 0.
Trường không đọc được phải là null. Không đoán ngày và không tự tạo dòng hàng.
"""


class DeepSeekExtractor:
    def __init__(self, api_key: str, base_url: str, model: str, client=None):
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.client = client

    def extract(self, jpeg_bytes: bytes) -> tuple[ExtractionResult, str]:
        if not self.api_key:
            raise ExtractionError("Chưa cấu hình khóa API DeepSeek.")
        client = self.client or OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=120,
            max_retries=1,
        )
        encoded = base64.b64encode(jpeg_bytes).decode("ascii")
        try:
            response = client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "Hãy trích xuất thông tin trên hóa đơn này."},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                            },
                        ],
                    },
                ],
                response_format={"type": "json_object"},
                temperature=0,
            )
            raw_text = response.choices[0].message.content
            if not isinstance(raw_text, str):
                raise ValueError("empty provider content")
            payload = _strip_json_fence(raw_text)
            data = json.loads(payload)
            if not isinstance(data, dict):
                raise ValueError("provider response is not an object")
            return ExtractionResult.model_validate(data), raw_text
        except ExtractionError:
            raise
        except Exception as error:
            raise ExtractionError("Dịch vụ trích xuất không phản hồi hoặc trả dữ liệu không hợp lệ.") from error


def _strip_json_fence(value: str) -> str:
    trimmed = value.strip()
    if trimmed.startswith("```"):
        trimmed = re.sub(r"^```(?:json)?\s*|\s*```$", "", trimmed, flags=re.IGNORECASE)
    return trimmed
