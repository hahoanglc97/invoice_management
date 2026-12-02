import json
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
from openai import OpenAI
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import text

from app.ingestion import processing as queue
from app.ingestion.extraction import (
    Document, ExtractionSettings, OpenAIExtraction, conflict_findings, normalized_document,
    number, process_document, redacted_text,
)
from app.core.storage import OriginalStorage
from test_business import business  # shared authenticated PostgreSQL fixture


def field(value=None, ref="p1-r1"):
    return {"value": value, "source_ids": [ref] if value else [], "basis": "observed" if value else "missing"}


def document(quantity="120", ref="p1-r1"):
    return Document.model_validate(dict(
        invoice_number=field("INV-123", ref), invoice_date=field("22/09/2026", ref),
        supplier_name=field("Nhà cung cấp thử", ref), currency=field("VND", ref),
        monetary_scale=field(), subtotal=field("340000", ref), adjustment=field("0", ref),
        invoice_total=field("340000", ref),
        items=[dict(code=field(), name=field("Mì gói", ref), packaging=field(),
                    quantities=[dict(amount=field(quantity, ref), unit=field("gói", ref))],
                    unit_price=field("2833", ref), price_unit=field("gói", ref), line_amount=field("340000", ref))],
        missing_fields=[], ambiguous_fields=[], warnings=[],
    ))


def test_decimal_validation_and_disagreement():
    assert number("2,833") is None
    assert number("1.250.000") == Decimal(1250000)
    assert number("1.250,50") == Decimal("1250.50")
    a, findings = normalized_document(document(), {"p1-r1"})
    assert a["parsed_date"] == "2026-09-22"
    assert {entry["code"] for entry in findings} == {"unconfirmed_field"}
    b, findings = normalized_document(document("18", "p1"), {"p1"})
    assert any(entry["code"] == "line_mismatch" for entry in findings)
    assert conflict_findings(a, b)[0]["field"] == "items"
    refused, _ = normalized_document(document(), set())
    assert refused["invoice_total"]["basis"] == "inferred"
    assert "parsed_decimal" not in refused["invoice_total"]


def test_text_redaction_and_actual_sdk_serialization():
    rows = [{"id": "p1-r1", "cells": ["Mì gói", "120", "340000"]},
            {"id": "p1-r2", "cells": ["Số tài khoản", "123456789"]},
            {"id": "p1-r3", "cells": ["Điện thoại: 0901 234 567"]},
            {"id": "p1-r4", "cells": ["test@example.test"]}]
    cleaned, allowed = redacted_text([{"structured_output": {"rows": rows}}])
    assert allowed == {"p1-r1"}
    assert "123456789" not in cleaned and "340000" in cleaned

    def handler(request):
        body = json.loads(request.content)
        assert request.url.path == "/v1/responses"
        assert body["store"] is False
        assert body["text"]["format"]["strict"] is True
        assert body["input"][0]["content"] == [{"type": "input_text", "text": cleaned}]
        return httpx.Response(200, json={"id": "resp_test", "object": "response", "status": "completed",
            "output": [{"id": "msg_test", "type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": document().model_dump_json(), "annotations": []}]}],
            "usage": {"input_tokens": 100, "output_tokens": 60, "total_tokens": 160}})

    with OpenAI(api_key="fixture", http_client=httpx.Client(transport=httpx.MockTransport(handler))) as client:
        result = OpenAIExtraction("", client=client).extract("fixture-model", [{"type": "input_text", "text": cleaned}])
        assert result.output_parsed.invoice_number.value == "INV-123"


def png(second=False):
    file = BytesIO()
    image = Image.new("RGB", (1100, 500), "white")
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 40)
    draw = ImageDraw.Draw(image)
    draw.text((30, 30), "HÓA ĐƠN 123\nMì gói          4                  340000\nTổng tiền                             340000"
              + ("\nTrang hai" if second else ""), font=font, fill="black", spacing=24)
    image.save(file, format="PNG")
    return file.getvalue()


def upload(request, images, groups, key, *, status=202, consent=False):
    return request("POST", "/assets/upload", status=status, headers={"Idempotency-Key": key},
                   files=[("files", (f"page-{index}.png", content, "image/png")) for index, content in enumerate(images)],
                   form={} if groups is None else {"groups": json.dumps({"groups": groups, "vision_consent": consent})})


def test_heic_upload_preview_and_ocr(business):
    request, client, engine = business
    buffer = BytesIO()
    with Image.open(BytesIO(png())) as image:
        image.save(buffer, format="HEIF", quality=90)
    original = buffer.getvalue()
    loaded = request("POST", "/assets/upload", status=202, headers={"Idempotency-Key": str(uuid4())},
                     files={"files": ("IMG_1234.HEIC", original, "application/octet-stream")}).json()
    route = f"/assets/{loaded['asset_ids'][0]}/content"
    response = request("GET", route)
    assert response.headers["content-type"] == "image/heic"
    assert response.content == original
    preview = request("GET", route, params={"preview": "true"})
    assert preview.headers["content-type"] == "image/jpeg"
    with Image.open(BytesIO(preview.content)) as image:
        assert image.size == (1100, 500)
    request("POST", "/assets/upload", status=422, headers={"Idempotency-Key": str(uuid4())},
            files={"files": ("fake.HEIC", png(), "application/octet-stream")})
    draft = request("POST", "/invoices", {"invoice_number": "HEIC TEST"}, status=201).json()
    request("PUT", f"/invoices/{draft['id']}/pages/1/content", version=draft["version"], content=original,
            headers={"Content-Type": "image/heif"})
    attached = request("GET", f"/invoices/{draft['id']}").json()
    assert attached["pages"][0]["asset_id"] == loaded["asset_ids"][0]

    job = queue.claim(engine)
    assert str(job["id"]) == loaded["documents"][0]["job_id"]
    storage = OriginalStorage(client.app.state.storage_root)
    ocr, extracted = process_document(engine, storage, job, ExtractionSettings(mode="ocr_only"))
    assert queue.finish(engine, job, ocr, extracted)
    assert "340000" in ocr[0]["raw_text"]


def test_upload_order_dedup_recovery_and_local_ocr(business):
    request, client, engine = business
    storage = OriginalStorage(client.app.state.storage_root)
    p1, p2 = png(), png(True)
    upload(request, [b"invalid"], None, str(uuid4()), status=422)
    upload(request, [b"x" * (12 * 1024 * 1024 + 1)], None, str(uuid4()), status=413)
    upload(request, [p1, p2], None, str(uuid4()), status=409)
    upload(request, [p1], [[{"file_index": 0, "crop_bbox": [0, 0, 5000, 10]}]], str(uuid4()), status=422)
    key = str(uuid4())
    grouping = [[{"file_index": 1}, {"file_index": 0, "crop_bbox": [0, 0, 550, 500]}],
                [{"file_index": 0, "crop_bbox": [550, 0, 1100, 500], "rotation": 90}]]
    loaded = upload(request, [p1, p2], grouping, key).json()
    assert loaded == upload(request, [p1, p2], grouping, key).json()
    upload(request, [p2, p1], grouping, key, status=409)
    pending = {UUID(entry["job_id"]) for entry in loaded["documents"]}
    first = queue.claim(engine)
    assert first["id"] in pending
    with engine.begin() as connection:
        connection.execute(text("UPDATE processing_jobs SET lease_expires_at=now()-interval '1 second' WHERE id=:id"),
                           {"id": first["id"]})
    recovered = queue.claim(engine)
    assert recovered["id"] == first["id"] and recovered["attempts"] == 2
    assert not queue.finish(engine, first, [], [])
    for job in (recovered, queue.claim(engine)):
        ocr_rows, extracted = process_document(engine, storage, job, ExtractionSettings(mode="ocr_only"))
        assert queue.finish(engine, job, ocr_rows, extracted)
        assert len(ocr_rows) == len(job["payload"]["pages"])
    invoice = loaded["documents"][0]["invoice_id"]
    job_id = loaded["documents"][0]["job_id"]
    row = request("GET", f"/invoices/{invoice}").json()
    assert row["status"] == "needs_review" and row["invoice_date"] is None and row["total_amount"] is None
    assert row["pages"][0]["asset_id"] == loaded["asset_ids"][1]
    results = request("GET", f"/jobs/{job_id}/ocr").json()
    assert len(results) == 2 and "340000" in results[0]["raw_text"]
    assert all(word["bbox"][2] <= 550 for row in results[1]["structured_output"]["rows"] for word in row["words"])
    assert request("GET", f"/invoice-items?invoice_id={invoice}&status=needs_review").json()["items"] == []
    retry_key = str(uuid4())
    retry = request("POST", f"/invoices/{invoice}/retry", {}, version=row["version"],
                    headers={"Idempotency-Key": retry_key}, status=202).json()
    assert retry == request("POST", f"/invoices/{invoice}/retry", {}, version=row["version"],
                            headers={"Idempotency-Key": retry_key}, status=202).json()
    job = queue.claim(engine)
    assert str(job["id"]) == retry["job_id"]
    result, runs = process_document(engine, storage, job, ExtractionSettings(mode="ocr_only"))
    assert queue.finish(engine, job, result, runs)
    assert len(request("GET", f"/invoices/{invoice}/extraction").json()["items"]) == 2


def test_mocked_provider_privacy_budget_and_vision_conflict(business):
    request, client, engine = business
    storage = OriginalStorage(client.app.state.storage_root)
    image = png()
    calls = []

    class MockProvider:
        def extract(self, model, content):
            calls.append(content)
            vision = any(item["type"] == "input_image" for item in content)
            doc = document("18" if vision else "120", "p1" if vision else "p1-r1")
            return SimpleNamespace(id="fixture", output_text=doc.model_dump_json(), output_parsed=doc,
                                   usage=SimpleNamespace(input_tokens=100, output_tokens=60))

    for privacy in ("text_only", "allow_redacted_vision", "allow_full_vision"):
        loaded = upload(request, [image], [[{"file_index": 0, "crop_bbox": [0, 0, 550, 500]}]],
                        str(uuid4()), consent=True).json()
        job = queue.claim(engine)
        settings = ExtractionSettings(privacy=privacy, text_model="mock", vision_model="mock",
                                      input_price=Decimal("0.1"), output_price=Decimal("0.2"))
        ocr_rows, runs = process_document(engine, storage, job, settings, provider=MockProvider())
        assert queue.finish(engine, job, ocr_rows, runs)
        vision = next(run for run in runs if run["extraction_method"] == "vision_llm")
        if privacy == "allow_full_vision":
            assert vision["status"] == "completed"
            assert any(entry["code"] == "source_disagreement" for entry in vision["findings"])
        else:
            assert vision["status"] == "skipped"
    assert sum(any(item["type"] == "input_image" for item in content) for content in calls) == 1
