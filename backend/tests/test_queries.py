import csv
import json
from decimal import Decimal
from io import BytesIO, StringIO
from uuid import uuid4

import httpx
from openai import OpenAI
from openpyxl import load_workbook
from sqlalchemy import text

from app.conversation import query_worker
from app.ingestion.extraction import ExtractionSettings
from test_business import business
from test_review import line, supplier, token, unique_image


def test_committed_totals_weighted_latest_and_exports(business):
    request, _, _ = business
    name = "Gạo " + str(uuid4())
    first = supplier(request, "=SUM(1+1) " + str(uuid4()))
    second = supplier(request, "Đại lý " + str(uuid4()))
    product = request("POST", "/products", {"canonical_name": name, "base_unit": "gói"}, status=201).json()
    unit = request("GET", "/products/" + product["id"]).json()["units"][0]

    def purchase(vendor, date, qty, amount, *, free=False, state="committed"):
        invoice = request("POST", "/invoices", {
            "supplier_id": vendor["id"], "invoice_number": str(uuid4()), "invoice_date": date,
            "monetary_scale": "1", "subtotal_amount": amount, "adjustment_amount": "0", "total_amount": amount,
        }, status=201).json()
        route = f"/invoices/{invoice['id']}"
        line(request, invoice, product, unit, quantity=qty, price=amount, unit_price=str(int(amount) // int(qty)), free=free)
        version = 2
        if amount == "700":
            request("PUT", route + "/pages/1/content", version=version, content=unique_image(),
                    headers={"Content-Type": "image/png"})
            version += 1
        if state != "draft":
            request("POST", route + "/commit", {}, version=version, headers=token())
        if state == "voided":
            request("POST", route + "/void", {"confirm": True, "reason": "Bản thử"}, version=3, headers=token())
        return invoice["id"]

    ids = [
        purchase(first, "2026-11-24", "2", "100"),
        purchase(first, "2026-11-25", "8", "700"),
        purchase(first, "2026-11-25", "10", "0", free=True),
        purchase(second, "2026-11-24", "2", "40"),
    ]
    purchase(first, "2026-11-26", "1", "2000", state="voided")
    draft_id = purchase(first, "2026-11-26", "1", "3000", state="draft")
    scope = {"product_id": product["id"], "supplier_id": first["id"]}
    assert request("GET", "/dashboard", params=scope).json()["invoice_count"] == 3
    assert Decimal(request("GET", "/dashboard", params=scope).json()["total_amount"]) == 800
    assert Decimal(request("GET", "/dashboard", params=scope | {"date_from": "2026-11-25"}).json()["total_amount"]) == 700
    request("GET", "/dashboard", params={"date_from": "2026-11-25", "date_to": "2026-11-24"}, status=422)
    path = "/reports/purchases"
    latest = scope | {"view": "items", "latest": True, "limit": 1}
    one = request("GET", path, params=latest).json()
    two = request("GET", path, params=latest | {"cursor": one["next_cursor"]}).json()
    assert {row["invoice_id"] for row in one["items"] + two["items"]} == set(ids[1:3])
    assert two["next_cursor"] is None
    history = request("GET", f"/products/{product['id']}/history", params={"limit": 1, "latest": True}).json()
    assert len(history["rows"]) == 1 and history["next_cursor"]
    csv_data = request("GET", "/exports/purchases", params=scope).content.decode("utf-8-sig")
    csv_rows = list(csv.reader(StringIO(csv_data)))
    assert len(csv_rows) == 4 and all(row[2].startswith("'=") for row in csv_rows[1:])
    file = request("GET", "/exports/purchases", params=scope | {"format": "xlsx"}).content
    workbook = load_workbook(BytesIO(file), read_only=True)
    assert len(list(workbook.active.values)) == 4
    assert list(workbook.active.values)[1][2].startswith("'=")
    workbook.close()

    session = request("POST", "/chat/sessions", {}, status=201).json()
    path = f"/chat/sessions/{session['id']}/messages"

    def query(name, args, status=202):
        return request("POST", path, {"text": name, "query": {"name": name, "arguments": args}},
                       status=status, headers=token()).json()

    result = query("compare_supplier_prices", scope)
    messages = request("GET", path).json()["items"]
    reply = next(row for row in messages if row["id"] == result["assistant_message_id"])
    assert reply["metadata"]["query_result"]["rows"][0][1:6] == ["3", "20", "10", "800", "40"]
    query("compare_supplier_prices", {"product_id": product["id"], "supplier_ids": [second["id"]]})
    cited = query("get_latest_purchase_prices", scope)
    reply = next(row for row in request("GET", path).json()["items"] if row["id"] == cited["assistant_message_id"])
    citation, = reply["evidence"]
    assert citation["invoice_id"] == ids[1] and citation["invoice_item_id"] and citation["invoice_page_id"]
    assert request("GET", citation["content_url"].removeprefix("/api")).headers["content-type"].startswith("image/png")
    query("get_purchase_history", scope | {"limit": 101}, 422)
    query("raw_sql", {"sql": "SELECT 1"}, 422)
    query("propose_invoice_update", {"invoice_id": draft_id, "invoice_version": 2, "field": "notes", "value": "Thử"})
    assert not request("GET", f"/invoices/{draft_id}").json()["notes"]


def test_mocked_openai_plan_executes_locally(business):
    request, _, engine = business
    session = request("POST", "/chat/sessions", {}, status=201).json()
    path = f"/chat/sessions/{session['id']}/messages"
    queued = request("POST", path, {"text": "Tổng tiền mua ngày 2026-11-25", "hosted_query": True},
                     status=202, headers=token()).json()
    outbound = []

    def respond(http_request):
        payload = json.loads(http_request.content)
        outbound.append(payload)
        return httpx.Response(200, json={"id": "resp_fixture", "object": "response", "status": "completed",
            "output": [{"type": "function_call", "id": "fc_fixture", "call_id": "call_fixture",
                        "name": "get_purchase_summary", "arguments": '{"date_from":"2026-11-25"}', "status": "completed"}],
            "usage": {"input_tokens": 140, "output_tokens": 21, "total_tokens": 161,
                      "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}})

    job = query_worker.claim(engine)
    assert str(job["message_id"]) == queued["assistant_message_id"]
    settings = ExtractionSettings(input_price=Decimal("0.01"), output_price=Decimal("0.02"), monthly_budget=Decimal("1000"))
    with OpenAI(api_key="synthetic", http_client=httpx.Client(transport=httpx.MockTransport(respond))) as provider:
        query_worker.run(engine, settings, job, provider, model="fixture")
    assert len(outbound) == 1 and outbound[0]["store"] is False and outbound[0]["parallel_tool_calls"] is False
    assert "2026-11-25" in outbound[0]["input"]
    assert len(outbound[0]["tools"]) == 11
    assert all(tool["strict"] and tool["parameters"]["additionalProperties"] is False for tool in outbound[0]["tools"])
    messages = request("GET", path).json()["items"]
    reply = next(row for row in messages if row["id"] == queued["assistant_message_id"])
    assert reply["status"] == "complete" and reply["metadata"]["query_result"]["link"].startswith("/bao-cao?")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT status FROM ai_api_usage WHERE chat_job_id=:id"), {"id": job["id"]}) == "succeeded"


def test_phase5_message_retry_retains_original_digest(business):
    import hashlib

    request, _, engine = business
    session = request("POST", "/chat/sessions", {}, status=201).json()
    path = f"/chat/sessions/{session['id']}/messages"
    headers = token()
    body = {"text": "Câu hỏi thử trước khi nâng cấp", "invoice_id": None, "invoice_version": None,
            "review_task_ids": [], "asset_ids": []}
    digest = hashlib.sha256(json.dumps([session["id"], None, body], sort_keys=True,
                                       separators=(",", ":")).encode()).hexdigest()
    saved = {"assistant_message_id": str(uuid4()), "user_message_id": str(uuid4())}
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO review_requests(operation,idempotency_key,request_digest,response)
            VALUES ('chat_message',:key,:digest,CAST(:response AS jsonb))
        """), {"key": headers["Idempotency-Key"], "digest": digest, "response": json.dumps(saved)})
    assert request("POST", path, {"text": body["text"], "hosted_query": False}, status=202, headers=headers).json() == saved
    assert request("GET", path).json()["items"] == []
