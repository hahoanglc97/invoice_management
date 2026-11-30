"""Owner settings, monthly reservations and operational counters."""
import json
import os
import shutil
from dataclasses import replace
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import StringConstraints, ValidationError, model_validator
from sqlalchemy import text

from app.invoices import business as b
from app.invoices.business_schemas import Input
from app.ingestion.extraction import ExtractionSettings

MONTH = "date_trunc('month',now() AT TIME ZONE 'Asia/Ho_Chi_Minh') AT TIME ZONE 'Asia/Ho_Chi_Minh'"
SETTINGS = b.resource("app_settings", "configuration version updated_at", "configuration")
Model = Annotated[str, StringConstraints(max_length=120, pattern=r"^[a-zA-Z0-9._:-]*$")]
Money = Annotated[str, StringConstraints(max_length=24, pattern=r"^(0|[1-9][0-9]{0,8})([.][0-9]{1,9})?$")]


class Config(Input):
    mode: Literal["ocr_only", "ocr_first", "vision_only"]
    privacy: Literal["text_only", "allow_redacted_vision", "allow_full_vision"]
    text_model: Model
    vision_model: Model
    query_model: Model
    input_price: Money | None
    output_price: Money | None
    monthly_budget: Money

    @model_validator(mode="after")
    def check_privacy(self):
        if self.mode == "vision_only" and self.privacy != "allow_full_vision":
            raise ValueError("Chế độ chỉ dùng ảnh yêu cầu cho phép gửi ảnh.")
        return self


def defaults(environment):
    return {"mode": environment.mode, "privacy": environment.privacy,
            "text_model": environment.text_model, "vision_model": environment.vision_model,
            "query_model": os.getenv("OPENAI_QUERY_MODEL", ""),
            "input_price": format(environment.input_price, "f") if environment.input_price is not None else None,
            "output_price": format(environment.output_price, "f") if environment.output_price is not None else None,
            "monthly_budget": format(environment.monthly_budget, "f")}


def current(connection, *, locked=False):
    return connection.execute(text("SELECT configuration,version,updated_at FROM app_settings WHERE singleton"
                                   + (" FOR UPDATE" if locked else ""))).mappings().one()


def effective(environment, config, version):
    values = defaults(environment) | config
    return replace(environment, mode=values["mode"], privacy=values["privacy"],
                   text_model=values["text_model"], vision_model=values["vision_model"],
                   input_price=Decimal(values["input_price"]) if values["input_price"] is not None else None,
                   output_price=Decimal(values["output_price"]) if values["output_price"] is not None else None,
                   monthly_budget=Decimal(values["monthly_budget"]), configuration_version=version), values["query_model"]


def build_operations(database, storage, require_session, require_write):
    router = APIRouter(prefix="/api", dependencies=[Depends(require_session)])

    @router.get("/settings")
    def get_settings(response: Response):
        with database.connect() as connection:
            row = current(connection)
            budget = connection.execute(text(f"""
                SELECT coalesce(sum(estimated_cost) FILTER(WHERE status='succeeded'),0) AS settled_usd,
                       coalesce(sum(reserved_cost) FILTER(WHERE status<>'succeeded'),0) AS reserved_usd,
                       count(*) AS requests
                FROM ai_api_usage WHERE created_at >= ({MONTH})
            """)).mappings().one()
            processing = connection.execute(text("""
                SELECT status, count(*) AS count,
                    greatest(0, extract(epoch FROM now()-min(created_at)))::bigint AS oldest_seconds
                FROM processing_jobs WHERE status IN ('queued','running','failed') GROUP BY status
            """)).mappings().all()
            hosted = connection.scalar(text("SELECT count(*) FROM chat_query_jobs WHERE status<>'done'"))
        try:
            disk = shutil.disk_usage(storage.root)
            disk_stats = {"available_bytes": disk.free, "total_bytes": disk.total}
        except OSError:
            disk_stats = None
        try:
            backup = json.loads((storage.root / ".last-backup.json").read_text())
        except (OSError, ValueError):
            backup = None
        response.headers["ETag"] = f'"{row["version"]}"'

        return b.wire({"configuration": defaults(ExtractionSettings.from_env()) | row["configuration"],
                       "version": row["version"], "updated_at": row["updated_at"], "budget": dict(budget),
                       "processing": [dict(item) for item in processing], "hosted_active": hosted,
                       "storage": disk_stats, "last_backup": backup})

    @router.patch("/settings")
    def patch_settings(body: dict, request: Request, response: Response, actor: str = Depends(require_write)):
        expected = b.required_version(request.headers.get("if-match"))
        if not body or body.keys() - Config.model_fields.keys():
            raise b.invalid("Cài đặt chứa trường không được phép.")
        with database.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(32004)"))
            before = current(connection, locked=True)
            if before["version"] != expected:
                raise b.BusinessError(412, "stale_version", "Cài đặt đã thay đổi. Hãy tải lại.")
            try:
                config = Config.model_validate(defaults(ExtractionSettings.from_env()) | before["configuration"] | body)
            except ValidationError:
                raise b.invalid("Cài đặt không hợp lệ. Kiểm tra chế độ ảnh, quyền riêng tư và mức giá.") from None
            saved = {key: getattr(config, key) for key in (before["configuration"] | body)}
            after = connection.execute(text("""
                UPDATE app_settings SET configuration=CAST(:configuration AS jsonb),version=version+1,updated_at=now()
                WHERE singleton RETURNING configuration,version,updated_at
            """), {"configuration": json.dumps(saved)}).mappings().one()
            key = UUID(int=0)
            b.audit(connection, SETTINGS, "update", actor, UUID(request.state.request_id),
                    {"id": key, **before}, {"id": key, **after})
        response.headers["ETag"] = f'"{after["version"]}"'
        return b.wire({**after, "configuration": config.model_dump()})

    return router
