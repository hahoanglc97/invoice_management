from datetime import datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

from openpyxl import load_workbook

from tests.test_review import create_catalog, image_bytes, line_form, signed_in, upload


def _commit(client, *, supplier_id, product_id, number, invoice_date, amount, product):
    invoice_id = upload(client)
    response = client.post(
        f"/invoices/{invoice_id}",
        data={
            "action": "commit",
            "supplier_id": str(supplier_id),
            "supplier_text": f"Nhà cung cấp {supplier_id}",
            "number": number,
            "invoice_date": invoice_date,
            "printed_total": str(amount),
            "note": "",
            **line_form(product_id, name=product, quantity="1.5", price=str(amount), amount=str(amount)),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    return invoice_id


def test_lines_default_month_filters_committed_rows_and_computes_total(app_factory):
    with signed_in(app_factory) as (_app, client):
        supplier_a, rice = create_catalog(client)
        tea = client.post("/api/products", json={"name": "Trà", "unit": "hộp"}).json()["id"]
        supplier_b = client.post("/api/suppliers", json={"name": "Nhà cung cấp B"}).json()["id"]
        today = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date()
        first_of_month = today.replace(day=1)
        previous_month = first_of_month - timedelta(days=1)

        rice_invoice = _commit(client, supplier_id=supplier_a, product_id=rice, number="A-RICE", invoice_date=first_of_month.isoformat(), amount=100, product="Gạo")
        _commit(client, supplier_id=supplier_a, product_id=tea, number="A-TEA", invoice_date=today.isoformat(), amount=200, product="Trà")
        _commit(client, supplier_id=supplier_b, product_id=rice, number="B-RICE", invoice_date=today.isoformat(), amount=300, product="Gạo")
        _commit(client, supplier_id=supplier_b, product_id=rice, number="OLD-RICE", invoice_date=previous_month.isoformat(), amount=400, product="Gạo")
        upload(client)

        response = client.get("/lines")
        assert response.status_code == 200
        assert f'value="{first_of_month.isoformat()}"' in response.text
        assert f'value="{today.isoformat()}"' in response.text
        assert "A-RICE" in response.text and "A-TEA" in response.text and "B-RICE" in response.text
        assert "OLD-RICE" not in response.text
        assert "invoice.jpg" not in response.text
        assert "600 đ" in response.text
        assert f'href="/invoices/{rice_invoice}"' in response.text
        assert 'class="sort-column"' in response.text
        assert 'class="lines-table"' in response.text

        filtered = client.get(
            "/lines",
            params={
                "from": first_of_month.isoformat(),
                "to": today.isoformat(),
                "supplier": supplier_a,
                "product": rice,
                "q": "A-RICE",
            },
        )
        assert "A-RICE" in filtered.text
        assert "A-TEA" not in filtered.text
        assert "B-RICE" not in filtered.text
        assert "100 đ" in filtered.text
        assert 'id="filter-supplier" name="supplier"' in filtered.text
        assert f'<option value="{supplier_a}" selected' in filtered.text
        assert f'<option value="{rice}" selected' in filtered.text
        assert f'href="/lines.xlsx?from={first_of_month.isoformat()}&amp;to={today.isoformat()}&amp;supplier={supplier_a}&amp;product={rice}&amp;q=A-RICE"' in filtered.text


def test_lines_xlsx_exports_exact_filtered_rows_numeric_values_and_total(app_factory):
    with signed_in(app_factory) as (_app, client):
        supplier_id, product_id = create_catalog(client)
        invoice_date = "2026-12-10"
        _commit(client, supplier_id=supplier_id, product_id=product_id, number="XLSX-1", invoice_date=invoice_date, amount=1_234_567, product="Gạo")
        _commit(client, supplier_id=supplier_id, product_id=product_id, number="XLSX-2", invoice_date=invoice_date, amount=765_433, product="Gạo")
        upload(client)
        params = {"from": invoice_date, "to": invoice_date, "supplier": supplier_id, "product": product_id, "q": "XLSX-1"}

        response = client.get("/lines.xlsx", params=params)

        assert response.status_code == 200
        assert "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" in response.headers["content-type"]
        assert f"{invoice_date}" in response.headers["content-disposition"]
        workbook = load_workbook(BytesIO(response.content), data_only=True)
        assert workbook.sheetnames == ["Dòng hàng"]
        sheet = workbook.active
        assert [cell.value for cell in sheet[1]] == [
            "Ngày", "Nhà cung cấp", "Số hóa đơn", "Sản phẩm", "Tên in", "Số lượng", "Đơn vị", "Đơn giá (đ)", "Thành tiền (đ)"
        ]
        assert sheet.max_row == 3
        assert [cell.value for cell in sheet[2]][2] == "XLSX-1"
        assert [cell.value for cell in sheet[2]][5] == 1.5
        assert type(sheet[2][5].value) is float
        assert type(sheet[2][8].value) is int
        assert sheet[2][8].value == 1_234_567
        assert sheet[2][8].number_format == "#,##0"
        assert [cell.value for cell in sheet[3]][0] == "Tổng"
        assert sheet[3][8].value == 1_234_567


def test_lines_page_and_export_require_signed_in_owner(app_factory):
    with signed_in(app_factory) as (_app, client):
        client.post("/logout")

        page = client.get("/lines", follow_redirects=False)
        export = client.get("/lines.xlsx", follow_redirects=False)

        assert page.status_code == export.status_code == 303
        assert page.headers["location"] == export.headers["location"] == "/login"
