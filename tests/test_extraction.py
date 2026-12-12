import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from io import BytesIO
from threading import Event

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.database import connect_database
from app.extractor import ExtractionError
from app.invoices import create_draft, run_extraction, start_extraction
from app.main import create_app


class FakeExtractor:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def extract(self, jpeg_bytes):
        self.calls.append(jpeg_bytes)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


@contextmanager
def authenticated_client(app_factory, extractor, **overrides):
    app = app_factory(extractor=extractor, **overrides)
    with TestClient(app) as client:
        response = client.post(
            "/login", data={"password": "correct horse battery staple"}, follow_redirects=False
        )
        assert response.status_code == 303
        yield app, client


def make_image():
    output = BytesIO()
    Image.new("RGB", (32, 24), "white").save(output, format="JPEG")
    return output.getvalue()


def extracted_values():
    return {
        "supplier_name": "Nhà cung cấp A",
        "invoice_number": "HD-123",
        "invoice_date": "2026-12-10",
        "total": 125000,
        "lines": [
            {
                "name": "Mì gói",
                "unit": "thùng",
                "quantity": "2",
                "unit_price": 62500,
                "amount": 125000,
            }
        ],
    }


@pytest.mark.parametrize("terminal_status", ["done", "failed"])
def test_draft_edits_wait_for_extraction(app_factory, terminal_status):
    started, release = Event(), Event()

    class DelayedExtractor:
        def extract(self, _jpeg_bytes):
            started.set()
            if not release.wait(timeout=10):
                raise RuntimeError("Test timed out waiting for draft submissions")
            if terminal_status == "failed":
                raise ExtractionError("Không đọc được ảnh.")
            return extracted_values(), "raw"

    extractor = DelayedExtractor()
    with authenticated_client(app_factory, extractor) as (app, client):
        settings = app.state.settings
        image = make_image()
        invoice_id = create_draft(settings, original=image, original_name="test.jpg",
                                  mime_type="image/jpeg", display_jpeg=image, ai_jpeg=image,
                                  send_to_ai=True)
        url = f"/invoices/{invoice_id}"
        values = {"number": "OWNER-1", "line_printed_name": "Dòng thủ công"}

        def snapshot():
            with closing(connect_database(settings.data_dir)) as connection:
                header = connection.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
                lines = connection.execute("SELECT * FROM invoice_lines WHERE invoice_id = ?", (invoice_id,)).fetchall()
                return tuple(header), [tuple(line) for line in lines]

        def assert_locked(state, message):
            before = snapshot()
            assert client.get(f"{url}/status").json()["status"] == state
            for action in ("save", "commit"):
                response = client.post(url, data={**values, "action": action}, follow_redirects=False)
                assert response.status_code == 409
                assert snapshot() == before
            review = client.get(url).text
            assert message in review
            assert 'id="review-form"' not in review
            assert "window.location.reload()" in review

        assert_locked("pending", "Đang chờ trích xuất")
        assert start_extraction(settings, invoice_id)
        with ThreadPoolExecutor(max_workers=1) as pool:
            extraction = pool.submit(run_extraction, settings, extractor, invoice_id)
            try:
                assert started.wait(timeout=10)
                assert_locked("running", "Đang trích xuất")
            finally:
                release.set()
            extraction.result(timeout=10)

        review = client.get(url).text
        assert 'id="review-form"' in review
        assert ("HD-123" if terminal_status == "done" else "Không đọc được ảnh.") in review
        assert client.post(url, data={**values, "action": "save"}, follow_redirects=False).status_code == 303
        assert client.get(f"{url}/status").json()["status"] == terminal_status
        refreshed = client.get(url).text
        assert "OWNER-1" in refreshed and "Dòng thủ công" in refreshed
        assert "window.location.reload()" not in refreshed


@pytest.mark.parametrize("action", ["save", "commit"])
def test_extraction_started_after_review_check_blocks_write(app_factory, monkeypatch, action):
    import app.main as main

    extractor = FakeExtractor([(extracted_values(), "raw")])
    with authenticated_client(app_factory, extractor) as (app, client):
        uploaded = client.post(
            "/upload", files={"file": ("invoice.jpg", make_image(), "image/jpeg")},
            follow_redirects=False,
        )
        url = uploaded.headers["location"]
        invoice_id = url.rsplit("/", 1)[-1]
        parse_form = main.parse_review_form

        def parse_during_retry(form):
            assert start_extraction(app.state.settings, invoice_id, retry=True, confirm_overwrite=True)
            return parse_form(form)

        monkeypatch.setattr(main, "parse_review_form", parse_during_retry)
        response = client.post(url, data={"action": action, "number": "STALE"}, follow_redirects=False)
        assert response.status_code == 409
        with closing(connect_database(app.state.settings.data_dir)) as connection:
            invoice = connection.execute(
                "SELECT number, status, extraction_status FROM invoices WHERE id = ?", (invoice_id,)
            ).fetchone()
            lines = connection.execute(
                "SELECT printed_name FROM invoice_lines WHERE invoice_id = ?", (invoice_id,)
            ).fetchall()
        assert tuple(invoice) == ("HD-123", "draft", "running")
        assert [line["printed_name"] for line in lines] == ["Mì gói"]


def test_upload_runs_fake_extractor_prefills_review_and_exposes_poll_status(app_factory):
    extractor = FakeExtractor([(extracted_values(), "secret raw response")])
    with authenticated_client(app_factory, extractor) as (_app, client):
        response = client.post(
            "/upload", files={"file": ("invoice.jpg", make_image(), "image/jpeg")},
            follow_redirects=False,
        )
        invoice_url = response.headers["location"]
        invoice_id = invoice_url.rsplit("/", 1)[-1]

        status = client.get(f"/invoices/{invoice_id}/status")
        review = client.get(invoice_url)

        assert status.json() == {"status": "done", "error": None}
        assert "Nhà cung cấp A" in review.text
        assert "HD-123" in review.text
        assert "Mì gói" in review.text
        assert "provider raw text" not in review.text
        assert "secret raw response" not in review.text
        assert len(extractor.calls) == 1


def test_failed_extraction_is_visible_and_retryable(app_factory):
    from app.extractor import ExtractionError

    extractor = FakeExtractor([
        ExtractionError("Không thể kết nối dịch vụ trích xuất."),
        (extracted_values(), "raw"),
    ])
    with authenticated_client(app_factory, extractor) as (_app, client):
        response = client.post(
            "/upload", files={"file": ("invoice.jpg", make_image(), "image/jpeg")},
            follow_redirects=False,
        )
        invoice_url = response.headers["location"]
        invoice_id = invoice_url.rsplit("/", 1)[-1]
        failed = client.get(invoice_url)
        assert "Không thể kết nối dịch vụ trích xuất." in failed.text
        assert "Trích xuất lại" in failed.text

        retried = client.post(f"/invoices/{invoice_id}/extract", follow_redirects=False)

        assert retried.status_code == 303
        assert client.get(f"/invoices/{invoice_id}/status").json()["status"] == "done"
        assert len(extractor.calls) == 2



@pytest.mark.parametrize("saved_values", [
    {"supplier_text": "Nhà cung cấp nhập tay"},
    {"number": "MANUAL-18"},
    {"invoice_date": "2026-12-09"},
    {"printed_total": "0"},
    {"note": "Ghi chú nhập tay"},
    {"line_printed_name": "Hàng nhập tay"},
    {"line_printed_unit": "kg"},
    {"line_product_text": "Sản phẩm nhập tay"},
    {"line_quantity": "2.5"},
    {"line_unit_price": "0"},
    {"line_amount": "0"},
])
def test_failed_first_extraction_requires_confirmation_for_saved_values(app_factory, saved_values):
    from app.extractor import ExtractionError

    extractor = FakeExtractor([ExtractionError("Lỗi trích xuất."), (extracted_values(), "raw")])
    with authenticated_client(app_factory, extractor) as (_app, client):
        uploaded = client.post(
            "/upload", files={"file": ("invoice.jpg", make_image(), "image/jpeg")},
            follow_redirects=False,
        )
        invoice_url = uploaded.headers["location"]
        saved = client.post(invoice_url, data={"action": "save", **saved_values}, follow_redirects=False)
        assert saved.status_code == 303
        before = client.get(invoice_url).text
        assert 'name="confirm_overwrite"' in before
        assert "Trích xuất lại có thể ghi đè thông tin hiện tại" in before
        assert "Tôi xác nhận trích xuất lại có thể ghi đè thông tin đã sửa." in before
        for field, value in saved_values.items():
            assert (value if field == "note" else f'value="{value}"') in before

        rejected = client.post(f"{invoice_url}/extract", follow_redirects=False)

        assert rejected.status_code == 409
        assert "Cần xác nhận" in rejected.json()["detail"]
        assert client.get(invoice_url).text == before
        assert client.get(f"{invoice_url}/status").json()["status"] == "failed"
        assert len(extractor.calls) == 1


def test_confirmed_retry_replaces_saved_manual_header_and_lines(app_factory):
    from app.extractor import ExtractionError

    extractor = FakeExtractor([ExtractionError("Lỗi trích xuất."), (extracted_values(), "raw")])
    with authenticated_client(app_factory, extractor) as (_app, client):
        uploaded = client.post(
            "/upload", files={"file": ("invoice.jpg", make_image(), "image/jpeg")},
            follow_redirects=False,
        )
        invoice_url = uploaded.headers["location"]
        saved = client.post(invoice_url, data={
            "action": "save", "supplier_text": "Nhà cung cấp nhập tay", "number": "MANUAL-18",
            "invoice_date": "2026-12-09", "printed_total": "900",
            "line_printed_name": "Hàng nhập tay", "line_printed_unit": "kg",
            "line_quantity": "3", "line_unit_price": "300", "line_amount": "900",
        }, follow_redirects=False)
        assert saved.status_code == 303

        accepted = client.post(
            f"{invoice_url}/extract", data={"confirm_overwrite": "true"}, follow_redirects=False,
        )
        review = client.get(invoice_url)

        assert accepted.status_code == 303
        assert client.get(f"{invoice_url}/status").json()["status"] == "done"
        assert len(extractor.calls) == 2
        for value in ("Nhà cung cấp A", "HD-123", "2026-12-10", "125000", "Mì gói", "thùng", "62500"):
            assert f'value="{value}"' in review.text
        assert "Nhà cung cấp nhập tay" not in review.text
        assert "MANUAL-18" not in review.text
        assert "Hàng nhập tay" not in review.text


def test_failed_empty_saved_draft_retries_without_confirmation(app_factory):
    from app.extractor import ExtractionError

    extractor = FakeExtractor([ExtractionError("Lỗi trích xuất."), (extracted_values(), "raw")])
    with authenticated_client(app_factory, extractor) as (_app, client):
        uploaded = client.post(
            "/upload", files={"file": ("invoice.jpg", make_image(), "image/jpeg")},
            follow_redirects=False,
        )
        invoice_url = uploaded.headers["location"]
        assert client.post(invoice_url, data={
            "action": "save", "supplier_text": "   ", "line_printed_name": "",
            "line_printed_unit": "", "line_quantity": "", "line_unit_price": "", "line_amount": "",
        }, follow_redirects=False).status_code == 303
        assert 'name="confirm_overwrite"' not in client.get(invoice_url).text
        assert client.post(f"{invoice_url}/extract", follow_redirects=False).status_code == 303
        assert len(extractor.calls) == 2

def test_ai_opt_out_does_not_call_extractor(app_factory):
    extractor = FakeExtractor([])
    with authenticated_client(app_factory, extractor) as (_app, client):
        response = client.post(
            "/upload",
            data={"send_to_ai": "false"},
            files={"file": ("invoice.jpg", make_image(), "image/jpeg")},
            follow_redirects=False,
        )
        invoice_id = response.headers["location"].rsplit("/", 1)[-1]

        assert client.get(f"/invoices/{invoice_id}/status").json()["status"] == "skipped"
        assert 'id="review-form"' in client.get(f"/invoices/{invoice_id}").text
        assert extractor.calls == []


def test_matching_supplier_and_supplier_scoped_product_alias_prefill(app_factory):
    extractor = FakeExtractor([(extracted_values(), "raw")])
    with authenticated_client(app_factory, extractor) as (app, client):
        connection = connect_database(app.state.settings.data_dir)
        try:
            connection.execute(
                "INSERT INTO suppliers(name, name_key, created_at) VALUES (?, ?, ?)",
                ("Nhà cung cấp A", "nhà cung cấp a", "2026-12-10T00:00:00+00:00"),
            )
            connection.execute(
                "INSERT INTO products(name, unit, name_key, created_at) VALUES (?, ?, ?, ?)",
                ("Mì Gói 3 Miền", "thùng", "mì gói 3 miền thùng", "2026-12-10T00:00:00+00:00"),
            )
            connection.execute(
                """INSERT INTO product_aliases(supplier_id, printed_key, product_id)
                   SELECT suppliers.id, ?, products.id FROM suppliers, products""",
                ("mì gói",),
            )
            connection.commit()
        finally:
            connection.close()

        response = client.post(
            "/upload", files={"file": ("invoice.jpg", make_image(), "image/jpeg")},
            follow_redirects=False,
        )
        review = client.get(response.headers["location"])

        assert "Khớp nhà cung cấp đã có" in review.text
        assert "Sản phẩm gợi ý: Mì Gói 3 Miền" in review.text


def test_retry_after_success_requires_explicit_overwrite_confirmation(app_factory):
    extractor = FakeExtractor([
        (extracted_values(), "raw one"),
        (extracted_values(), "raw two"),
    ])
    with authenticated_client(app_factory, extractor) as (_app, client):
        response = client.post(
            "/upload", files={"file": ("invoice.jpg", make_image(), "image/jpeg")},
            follow_redirects=False,
        )
        invoice_id = response.headers["location"].rsplit("/", 1)[-1]

        rejected = client.post(f"/invoices/{invoice_id}/extract", follow_redirects=False)
        accepted = client.post(
            f"/invoices/{invoice_id}/extract",
            data={"confirm_overwrite": "true"},
            follow_redirects=False,
        )

        assert rejected.status_code == 409
        assert accepted.status_code == 303
        assert len(extractor.calls) == 2


@pytest.mark.parametrize("interrupted_status", ("pending", "running"))
def test_startup_marks_interrupted_extraction_failed_and_retryable(app_factory, interrupted_status):
    extractor = FakeExtractor([])
    with authenticated_client(app_factory, extractor) as (app, client):
        response = client.post(
            "/upload",
            data={"send_to_ai": "false"},
            files={"file": ("invoice.jpg", make_image(), "image/jpeg")},
            follow_redirects=False,
        )
        invoice_id = response.headers["location"].rsplit("/", 1)[-1]
        connection = connect_database(app.state.settings.data_dir)
        try:
            connection.execute(
                "UPDATE invoices SET extraction_status = ? WHERE id = ?",
                (interrupted_status, invoice_id),
            )
            connection.commit()
        finally:
            connection.close()
        settings = app.state.settings

    restarted = create_app(settings, extractor=extractor)
    with TestClient(restarted) as client:
        client.post("/login", data={"password": "correct horse battery staple"})
        status = client.get(f"/invoices/{invoice_id}/status")
        review = client.get(f"/invoices/{invoice_id}")

        assert status.json()["status"] == "failed"
        assert "Bị gián đoạn" in status.json()["error"]
        assert "Trích xuất lại" in review.text


def test_deepseek_adapter_sends_image_json_mode_and_normalizes_bad_fields():
    from app.extractor import DeepSeekExtractor

    class Completion:
        def create(self, **kwargs):
            self.kwargs = kwargs
            return type("Response", (), {
                "choices": [type("Choice", (), {
                    "message": type("Message", (), {
                        "content": json.dumps({
                            "supplier_name": 17,
                            "invoice_number": " X-1 ",
                            "invoice_date": "not a date",
                            "total": "unknown",
                            "lines": [
                                {"name": "Gạo", "unit": 8, "quantity": "1,5", "unit_price": "bad", "amount": 0},
                                {"name": None, "amount": None},
                            ],
                        })
                    })
                })]
            })()

    raw_response = json.dumps({
        "supplier_name": 17,
        "invoice_number": " X-1 ",
        "invoice_date": "not a date",
        "total": "unknown",
        "lines": [
            {"name": "Gạo", "unit": 8, "quantity": "1,5", "unit_price": "bad", "amount": 0},
            {"name": None, "amount": None},
        ],
    })
    completion = Completion()
    client = type("Client", (), {
        "chat": type("Chat", (), {
            "completions": completion
        })()
    })()
    extractor = DeepSeekExtractor("test-key", "https://example.test", "test-model", client=client)

    result, raw_text = extractor.extract(b"jpeg bytes")

    assert result.supplier_name is None
    assert result.invoice_number == "X-1"
    assert result.invoice_date is None
    assert result.total is None
    assert len(result.lines) == 1
    assert result.lines[0].name == "Gạo"
    assert result.lines[0].unit is None
    assert result.lines[0].quantity == "1.5"
    assert result.lines[0].unit_price is None
    assert raw_text == raw_response
    assert completion.kwargs["model"] == "test-model"
    assert completion.kwargs["response_format"] == {"type": "json_object"}
    assert completion.kwargs["temperature"] == 0
    assert completion.kwargs["messages"][1]["content"][1]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )


def test_deepseek_adapter_configures_one_retry_and_120_second_timeout(monkeypatch):
    import app.extractor as extractor_module

    created = {}

    class Completion:
        def create(self, **_kwargs):
            return type("Response", (), {
                "choices": [type("Choice", (), {
                    "message": type("Message", (), {"content": '{"lines": []}'})()
                })()]
            })()

    class FakeClient:
        def __init__(self, **kwargs):
            created.update(kwargs)
            self.chat = type("Chat", (), {
                "completions": type("Completions", (), {"create": Completion().create})()
            })()

    monkeypatch.setattr(extractor_module, "OpenAI", FakeClient)
    extractor_module.DeepSeekExtractor(
        "test-key", "https://example.test/v1", "test-model"
    ).extract(b"image")

    assert created["api_key"] == "test-key"
    assert created["base_url"] == "https://example.test/v1"
    assert created["timeout"] == 120
    assert created["max_retries"] == 1


def test_malformed_provider_json_becomes_retryable_extraction_failure(app_factory):
    from app.extractor import DeepSeekExtractor, ExtractionError

    class Completion:
        def create(self, **_kwargs):
            return type("Response", (), {
                "choices": [type("Choice", (), {
                    "message": type("Message", (), {"content": "not json"})()
                })()]
            })()

    client = type("Client", (), {
        "chat": type("Chat", (), {"completions": type("Completions", (), {"create": Completion().create})()})()
    })()
    extractor = DeepSeekExtractor("test-key", "https://example.test", "test-model", client=client)

    try:
        extractor.extract(b"jpeg bytes")
    except ExtractionError as error:
        assert "không hợp lệ" in str(error).lower()
    else:
        raise AssertionError("malformed provider JSON must fail extraction")
