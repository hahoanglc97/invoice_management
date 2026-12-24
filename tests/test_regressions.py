import re
import sqlite3
from io import BytesIO

from openpyxl import load_workbook

from app.database import initialize_database
from tests.test_review import FakeExtractor, create_catalog, image_bytes, line_form, signed_in, upload

BLANK = {"action": "save", "supplier_id": "", "supplier_text": "", "number": "",
         "invoice_date": "", "printed_total": "", "note": ""}


def extracted_invoice(client):
    response = client.post("/upload", files={"file": ("a.jpg", image_bytes(), "image/jpeg")},
                           follow_redirects=False)
    return response.headers["location"]


def field(html, name):
    return re.search(rf'name="{name}"[^>]*?value="([^"]*)"', html).group(1)


def test_unread_ai_fields_render_blank(app_factory):
    result = {**FakeExtractor().result, "lines": [{"name": "Gạo"}]}
    with signed_in(app_factory, FakeExtractor(result)) as (_app, client):
        html = client.get(extracted_invoice(client)).text
        for name in ("supplier_text", "number", "printed_total", "invoice_date"):
            assert field(html, name) == ""
        assert '"None"' not in html


def test_cleared_ai_values_stay_cleared(app_factory):
    result = {"supplier_name": "Đại Phát", "invoice_number": "SAI", "invoice_date": "2026-12-01",
              "total": 999, "lines": []}
    with signed_in(app_factory, FakeExtractor(result)) as (_app, client):
        url = extracted_invoice(client)
        assert field(client.get(url).text, "supplier_text") == "Đại Phát"
        client.post(url, data=BLANK)
        html = client.get(url).text
        for name in ("supplier_text", "number", "printed_total", "invoice_date"):
            assert field(html, name) == ""
        assert "Đại Phát" not in client.get("/").text


def test_search_ignores_vietnamese_case_and_treats_wildcards_literally(app_factory):
    with signed_in(app_factory) as (_app, client):
        create_catalog(client, "Đại Phát", "Đường")
        assert client.get("/api/suppliers", params={"q": "đại"}).json()[0]["label"] == "Đại Phát"
        assert client.get("/api/products", params={"q": "đường"}).json()
        assert client.get("/api/products", params={"q": "%"}).json() == []


def test_products_with_same_joined_text_stay_distinct(app_factory):
    with signed_in(app_factory) as (app, client):
        _, first = create_catalog(client, product_name="Mắm chai", unit="lớn")
        _, second = create_catalog(client, product_name="Mắm", unit="chai lớn")
        assert first != second

        # Upgrade from schema 3 rewrites old keys, so existing products are still matched.
        data_dir = app.state.settings.data_dir
        with sqlite3.connect(data_dir / "invoices.sqlite3") as connection:
            connection.execute("UPDATE products SET name_key = 'mắm chai lớn' WHERE id = ?", (first,))
            connection.execute("DELETE FROM products WHERE id = ?", (second,))
            connection.execute("PRAGMA user_version = 3")
        initialize_database(data_dir)
        _, again = create_catalog(client, product_name="Mắm chai", unit="lớn")
        assert again == first


def test_line_errors_point_at_the_right_row(app_factory):
    with signed_in(app_factory) as (_app, client):
        rows = line_form(None, name="thiếu sản phẩm", amount="5")
        rows = {key: [""] + values for key, values in rows.items()}
        response = client.post(f"/invoices/{upload(client)}", data={**BLANK, "action": "commit", **rows})
        second_row = response.text.split('class="line-row"')[2]
        assert "Chọn sản phẩm.</small>" in second_row


def test_export_keeps_text_as_text_and_quotes_filename(app_factory):
    with signed_in(app_factory) as (_app, client):
        supplier, product = create_catalog(client)
        client.post(f"/invoices/{upload(client)}", data={
            **BLANK, "action": "commit", "supplier_id": str(supplier), "invoice_date": "2026-12-10",
            **line_form(product, name="=1+1", amount="5"),
        })
        response = client.get("/lines.xlsx?from=2026-12-01&to=2026-12-31")
        assert response.headers["content-disposition"].endswith('.xlsx"')
        cell = load_workbook(BytesIO(response.content)).active["E2"]
        assert (cell.value, cell.data_type) == ("=1+1", "s")
