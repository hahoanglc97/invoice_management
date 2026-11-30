import os
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, text

from app.core.config import Settings, database_url
from app.core.db import runtime_engine
from app.main import create_app
from app.core.storage import STORAGE_AREAS

ORIGIN = "https://example.test"


@pytest.fixture
def business(tmp_path):
    if os.environ.get("RUN_POSTGRES_TESTS") != "1":
        pytest.skip("Requires a migrated disposable PostgreSQL database")
    for area in STORAGE_AREAS:
        (tmp_path / area).mkdir()
    engine = runtime_engine()
    app = create_app(Settings(ORIGIN, tmp_path), engine)
    app.state.storage_root = tmp_path
    try:
        with TestClient(app, base_url=ORIGIN) as client:
            login = client.post("/api/auth/login", json={
                "username": "chủ-cửa-hàng", "password": "fixture-password-only",
            }, headers={"Origin": ORIGIN})
            assert login.status_code == 200
            headers = {"Origin": ORIGIN, "X-CSRF-Token": login.json()["csrf_token"]}

            def request(method, route, data=None, version=None, status=200, form=None, **options):
                request_headers = {**headers, **options.pop("headers", {})}
                if version is not None:
                    request_headers["If-Match"] = f'"{version}"'
                response = client.request(method, "/api" + route, json=data, data=form, headers=request_headers, **options)
                assert response.status_code == status, response.text
                return response

            yield request, client, engine
    finally:
        engine.dispose()


def test_draft_conversion_revision_and_audit(business):
    request, client, engine = business
    name = "Mì gói " + str(uuid4())
    product = request("POST", "/products", {
        "canonical_name": name, "base_unit": "gói", "variant": "tôm", "net_content": "65", "content_unit": "g",
    }, status=201).json()
    other = request("POST", "/products", {
        "canonical_name": name, "base_unit": "gói", "variant": "bò",
    }, status=201).json()
    assert product["id"] != other["id"]
    assert len(request("GET", "/products", params={"q": name}).json()["items"]) == 2
    pid = product["id"]
    base = request("GET", "/products/" + pid).json()["units"][0]
    assert base["is_base"] and Decimal(base["conversion_factor"]) == 1
    case = request("POST", f"/products/{pid}/units", {
        "unit_name": "thùng", "conversion_factor": "30",
    }, version=1, status=201).json()
    invoice = request("POST", "/invoices", {"invoice_number": name}, status=201).json()
    iid = invoice["id"]
    assert invoice["invoice_date"] is None and invoice["monetary_scale"] is None
    assert client.patch("/api/invoices/" + iid, json={"notes": "csrf required"}).status_code == 403
    line = request("POST", f"/invoices/{iid}/items", {
        "line_number": 1, "product_id": pid, "raw_product_name": "Mì tôm",
        "raw_quantities": [{"quantity": "4", "raw_unit": "thùng", "product_unit_id": case["id"]}],
        "printed_unit_price": "2833", "printed_line_amount": "340000",
        "gross_amount": "340000", "discount_amount": "0",
    }, version=1, status=201).json()
    assert Decimal(line["base_quantity"]) == 120
    assert Decimal(line["printed_unit_price"]) == 2833
    assert Decimal(line["effective_unit_price"]) == Decimal("2833.333333333333")
    request("PATCH", "/invoices/" + iid, {"notes": "stale"}, version=1, status=412)
    request("POST", f"/products/{pid}/units", {
        "unit_name": "Thùng", "conversion_factor": "24", "retire_unit_id": case["id"],
    }, version=2, status=201)
    edited = request("PATCH", "/invoice-items/" + line["id"], {"raw_packaging": "4 thùng"}, version=2).json()
    assert Decimal(edited["conversion_snapshot"][0]["conversion_factor"]) == 30
    assert Decimal(edited["base_quantity"]) == 120
    mixed = request("PATCH", "/invoice-items/" + line["id"], {"raw_quantities": [
        {"quantity": "4", "product_unit_id": case["id"]},
        {"quantity": "2", "product_unit_id": base["id"]},
    ]}, version=3).json()
    assert Decimal(mixed["base_quantity"]) == 122
    free = request("POST", f"/invoices/{iid}/items", {
        "line_number": 2, "product_id": pid, "is_free_item": True,
        "raw_quantities": [{"quantity": "1", "product_unit_id": base["id"]}],
    }, version=4, status=201).json()
    assert Decimal(free["base_quantity"]) == 1 and Decimal(free["net_amount"]) == 0
    request("POST", f"/invoices/{iid}/items", {
        "line_number": 3, "product_id": pid, "gross_amount": "0", "discount_amount": "1",
    }, version=5, status=422)
    request("POST", f"/invoices/{iid}/items", {
        "line_number": 3, "product_id": pid, "gross_amount": 1.2,
    }, version=5, status=422)
    assert request("GET", f"/invoice-items?invoice_id={iid}").json()["items"] == []
    assert len(request("GET", f"/invoice-items?invoice_id={iid}&status=needs_review").json()["items"]) == 2
    request("DELETE", "/invoice-items/" + free["id"], version=5)
    request("DELETE", "/invoices/" + iid, version=6, status=204)
    request("GET", "/invoices/" + iid, status=404)
    with engine.connect() as connection:
        actions = connection.execute(text(
            "SELECT action FROM audit_events WHERE entity_id = :key ORDER BY created_at"
        ), {"key": iid}).scalars().all()
        assert actions == ["create", "delete"]


def test_supplier_mapping_and_secure_image(business):
    request, client, engine = business
    sid = request("POST", "/suppliers", {"name": "Nhà cung cấp thử"}, status=201).json()["id"]
    p1 = request("POST", "/products", {"canonical_name": "Nước", "base_unit": "chai"}, status=201).json()["id"]
    p2 = request("POST", "/products", {"canonical_name": "Nước", "base_unit": "lon"}, status=201).json()["id"]
    route = f"/suppliers/{sid}/mappings"
    mapping = request("POST", route, {
        "product_id": p1, "supplier_product_name": "Nước chai", "supplier_product_code": "X",
    }, version=1, status=201).json()["id"]
    request("POST", route, {"product_id": p2, "supplier_product_name": "Nước lon", "supplier_product_code": "X"},
            version=2, status=409)
    supplier = request("PATCH", f"/suppliers/{sid}", {"phone": "0123456789"}, version=2).json()
    assert supplier["version"] == 3
    iid = request("POST", "/invoices", {"supplier_id": sid}, status=201).json()["id"]
    request("POST", f"/invoices/{iid}/items", {"line_number": 1, "product_id": p2, "supplier_product_id": mapping},
            version=1, status=422)
    image = BytesIO()
    Image.new("RGB", (12, 10), "white").save(image, "PNG")
    route = f"/invoices/{iid}/pages/1/content"
    request("PUT", route, version=1, content=b"invalid", headers={"Content-Type": "image/png"}, status=422)
    request("PUT", route, version=1, content=image.getvalue(), headers={"Content-Type": "image/png"})
    detail = request("GET", f"/invoices/{iid}").json()
    asset = f"/assets/{detail['pages'][0]['asset_id']}/content"
    assert request("GET", asset).content == image.getvalue()
    request("PUT", f"/invoices/{iid}/pages/2/content", version=2, content=image.getvalue(),
            headers={"Content-Type": "image/png"})
    pages = request("GET", f"/invoices/{iid}").json()["pages"]
    assert pages[0]["asset_id"] == pages[1]["asset_id"]
    with TestClient(client.app, base_url=ORIGIN) as anonymous:
        assert anonymous.get("/api" + asset).status_code == 401
    request("DELETE", f"/invoices/{iid}/pages/1", version=3)
    assert request("GET", asset).content == image.getvalue()
    request("DELETE", f"/invoices/{iid}/pages/2", version=4)
    request("GET", asset, status=404)
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM file_assets")).scalar() >= 1


def test_official_records_reject_draft_mutations(business):
    request, _, _ = business
    iid = request("POST", "/invoices", {}, status=201).json()["id"]
    row = request("POST", f"/invoices/{iid}/items", {"line_number": 1}, version=1, status=201).json()
    admin = create_engine(database_url(maintenance=True))
    try:
        with admin.begin() as connection:
            connection.execute(text("UPDATE invoices SET status = 'committed' WHERE id = :key"), {"key": iid})
        request("PATCH", f"/invoice-items/{row['id']}", {"raw_product_name": "changed"}, version=2, status=409)
        request("DELETE", f"/invoices/{iid}", version=2, status=409)
        assert len(request("GET", f"/invoice-items?invoice_id={iid}").json()["items"]) == 1
    finally:
        admin.dispose()
