import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from tests.test_review import FakeExtractor, create_catalog, line_form, signed_in, upload
from tests.test_upload import make_image


def invoice_link(html, invoice_id):
    match = re.search(rf'<a class="invoice-identity" href="/invoices/{invoice_id}">(.*?)</a>', html, re.S)
    assert match
    return " ".join(re.sub(r"<[^>]+>", " ", match[1]).split())


def test_same_filename_uploads_remain_identifiable_after_save_and_commit(app_factory):
    with signed_in(app_factory) as (_app, client):
        before = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).replace(microsecond=0)
        first = upload(client)
        time.sleep(1.1)  # Keep the displayed upload seconds distinct through real HTTP uploads.
        second = upload(client)
        after = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
        listing = client.get("/")
        first_label = invoice_link(listing.text, first)
        second_label = invoice_link(listing.text, second)
        assert first_label.startswith("invoice.jpg Tải lên ")
        assert second_label.startswith("invoice.jpg Tải lên ")
        assert first_label != second_label
        for label in (first_label, second_label):
            uploaded = datetime.strptime(label.split("Tải lên ")[1], "%d/%m/%Y %H:%M:%S").replace(
                tzinfo=ZoneInfo("Asia/Ho_Chi_Minh")
            )
            assert before <= uploaded <= after
            assert "None" not in label and "null" not in label and "·" not in label
        assert listing.text.index(f'/invoices/{second}') < listing.text.index(f'/invoices/{first}')

        supplier, product = create_catalog(client)
        for invoice_id, action, number in ((first, "save", "NHAP-1"), (second, "commit", "GN-2")):
            response = client.post(f"/invoices/{invoice_id}", data={
                "action": action, "supplier_id": str(supplier), "supplier_text": "Nhà cung cấp A",
                "number": number, "invoice_date": "2026-12-10", "printed_total": "100", "note": "",
                **line_form(product, amount="100"),
            }, follow_redirects=False)
            assert response.status_code == 303
            review = client.get(f"/invoices/{invoice_id}")
            assert review.status_code == 200 and number in review.text
        listing = client.get("/")
        for invoice_id, number in ((first, "NHAP-1"), (second, "GN-2")):
            label = invoice_link(listing.text, invoice_id)
            assert f"Nhà cung cấp A Số {number} Ngày 10/12/2026" in label
            assert "invoice.jpg" in label and "Tải lên" in label
        draft_section, committed_section = listing.text.split('aria-labelledby="committed-heading"')
        assert f'/invoices/{first}' in draft_section and f'/invoices/{second}' not in draft_section
        assert f'/invoices/{second}' in committed_section and f'/invoices/{first}' not in committed_section


@pytest.mark.parametrize("details, expected", [
    ({"supplier_name": "Nhà cung cấp chưa tạo"}, "Nhà cung cấp chưa tạo"),
    ({"invoice_number": "HD-9"}, "Số HD-9"),
    ({"invoice_date": "2026-12-10"}, "Ngày 10/12/2026"),
])
def test_invoice_list_shows_available_extracted_details_without_empty_fields(app_factory, details, expected):
    result = {"supplier_name": None, "invoice_number": None, "invoice_date": None, "total": None, "lines": [], **details}
    with signed_in(app_factory, FakeExtractor(result)) as (_app, client):
        response = client.post("/upload", files={"file": ("photo.jpg", make_image(), "image/jpeg")}, follow_redirects=False)
        invoice_id = response.headers["location"].rsplit("/", 1)[-1]
        label = invoice_link(client.get("/").text, invoice_id)
        assert label.startswith(expected + " photo.jpg · Tải lên ")
        assert "None" not in label and "null" not in label
        assert label.count("·") == 1
        assert client.get(response.headers["location"]).status_code == 200
