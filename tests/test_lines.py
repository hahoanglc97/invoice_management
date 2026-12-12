import re
from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
from io import BytesIO
from zoneinfo import ZoneInfo

import pytest
from openpyxl import load_workbook

from tests.test_review import create_catalog, image_bytes, line_form, signed_in, upload


class LineFilterForm(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.values = {}
        self.in_form = False
        self.select = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form" and attrs.get("class") == "line-filters":
            self.in_form = True
            self.action = attrs["action"]
            self.method = attrs["method"]
        if not self.in_form:
            return
        if tag == "input":
            self.values[attrs["name"]] = attrs.get("value", "")
        elif tag == "select":
            self.select = attrs["name"]
        elif tag == "option" and "selected" in attrs:
            self.values[self.select] = attrs["value"]

    def handle_endtag(self, tag):
        if tag == "form":
            self.in_form = False
        elif tag == "select":
            self.select = None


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


@pytest.mark.parametrize("year,month,last", [(2024, 2, 29), (2025, 2, 28), (2026, 12, 31)])
def test_calendar_month_keeps_filters_and_exports_matching_report(app_factory, year, month, last):
    with signed_in(app_factory) as (_app, client):
        supplier, product = create_catalog(client)
        start = f"{year}-{month:02d}-01"
        end = f"{year}-{month:02d}-{last}"
        for number, invoice_date, amount in [("MONTH-1", start, 100), ("MONTH-2", end, 200), ("OTHER", end, 400)]:
            _commit(client, supplier_id=supplier, product_id=product, number=number, invoice_date=invoice_date, amount=amount, product="Gạo")
        params = {"period": "month", "year": year, "month": month, "supplier": supplier, "product": product, "q": "MONTH", "from": "2020-01-01", "to": "2020-01-02"}
        page = client.get("/lines", params=params)
        assert page.status_code == 200
        assert f'id="filter-from" type="date" name="from" value="{start}"' in page.text
        assert f'id="filter-to" type="date" name="to" value="{end}"' in page.text
        assert f'<option value="{supplier}" selected' in page.text
        assert f'<option value="{product}" selected' in page.text
        assert 'name="q" value="MONTH"' in page.text
        assert "MONTH-1" in page.text and "MONTH-2" in page.text and "OTHER" not in page.text
        assert "300 đ" in page.text
        assert 'class="line-filter-panel"' in page.text
        assert "Tháng này" in page.text and "Tháng trước" in page.text
        export_url = unescape(re.search(r'href="(/lines.xlsx[^"]+)"', page.text).group(1))
        assert f"from={start}&to={end}&supplier={supplier}&product={product}&q=MONTH" in export_url
        sheet = load_workbook(BytesIO(client.get(export_url).content), data_only=True).active
        assert sheet.max_row == 4
        assert {sheet.cell(row, 3).value for row in (2, 3)} == {"MONTH-1", "MONTH-2"}
        assert sheet.cell(4, 9).value == 300


@pytest.mark.parametrize("year,month", [(2024, 13), (0, 2), (10000, 1), ("bad", 2), ("", 2)])
def test_calendar_month_rejects_invalid_values(app_factory, year, month):
    with signed_in(app_factory) as (_app, client):
        assert client.get("/lines", params={"period": "month", "year": year, "month": month}).status_code == 422


def test_date_range_form_keeps_filters_and_recovers_after_correction(app_factory):
    with signed_in(app_factory) as (_app, client):
        supplier, product = create_catalog(client)
        other_supplier = client.post("/api/suppliers", json={"name": "Khác"}).json()["id"]
        other_product = client.post("/api/products", json={"name": "Trà", "unit": "hộp"}).json()["id"]
        for number, day, amount, supplier_id, product_id in [
            ("RANGE-1", "2024-02-01", 100, supplier, product),
            ("RANGE-2", "2024-02-29", 200, supplier, product),
            ("RANGE-OLD", "2024-01-31", 400, supplier, product),
            ("RANGE-SUPPLIER", "2024-02-29", 800, other_supplier, product),
            ("RANGE-PRODUCT", "2024-02-29", 1600, supplier, other_product),
            ("UNRELATED", "2024-02-29", 3200, supplier, product),
        ]:
            _commit(client, supplier_id=supplier_id, product_id=product_id, number=number,
                    invoice_date=day, amount=amount, product="Gạo")

        initial_page = client.get("/lines").text
        initial = LineFilterForm(initial_page)
        assert 'id="filter-year"' not in initial_page
        assert 'id="filter-month"' not in initial_page
        assert "Áp dụng tháng" not in initial_page
        assert initial.method == "get"
        params = {**initial.values, "year": "", "from": "2024-02-29", "to": "2024-02-01",
                  "supplier": str(supplier), "product": str(product), "q": "RANGE"}
        invalid = client.get(initial.action, params=params)
        message = "Ngày bắt đầu phải trước hoặc bằng ngày kết thúc."
        assert invalid.status_code == 422
        assert invalid.headers["content-type"].startswith("text/html")
        assert '<details class="line-filter-panel" open>' in invalid.text
        assert f'<small id="filter-date-error" class="field-error" role="alert">{message}</small>' in invalid.text
        assert invalid.text.count('aria-invalid="true" aria-describedby="filter-date-error"') == 2
        assert 'class="line-report-total"' not in invalid.text
        assert 'href="/lines.xlsx' not in invalid.text
        form = LineFilterForm(invalid.text)
        assert {name: form.values[name] for name in ("from", "to", "supplier", "product", "q")} == {
            name: params[name] for name in ("from", "to", "supplier", "product", "q")
        }

        export = client.get("/lines.xlsx", params=params)
        assert export.status_code == 422
        assert export.json() == {"detail": message}

        corrected = client.get(form.action, params={**form.values, "year": "", "from": "2024-02-01", "to": "2024-02-29"})
        assert corrected.status_code == 200
        assert 'id="filter-date-error"' not in corrected.text
        assert "RANGE-1" in corrected.text and "RANGE-2" in corrected.text
        for excluded in ("RANGE-OLD", "RANGE-SUPPLIER", "RANGE-PRODUCT", "UNRELATED"):
            assert excluded not in corrected.text
        assert '<strong>300 đ</strong>' in corrected.text

        corrected_form = LineFilterForm(corrected.text)
        equal = client.get(corrected_form.action, params={**corrected_form.values, "from": "2024-02-29"})
        assert equal.status_code == 200
        assert "RANGE-2" in equal.text and "RANGE-1" not in equal.text
        assert '<strong>200 đ</strong>' in equal.text
        export_url = unescape(re.search(r'href="(/lines.xlsx[^"]+)"', equal.text).group(1))
        sheet = load_workbook(BytesIO(client.get(export_url).content), data_only=True).active
        assert sheet.max_row == 3
        assert sheet.cell(2, 3).value == "RANGE-2"
        assert sheet.cell(3, 9).value == 200


@pytest.mark.parametrize("utc_now", ["2026-12-31T18:30:00+00:00", "2027-01-15T10:00:00+00:00"])
def test_month_shortcuts_match_exact_ranges_and_export_across_year_boundary(app_factory, monkeypatch, utc_now):
    import app.main as main

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(utc_now).astimezone(tz or timezone.utc)

    monkeypatch.setattr(main, "datetime", FixedDatetime)
    today = FixedDatetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date()
    first = today.replace(day=1)
    previous_end = first - timedelta(days=1)
    previous_start = previous_end.replace(day=1)
    with signed_in(app_factory) as (_app, client):
        supplier, product = create_catalog(client)
        for number, day, amount in [("MATCH-CURRENT", first, 100), ("MATCH-PREVIOUS", previous_start, 200),
                                     ("MATCH-LAST", previous_end, 300), ("OTHER", previous_end, 800)]:
            _commit(client, supplier_id=supplier, product_id=product, number=number,
                    invoice_date=day.isoformat(), amount=amount, product="Gạo")
        fresh = client.get("/lines")
        assert f'name="from" value="{first}"' in fresh.text
        assert f'name="to" value="{today}"' in fresh.text
        assert re.search(r'aria-current="date"[^>]*>.*?Tháng này', fresh.text, re.S)
        assert fresh.text.count('aria-current="date"') == 1
        page = client.get("/lines", params={"supplier": supplier, "product": product, "q": "MATCH"})
        shortcuts = re.findall(r'class="button-secondary button-with-icon line-period" href="([^"]+)"', page.text)
        assert len(shortcuts) == 2
        for url, start, end, expected, total in [
            (shortcuts[0], first, today, {"MATCH-CURRENT"}, 100),
            (shortcuts[1], previous_start, previous_end, {"MATCH-PREVIOUS", "MATCH-LAST"}, 500),
        ]:
            report = client.get(unescape(url))
            form = LineFilterForm(report.text)
            assert form.values == {"from": str(start), "to": str(end), "supplier": str(supplier),
                                   "product": str(product), "q": "MATCH"}
            assert report.text.count('aria-current="date"') == 1
            assert f'<strong>{total} đ</strong>' in report.text
            export_url = unescape(re.search(r'href="(/lines.xlsx[^"]+)"', report.text).group(1))
            sheet = load_workbook(BytesIO(client.get(export_url).content), data_only=True).active
            assert {sheet.cell(row, 3).value for row in range(2, sheet.max_row)} == expected
            assert sheet.cell(sheet.max_row, 9).value == total
            assert all(start <= sheet.cell(row, 1).value.date() <= end for row in range(2, sheet.max_row))
        custom = client.get("/lines", params={"from": str(first), "to": str(today + timedelta(days=1))})
        assert 'aria-current="date"' not in custom.text
        unlimited = client.get("/lines", params={"from": "", "to": ""})
        assert 'aria-current="date"' not in unlimited.text
