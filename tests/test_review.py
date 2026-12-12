from contextlib import contextmanager
from io import BytesIO
import json
import re

import pytest

from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app


class FakeExtractor:
    def __init__(self, result=None):
        self.result = result or {
            "supplier_name": None,
            "invoice_number": None,
            "invoice_date": None,
            "total": None,
            "lines": [],
        }

    def extract(self, _jpeg_bytes):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result, "raw provider content"


@contextmanager
def signed_in(app_factory, extractor=None):
    app = app_factory(extractor=extractor or FakeExtractor())
    with TestClient(app) as client:
        assert client.post("/login", data={"password": "correct horse battery staple"}).status_code == 200
        yield app, client


def image_bytes():
    output = BytesIO()
    Image.new("RGB", (48, 32), "white").save(output, format="JPEG")
    return output.getvalue()


def upload(client):
    response = client.post(
        "/upload",
        data={"send_to_ai": "false"},
        files={"file": ("invoice.jpg", image_bytes(), "image/jpeg")},
        follow_redirects=False,
    )
    assert response.status_code == 303
    return response.headers["location"].rsplit("/", 1)[-1]


def create_catalog(client, supplier_name="Nhà cung cấp A", product_name="Gạo", unit="kg"):
    supplier = client.post("/api/suppliers", json={"name": supplier_name})
    product = client.post("/api/products", json={"name": product_name, "unit": unit})
    assert supplier.status_code == product.status_code == 200
    return supplier.json()["id"], product.json()["id"]


def line_form(product_id, *, name="Gạo", unit="kg", quantity="1", price="100", amount=""):
    return {
        "line_printed_name": [name],
        "line_printed_unit": [unit],
        "line_product_id": [str(product_id) if product_id else ""],
        "line_product_text": [name if product_id else ""],
        "line_quantity": [quantity],
        "line_unit_price": [price],
        "line_amount": [amount],
    }


def test_review_page_renders_editable_invoice_header_lines_and_ai_markers(app_factory):
    result = {
        "supplier_name": "Nhà cung cấp A",
        "invoice_number": "HD-9",
        "invoice_date": "2026-12-10",
        "total": 100,
        "lines": [{"name": "Gạo", "unit": "kg", "quantity": "1", "unit_price": 100, "amount": 100}],
    }
    with signed_in(app_factory, FakeExtractor(result)) as (_app, client):
        response = client.post(
            "/upload", files={"file": ("invoice.jpg", image_bytes(), "image/jpeg")},
            follow_redirects=False,
        )
        review = client.get(response.headers["location"])

        assert 'name="supplier_text"' in review.text
        assert 'name="number"' in review.text
        assert 'name="invoice_date"' in review.text
        assert 'name="printed_total"' in review.text
        assert 'name="note"' in review.text
        assert 'name="line_printed_name"' in review.text
        assert 'name="line_printed_unit"' in review.text
        assert 'name="line_product_id"' in review.text
        assert 'name="line_quantity"' in review.text
        assert 'name="line_unit_price"' in review.text
        assert 'name="line_amount"' in review.text
        assert "ai-highlight" in review.text

        saved = client.post(
            response.headers["location"],
            data={
                "action": "save", "supplier_id": "", "supplier_text": "Nhà cung cấp A",
                "number": "HD-9", "invoice_date": "2026-12-10", "printed_total": "100",
                "note": "", "line_printed_name": ["Gạo"], "line_printed_unit": ["kg"],
                "line_product_id": [""], "line_product_text": ["Gạo"], "line_quantity": ["1"],
                "line_unit_price": ["100"], "line_amount": ["100"],
                "line_ai_json": [json.dumps({"name": "Gạo", "unit": "kg", "quantity": "1", "unit_price": 100, "amount": 100})],
            },
            follow_redirects=False,
        )
        assert saved.status_code == 303
        assert "ai-highlight" in client.get(response.headers["location"]).text


def test_search_and_quick_create_supplier_product_are_idempotent(app_factory):
    with signed_in(app_factory) as (_app, client):
        supplier1 = client.post("/api/suppliers", json={"name": "  Nhà cung cấp A "})
        supplier2 = client.post("/api/suppliers", json={"name": "nhà   cung cấp a"})
        product1 = client.post("/api/products", json={"name": "Gạo thơm", "unit": "bao"})
        product2 = client.post("/api/products", json={"name": " GẠO THƠM ", "unit": "bao"})

        assert supplier1.status_code == supplier2.status_code == 200
        assert supplier1.json() == supplier2.json()
        assert product1.json() == product2.json()
        assert client.get("/api/suppliers", params={"q": "cấp a"}).json()[0] == supplier1.json()
        assert client.get("/api/products", params={"q": "thơm"}).json()[0] == product1.json()


def test_save_draft_accepts_partial_values_and_preserves_parse_errors(app_factory):
    with signed_in(app_factory) as (_app, client):
        invoice_id = upload(client)
        response = client.post(
            f"/invoices/{invoice_id}",
            data={"action": "save", "supplier_text": "Nhà cung cấp mới", "number": "X", "invoice_date": "", "printed_total": "bad", "note": "Ghi chú", **line_form(None, quantity="1,25", price="10")},
            follow_redirects=False,
        )

        assert response.status_code == 422
        assert "printed_total" in response.text
        assert 'value="bad"' in response.text
        assert 'value="1,25"' in response.text

        saved = client.post(
            f"/invoices/{invoice_id}",
            data={"action": "save", "supplier_text": "Nhà cung cấp mới", "number": "X", "invoice_date": "", "printed_total": "340.000 đ", "note": "Ghi chú", **line_form(None, quantity="1,25", price="10")},
            follow_redirects=False,
        )
        review = client.get(f"/invoices/{invoice_id}")

        assert saved.status_code == 303
        assert 'value="Nhà cung cấp mới"' in review.text
        assert 'value="340000"' in review.text
        assert 'value="1.25"' in review.text
        assert "Ghi chú" in review.text


def test_commit_reports_required_fields_and_saves_valid_partial_draft(app_factory):
    with signed_in(app_factory) as (_app, client):
        invoice_id = upload(client)
        response = client.post(
            f"/invoices/{invoice_id}",
            data={"action": "commit", "supplier_text": "", "number": "", "invoice_date": "", "printed_total": "", "note": "", **line_form(None, quantity="", price="100")},
            follow_redirects=False,
        )

        assert response.status_code == 422
        assert "Chọn nhà cung cấp" in response.text
        assert "Nhập ngày hóa đơn" in response.text
        assert "Thêm ít nhất một dòng hàng" not in response.text
        assert "Chọn sản phẩm" in response.text
        assert "Nhập số lượng" in response.text
        assert "Nháp" in response.text


def test_case_a_printed_amount_wins_and_commit_creates_product_alias(app_factory):
    with signed_in(app_factory) as (_app, client):
        invoice_id = upload(client)
        supplier_id, product_id = create_catalog(client)
        values = {
            "action": "commit",
            "supplier_id": str(supplier_id),
            "supplier_text": "Nhà cung cấp A",
            "number": "HD-A",
            "invoice_date": "2026-12-10",
            "printed_total": "340.000",
            "note": "",
            **line_form(product_id, name="Tên in", unit="bao", quantity="120", price="2.833", amount="340.000"),
        }

        response = client.post(f"/invoices/{invoice_id}", data=values, follow_redirects=False)
        review = client.get(f"/invoices/{invoice_id}")

        assert response.status_code == 303
        assert "Đã ghi nhận" in review.text
        assert "Tổng dòng hàng khác tổng hóa đơn" not in review.text
        assert "340.000 đ" in review.text
        assert "ai-highlight" not in review.text
        assert client.get("/").status_code == 200


@pytest.mark.parametrize(
    ("quantity", "price", "amount", "shown_price", "shown_amount"),
    [
        ("120", "2.833", "340.000", "2.833 đ", "340.000 đ"),
        ("2", "", "100", "—", "100 đ"),
        ("2", "0", "0", "0 đ", "0 đ"),
    ],
)
def test_committed_page_shows_separate_recorded_line_values(
    app_factory, quantity, price, amount, shown_price, shown_amount
):
    with signed_in(app_factory) as (_app, client):
        invoice_id = upload(client)
        supplier_id, product_id = create_catalog(client)
        response = client.post(
            f"/invoices/{invoice_id}",
            data={
                "action": "commit", "supplier_id": str(supplier_id),
                "supplier_text": "Nhà cung cấp A", "number": "RECORDED",
                "invoice_date": "2026-12-10", "printed_total": amount, "note": "",
                **line_form(product_id, quantity=quantity, price=price, amount=amount),
            },
            follow_redirects=False,
        )
        assert response.status_code == 303
        review = client.get(f"/invoices/{invoice_id}")
        assert review.status_code == 200
        lines = re.search(r'<ol class="committed-lines">(.*?)</ol>', review.text, re.S).group(1)
        lines = re.sub(r"\s+", " ", lines)

        for label, value in (
            ("Số lượng", quantity),
            ("Đơn giá", shown_price),
            ("Thành tiền đã ghi nhận", shown_amount),
        ):
            assert f"<dt>{label}</dt><dd>{value}</dd>" in lines
        assert "×" not in lines
        assert " = " not in lines
        assert "339.960" not in lines
        assert "None" not in lines


def test_committed_product_alias_prefills_next_matching_extraction(app_factory):
    extraction = {
        "supplier_name": "Nhà cung cấp A", "invoice_number": "AI-1",
        "invoice_date": "2026-12-10", "total": 100,
        "lines": [{"name": "Gạo in", "unit": "kg", "quantity": "1", "unit_price": 100, "amount": 100}],
    }
    with signed_in(app_factory, FakeExtractor(extraction)) as (_app, client):
        supplier_id, product_id = create_catalog(client)
        invoice_id = upload(client)
        client.post(
            f"/invoices/{invoice_id}",
            data={
                "action": "commit", "supplier_id": str(supplier_id),
                "supplier_text": "Nhà cung cấp A", "number": "FIRST",
                "invoice_date": "2026-12-10", "printed_total": "100", "note": "",
                **line_form(product_id, name="Gạo in", quantity="1", price="100", amount="100"),
            },
            follow_redirects=False,
        )
        response = client.post(
            "/upload", files={"file": ("next.jpg", image_bytes(), "image/jpeg")},
            follow_redirects=False,
        )
        review = client.get(response.headers["location"])

        assert "Sản phẩm gợi ý: Gạo · kg" in review.text


def test_product_alias_is_not_suggested_for_a_different_supplier(app_factory):
    from app.database import connect_database

    extraction = {
        "supplier_name": "Nhà cung cấp B", "invoice_number": "B-1",
        "invoice_date": "2026-12-10", "total": 100,
        "lines": [{"name": "Gạo in", "unit": "kg", "quantity": "1", "unit_price": 100, "amount": 100}],
    }
    with signed_in(app_factory, FakeExtractor(extraction)) as (app, client):
        supplier_a, product_id = create_catalog(client)
        client.post("/api/suppliers", json={"name": "Nhà cung cấp B"})
        connection = connect_database(app.state.settings.data_dir)
        try:
            connection.execute(
                "INSERT INTO product_aliases(supplier_id, printed_key, product_id) VALUES (?, ?, ?)",
                (supplier_a, "gạo in", product_id),
            )
            connection.commit()
        finally:
            connection.close()

        response = client.post(
            "/upload", files={"file": ("different-supplier.jpg", image_bytes(), "image/jpeg")},
            follow_redirects=False,
        )
        review = client.get(response.headers["location"])

        assert "Nhà cung cấp B" in review.text
        assert "Sản phẩm gợi ý:" not in review.text


def test_commit_autofills_half_up_and_free_goods_zero_amount(app_factory):
    with signed_in(app_factory) as (_app, client):
        supplier_id, product_id = create_catalog(client)
        invoice_id = upload(client)
        values = {
            "action": "commit",
            "supplier_id": str(supplier_id),
            "supplier_text": "Nhà cung cấp A",
            "number": "HD-FREE",
            "invoice_date": "2026-12-10",
            "printed_total": "2",
            "note": "",
            "line_printed_name": ["Mẫu", "Tặng"],
            "line_printed_unit": ["kg", "kg"],
            "line_product_id": [str(product_id), str(product_id)],
            "line_product_text": ["Gạo", "Gạo"],
            "line_quantity": ["1,5", "2"],
            "line_unit_price": ["1", "0"],
            "line_amount": ["", ""],
        }

        client.post(f"/invoices/{invoice_id}", data=values, follow_redirects=False)
        review = client.get(f"/invoices/{invoice_id}")

        assert "Đã ghi nhận" in review.text
        assert "2 đ" in review.text
        assert "Tổng dòng hàng khác tổng hóa đơn" not in review.text


def test_total_mismatch_and_duplicate_warnings_do_not_block_commit(app_factory):
    with signed_in(app_factory) as (_app, client):
        supplier_id, product_id = create_catalog(client)
        for invoice_id, total in ((upload(client), "90"), (upload(client), "500")):
            client.post(
                f"/invoices/{invoice_id}",
                data={
                    "action": "commit", "supplier_id": str(supplier_id),
                    "supplier_text": "Nhà cung cấp A", "number": "DUP-1",
                    "invoice_date": "2026-12-10", "printed_total": total, "note": "",
                    **line_form(product_id, quantity="1", price="100", amount="100"),
                },
                follow_redirects=False,
            )
        final_id = invoice_id
        review = client.get(f"/invoices/{final_id}")

        assert "Đã ghi nhận" in review.text
        assert "Tổng dòng hàng khác tổng hóa đơn" in review.text
        assert f'href="/invoices/' in review.text
        assert "Trùng số hóa đơn" in review.text


@pytest.mark.parametrize("extraction_status", ["done", "failed", "skipped"])
def test_committed_invoice_hides_draft_extraction_controls_until_reopened(app_factory, extraction_status):
    from app.extractor import ExtractionError

    error_message = "Không thể kết nối dịch vụ trích xuất."
    extractor = FakeExtractor(
        ExtractionError(error_message) if extraction_status == "failed" else None
    )
    with signed_in(app_factory, extractor) as (_app, client):
        supplier_id, product_id = create_catalog(client)
        uploaded = client.post(
            "/upload",
            data={"send_to_ai": "false" if extraction_status == "skipped" else "true"},
            files={"file": ("invoice.jpg", image_bytes(), "image/jpeg")},
            follow_redirects=False,
        )
        invoice_url = uploaded.headers["location"]
        committed = client.post(
            invoice_url,
            data={
                "action": "commit", "supplier_id": str(supplier_id),
                "supplier_text": "Nhà cung cấp A", "number": "STATUS-1",
                "invoice_date": "2026-12-10", "printed_total": "100", "note": "",
                **line_form(product_id, quantity="1", price="100", amount="100"),
            },
            follow_redirects=False,
        )
        assert committed.status_code == 303
        page = client.get(invoice_url)
        assert page.status_code == 200
        assert "Đã ghi nhận. Mở lại để chỉnh sửa thông tin hóa đơn." in page.text
        assert f'action="{invoice_url}/reopen"' in page.text
        assert ">Mở lại để chỉnh sửa</button>" in page.text
        assert 'class="committed-lines"' in page.text
        assert 'id="review-form"' not in page.text
        for draft_text in (
            "Kiểm tra thông tin trước khi ghi nhận.", "Trích xuất thất bại.",
            "Nhập thông tin hóa đơn.", "Trích xuất lại", "confirm_overwrite",
            "Trích xuất lại có thể ghi đè", error_message,
        ):
            assert draft_text not in page.text
        assert f'action="{invoice_url}/extract"' not in page.text

        rejected = client.post(
            f"{invoice_url}/extract", data={"confirm_overwrite": "true"}, follow_redirects=False,
        )
        assert rejected.status_code == 409
        assert rejected.json()["detail"] == "Chỉ có thể trích xuất lại nháp."
        assert client.get(f"{invoice_url}/status").json()["status"] == extraction_status

        reopened = client.post(f"{invoice_url}/reopen", follow_redirects=False)
        assert reopened.status_code == 303
        draft = client.get(invoice_url)
        assert 'id="review-form"' in draft.text
        assert 'name="action" value="commit"' in draft.text
        assert f'action="{invoice_url}/reopen"' not in draft.text
        if extraction_status in {"done", "failed"}:
            assert f'action="{invoice_url}/extract"' in draft.text
            assert 'name="confirm_overwrite"' in draft.text
            assert "Trích xuất lại có thể ghi đè" in draft.text
            if extraction_status == "done":
                assert "Kiểm tra thông tin trước khi ghi nhận." in draft.text
            else:
                assert "Trích xuất thất bại." in draft.text
                assert error_message in draft.text
        else:
            assert "Đã tắt trích xuất AI. Nhập thông tin hóa đơn." in draft.text
            assert f'action="{invoice_url}/extract"' not in draft.text


def test_reopen_returns_committed_invoice_to_draft(app_factory):
    with signed_in(app_factory) as (_app, client):
        supplier_id, product_id = create_catalog(client)
        invoice_id = upload(client)
        client.post(
            f"/invoices/{invoice_id}",
            data={
                "action": "commit", "supplier_id": str(supplier_id),
                "supplier_text": "Nhà cung cấp A", "number": "REOPEN-1",
                "invoice_date": "2026-12-10", "printed_total": "100", "note": "",
                **line_form(product_id, quantity="1", price="100", amount="100"),
            },
            follow_redirects=False,
        )

        reopened = client.post(f"/invoices/{invoice_id}/reopen", follow_redirects=False)
        review = client.get(f"/invoices/{invoice_id}")
        home = client.get("/")

        assert reopened.status_code == 303
        assert reopened.headers["location"] == f"/invoices/{invoice_id}"
        assert "Rà soát hóa đơn" in review.text
        assert "Nháp" in review.text
        assert 'name="action" value="commit"' in review.text
        assert "Chưa có hóa đơn đã ghi nhận." in home.text
        assert f'href="/invoices/{invoice_id}"' in home.text


def test_delete_removes_draft_and_committed_invoice_images(app_factory):
    with signed_in(app_factory) as (_app, client):
        supplier_id, product_id = create_catalog(client)
        draft_id = upload(client)
        committed_id = upload(client)
        client.post(
            f"/invoices/{committed_id}",
            data={
                "action": "commit", "supplier_id": str(supplier_id),
                "supplier_text": "Nhà cung cấp A", "number": "DELETE-1",
                "invoice_date": "2026-12-10", "printed_total": "100", "note": "",
                **line_form(product_id, quantity="1", price="100", amount="100"),
            },
            follow_redirects=False,
        )

        for invoice_id in (draft_id, committed_id):
            deleted = client.post(f"/invoices/{invoice_id}/delete", follow_redirects=False)
            assert deleted.status_code == 303
            assert deleted.headers["location"] == "/"
            assert client.get(f"/invoices/{invoice_id}").status_code == 404
            assert client.get(f"/invoices/{invoice_id}/image").status_code == 404
            assert client.get(f"/invoices/{invoice_id}/original").status_code == 404
        assert "invoice.jpg" not in client.get("/").text


def test_reopen_and_delete_require_signed_in_owner(app_factory):
    with signed_in(app_factory) as (_app, client):
        supplier_id, product_id = create_catalog(client)
        invoice_id = upload(client)
        client.post(
            f"/invoices/{invoice_id}",
            data={
                "action": "commit", "supplier_id": str(supplier_id),
                "supplier_text": "Nhà cung cấp A", "number": "AUTH-1",
                "invoice_date": "2026-12-10", "printed_total": "100", "note": "",
                **line_form(product_id, quantity="1", price="100", amount="100"),
            },
            follow_redirects=False,
        )
        client.post("/logout")

        reopen = client.post(f"/invoices/{invoice_id}/reopen", follow_redirects=False)
        delete = client.post(f"/invoices/{invoice_id}/delete", follow_redirects=False)

        assert reopen.status_code == delete.status_code == 303
        assert reopen.headers["location"] == delete.headers["location"] == "/login"
        client.post("/login", data={"password": "correct horse battery staple"})
        assert "Hóa đơn · Đã ghi nhận" in client.get(f"/invoices/{invoice_id}").text
