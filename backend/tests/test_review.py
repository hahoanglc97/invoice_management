from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from sqlalchemy import text
from PIL import Image, PngImagePlugin

from app.ingestion import processing as queue
from app.ingestion.extraction import conflict_findings, normalized_document
from test_business import business
from test_extraction import document, png, upload


def token():
    return {"Idempotency-Key": str(uuid4())}


def unique_image(second=False):
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("fixture", str(uuid4()))
    output = BytesIO()
    with Image.open(BytesIO(png(second))) as image:
        image.save(output, format="PNG", pnginfo=metadata)
    return output.getvalue()


def supplier(request, name, aliases=None):
    return request("POST", "/suppliers", {"name": name, "aliases": aliases or []}, status=201).json()


def product(request, variant="tôm"):
    return request("POST", "/products", {"canonical_name": "Mì Kokomi 65 g", "variant": variant, "base_unit": "gói"},
                   status=201).json()


def draft(request, vendor, code, total="340000"):
    return request("POST", "/invoices", {
        "supplier_id": vendor["id"], "invoice_number": code, "invoice_date": "2026-09-22",
        "monetary_scale": "1", "subtotal_amount": total, "total_amount": total, "adjustment_amount": "0",
    }, status=201).json()


def packaging(request, item, factor="30"):
    return request("POST", "/products/" + item["id"] + "/units", {
        "unit_name": "thùng", "conversion_factor": factor, "barcode": "893050000001",
    }, version=item["version"], status=201).json()


def line(request, invoice, item, unit, *, quantity="4", price="340000", unit_price="2833", free=False, mapping=None):
    return request("POST", f"/invoices/{invoice['id']}/items", {
        "line_number": 1, "product_id": item["id"], "supplier_product_id": mapping,
        "raw_quantities": [{"quantity": quantity, "raw_unit": unit["unit_name"], "product_unit_id": unit["id"]}],
        "printed_unit_price": unit_price, "printed_line_amount": price,
        "gross_amount": price, "discount_amount": "0", "is_free_item": free,
    }, version=invoice["version"], status=201).json()


def test_cases_a_c_d_e_and_official_void(business):
    request, _, engine = business
    first = supplier(request, "Nhà cung cấp mã " + str(uuid4()), ["Tên khác độc nhất " + str(uuid4())])
    second = supplier(request, "Nhà cung cấp thứ hai " + str(uuid4()))
    item, other = product(request), product(request, "bò")
    assert item["id"] != other["id"]
    unit = packaging(request, item)

    def mapping(vendor, label, code):
        return request("POST", f"/suppliers/{vendor['id']}/mappings", {
            "product_id": item["id"], "product_unit_id": unit["id"], "supplier_product_name": label,
            "supplier_product_code": code,
        }, version=1, status=201).json()

    map1 = mapping(first, "Kokomi tôm", "K-1")
    map2 = mapping(second, "Mì tôm chua cay", "other-code")
    assert request("GET", "/resolution/products", params={"supplier_id": first["id"], "code": "K-1"}).json()["items"][0]["mapping_id"] == map1["id"]
    assert request("GET", "/resolution/products", params={"supplier_id": second["id"], "name": "Mì tôm chua cay"}).json()["items"][0]["id"] == item["id"]
    assert request("GET", "/resolution/products", params={"barcode": unit["barcode"]}).json()["items"][0]["rank"] == 1
    assert request("GET", "/resolution/suppliers", params={"name": first["aliases"][0]}).json()["items"][0]["id"] == first["id"]
    matches = request("GET", "/resolution/products", params={"name": item["canonical_name"]}).json()["items"]
    assert {item["id"], other["id"]} <= {candidate["id"] for candidate in matches}

    invoice = draft(request, first, "INV-A")
    purchased = line(request, invoice, item, unit, mapping=map1["id"])
    assert Decimal(purchased["base_quantity"]) == 120
    assert Decimal(purchased["printed_unit_price"]) == 2833
    assert Decimal(purchased["effective_unit_price"]) == Decimal("2833.333333333333")
    confirmed = request("POST", f"/invoices/{invoice['id']}/commit", version=2, headers=token()).json()
    assert confirmed["status"] == "committed" and confirmed["committed_at"]
    free_invoice = draft(request, second, "INV-E", "0")
    free = line(request, free_invoice, item, unit, quantity="1", price="0", unit_price="0", free=True, mapping=map2["id"])
    assert Decimal(free["base_quantity"]) == 30 and Decimal(free["net_amount"]) == 0
    assert request("POST", f"/invoices/{free_invoice['id']}/commit", version=2, headers=token()).json()["status"] == "committed"
    with engine.connect() as connection:
        observed = connection.execute(text("""
            SELECT sum(li.net_amount), sum(li.base_quantity)
            FROM invoice_items li JOIN invoices i ON li.invoice_id=i.id
            WHERE i.id IN (:first,:second) AND i.status='committed'
        """), {"first": invoice["id"], "second": free_invoice["id"]}).one()
        assert observed == (Decimal(340000), Decimal(150))
    request("PATCH", f"/invoice-items/{purchased['id']}", {"raw_packaging": "edited"}, version=3, status=409)
    cancel = request("POST", f"/invoices/{invoice['id']}/void", {"confirm": True, "reason": "Hủy bản thử"},
                     version=3, headers=token()).json()
    assert cancel["status"] == "voided" and cancel["total_amount"] == confirmed["total_amount"]
    assert request("GET", "/invoice-items", params={"invoice_id": invoice["id"]}).json()["items"] == []


def test_case_b_persistent_targeted_reviews_and_adjustment_gate(business):
    request, _, _ = business
    invoice = request("POST", "/invoices", {
        "invoice_number": "CASE-B-" + str(uuid4()), "printed_totals": {"total": "16,130"},
    }, status=201).json()
    iid = invoice["id"]
    item = request("POST", f"/invoices/{iid}/items", {
        "line_number": 1, "raw_product_name": "Sài Gòn", "raw_quantities": [{"quantity": "50", "raw_unit": "T"}],
        "printed_unit_price": "267", "printed_line_amount": "13350",
    }, version=1, status=201).json()
    assert item["base_quantity"] is None
    request("POST", f"/invoices/{iid}/items", {
        "line_number": 2, "raw_product_name": "333", "raw_quantities": [{"quantity": "10", "raw_unit": "T"}],
        "printed_unit_price": "278", "printed_line_amount": "2780",
    }, version=2, status=201)
    tasks = request("GET", f"/reviews?invoice_id={iid}").json()["items"]
    assert {task["issue_code"] for task in tasks} >= {"supplier", "date", "scale", "product", "quantity", "amount"}
    assert request("GET", f"/reviews?invoice_id={iid}").json()["items"] == tasks
    request("POST", f"/invoices/{iid}/commit", version=3, headers=token(), status=409)
    scale = next(task for task in tasks if task["issue_code"] == "scale")
    request("POST", f"/reviews/{scale['id']}/resolve", {"action": "dismiss", "reason": "bỏ qua"},
            version=3, headers=token(), status=409)
    retry = token()
    result = request("POST", f"/reviews/{scale['id']}/resolve", {"value": {"monetary_scale": "1000"}},
                     version=3, headers=retry).json()
    assert result["resolved"]["status"] == "resolved" and result["version"] == 4
    assert request("POST", f"/reviews/{scale['id']}/resolve", {"value": {"monetary_scale": "1000"}},
                   version=3, headers=retry).json() == result
    stale = next(task for task in tasks if task["issue_code"] == "date")
    request("POST", f"/reviews/{stale['id']}/resolve", {"value": {"invoice_date": "2026-09-22"}},
            version=3, headers=token(), status=412)
    current = request("GET", f"/reviews?invoice_id={iid}").json()["items"]
    required = next(task for task in current if task["issue_code"] == "product")
    created = request("POST", f"/reviews/{required['id']}/resolve", {"create_product": {
        "canonical_name": "Bia Sài Gòn", "variant": "lon 330 ml", "base_unit": "lon",
    }}, version=4, headers=token()).json()
    assert created["version"] == 5
    adjusted = request("PATCH", f"/invoices/{iid}", {"adjustment_amount": "-1"}, version=5).json()
    blocked = request("POST", f"/invoices/{iid}/commit", version=adjusted["version"], headers=token(), status=409).json()
    assert "adjustment_policy" in {issue["code"] for issue in blocked["error"]["field_errors"]}


def test_case_f_concurrent_different_photos_and_idempotency(business):
    request, client, engine = business
    vendor, item = supplier(request, "Nhà cung cấp đối chiếu " + str(uuid4())), product(request)
    unit = packaging(request, item)
    a, b = draft(request, vendor, "CASE-F-" + str(uuid4())), draft(request, vendor, None)
    for entry, page in ((a, unique_image()), (b, unique_image(True))):
        request("PUT", f"/invoices/{entry['id']}/pages/1/content", version=1, content=page,
                headers={"Content-Type": "image/png"})
        line(request, {**entry, "version": 2}, item, unit)

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [(entry, token()) for entry in (a, b)]
        auth = client.get("/api/auth/me").json()["csrf_token"]
        results = list(pool.map(lambda pair: client.post(f"/api/invoices/{pair[0]['id']}/commit", headers={
            **pair[1], "If-Match": '"3"', "Origin": "https://example.test", "X-CSRF-Token": auth,
        }), requests))
    assert sorted(response.status_code for response in results) == [200, 409]
    winner, replay = next(pair for pair, response in zip(requests, results) if response.status_code == 200)
    committed = request("POST", f"/invoices/{winner['id']}/commit", version=3, headers=replay).json()
    assert committed["status"] == "committed"
    loser = a if winner["id"] == b["id"] else b
    tasks = request("GET", "/reviews", params={"invoice_id": loser["id"]}).json()["items"]
    assert any(task["issue_code"] == "duplicate" for task in tasks)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM audit_events WHERE entity_id=:id AND action='committed'"),
                                 {"id": winner["id"]}) == 1


def test_case_h_requires_explicit_source_resolution_and_links_evidence(business):
    request, _, engine = business
    vendor, item = supplier(request, "Nhà cung cấp nguồn " + str(uuid4())), product(request)
    unit = request("GET", f"/products/{item['id']}").json()["units"][0]
    loaded = upload(request, [unique_image()], None, str(uuid4())).json()["documents"][0]
    job = queue.claim(engine)
    page = job["payload"]["pages"][0]
    as_text, _ = normalized_document(document("10"), {"p1-r1"})
    vision, _ = normalized_document(document("18", "p1"), {"p1"})

    def result(method, output, metadata, findings):
        return {"extraction_method": method, "model": "fixture", "schema_version": "1", "prompt_version": "fixture",
                "input_metadata": metadata, "normalized_response": output, "findings": findings, "status": "completed"}

    local = {"invoice_page_id": page["id"], "asset_id": page["asset_id"], "page_number": 1, "engine": "tesseract",
             "engine_version": "fixture", "configuration": {}, "raw_text": "10",
             "structured_output": {"rows": [{"id": "p1-r1", "bbox": [10, 20, 40, 45]}]}, "processing_time_ms": 1}
    assert queue.finish(engine, job, [local], [
        result("ocr_text_llm", as_text, {"source_ids": ["p1-r1"]}, []),
        result("vision_llm", vision, {"pages": ["p1"]}, conflict_findings(as_text, vision)),
    ])
    iid = loaded["invoice_id"]
    header = request("PATCH", f"/invoices/{iid}", {"supplier_id": vendor["id"], "invoice_date": "2026-09-22",
        "monetary_scale": "1", "adjustment_amount": "0", "subtotal_amount": "340000", "total_amount": "340000"},
        version=2).json()
    updated = line(request, header, item, unit, quantity="10", unit_price="34000")
    request("POST", f"/invoices/{iid}/commit", version=4, headers=token(), status=409)
    task = next(task for task in request("GET", f"/reviews?invoice_id={iid}").json()["items"]
                if task["issue_code"] == "source_confirmation")
    runs = request("GET", f"/invoices/{iid}/extraction").json()["items"]
    assert {run["normalized_response"]["items"][0]["quantities"][0]["amount"]["value"] for run in runs} == {"10", "18"}
    text_id = next(run["id"] for run in runs if run["extraction_method"] == "ocr_text_llm")
    result = request("POST", f"/reviews/{task['id']}/resolve", {
        "reason": "Đã kiểm tra ảnh gốc và xác nhận số lượng và đơn vị trên dòng đã nhập.",
        "evidence": [{"item_id": updated["id"], "run_id": text_id, "source_id": "p1-r1", "field_name": "quantity"}],
        "commit_when_ready": True,
    }, version=4, headers=token()).json()
    assert result["status"] == "committed", result["blockers"]
    evidence = request("GET", f"/invoices/{iid}/evidence").json()
    assert len(evidence) == 1 and evidence[0]["bbox"] == [10, 20, 40, 45]
