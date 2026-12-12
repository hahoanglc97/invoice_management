from io import BytesIO
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pillow_heif import register_heif_opener

from app.main import create_app

register_heif_opener(decode_threads=1, thumbnails=False, depth_images=False, aux_images=False)


def make_image(image_format="JPEG", size=(320, 240), orientation=None):
    image = Image.new("RGB", size, "white")
    output = BytesIO()
    options = {"quality": 90} if image_format in {"JPEG", "HEIF"} else {}
    if orientation is not None:
        exif = Image.Exif()
        exif[274] = orientation
        options["exif"] = exif
    image.save(output, format=image_format, **options)
    return output.getvalue()


def make_multi_image_heif():
    first = Image.new("RGB", (32, 24), "white")
    second = Image.new("RGB", (24, 32), "black")
    output = BytesIO()
    first.save(output, format="HEIF", save_all=True, append_images=[second])
    return output.getvalue()


@contextmanager
def authenticated_client(app_factory, **overrides):
    app = app_factory(**overrides)
    with TestClient(app) as client:
        response = client.post(
            "/login", data={"password": "correct horse battery staple"}, follow_redirects=False
        )
        assert response.status_code == 303
        yield app, client


def test_upload_guidance_uses_configured_limit_on_initial_and_error_pages(app_factory):
    with authenticated_client(app_factory, max_upload_mb=7) as (_app, client):
        initial = client.get("/upload")
        missing = client.post("/upload")
        invalid = client.post(
            "/upload", files={"file": ("fake.jpg", b"not an image", "image/jpeg")}
        )

        assert [response.status_code for response in (initial, missing, invalid)] == [200, 400, 400]
        for response in (initial, missing, invalid):
            assert "Chấp nhận ảnh JPEG, PNG, HEIC và HEIF. Tối đa 7 MB mỗi ảnh." in response.text
            assert 'aria-describedby="photo-guidance"' in response.text
            assert 'name="send_to_ai" value="true" checked' in response.text
            assert "Gửi ảnh cho DeepSeek để trích xuất" in response.text
            assert "Tắt AI sẽ mở bản nháp để bạn nhập thông tin hóa đơn thủ công." in response.text


@pytest.mark.parametrize(
    ("image_format", "mime_type"),
    (("JPEG", "image/jpeg"), ("PNG", "image/png"), ("HEIF", "image/heic")),
)
def test_upload_accepts_decoded_jpeg_png_and_heif(app_factory, image_format, mime_type):
    original = make_image(image_format)
    with authenticated_client(app_factory) as (app, client):
        response = client.post(
            "/upload",
            files={"file": ("misleading.bin", original, "application/octet-stream")},
            follow_redirects=False,
        )

        assert response.status_code == 303
        invoice_url = response.headers["location"]
        invoice_id = invoice_url.rsplit("/", 1)[-1]
        review = client.get(invoice_url)
        assert review.status_code == 200
        assert "Nháp" in review.text
        assert "Trích xuất thất bại" in review.text
        assert "Chưa cấu hình khóa API DeepSeek." in review.text
        assert f"/invoices/{invoice_id}/image" in review.text

        original_response = client.get(f"/invoices/{invoice_id}/original")
        assert original_response.content == original
        assert original_response.headers["content-type"] == mime_type
        display = client.get(f"/invoices/{invoice_id}/image")
        assert display.headers["content-type"] == "image/jpeg"
        with Image.open(BytesIO(display.content)) as rendered:
            assert max(rendered.size) <= 3000


def test_upload_keeps_exif_orientation_in_display_jpeg(app_factory):
    original = make_image("JPEG", (120, 80), orientation=6)
    with authenticated_client(app_factory) as (_app, client):
        response = client.post(
            "/upload", files={"file": ("invoice.jpg", original, "image/jpeg")}, follow_redirects=False
        )
        invoice_id = response.headers["location"].rsplit("/", 1)[-1]
        image_response = client.get(f"/invoices/{invoice_id}/image")
        with Image.open(BytesIO(image_response.content)) as display:
            assert display.size == (80, 120)


def test_upload_serves_bounded_display_jpeg(app_factory):
    original = make_image("JPEG", (4001, 2000))
    with authenticated_client(app_factory) as (_app, client):
        response = client.post(
            "/upload", files={"file": ("wide.jpg", original, "image/jpeg")}, follow_redirects=False
        )
        invoice_id = response.headers["location"].rsplit("/", 1)[-1]
        image_response = client.get(f"/invoices/{invoice_id}/image")

        assert image_response.status_code == 200
        with Image.open(BytesIO(image_response.content)) as display:
            assert display.format == "JPEG"
            assert max(display.size) == 3000


def test_upload_defaults_to_ai_and_can_create_empty_draft_without_ai(app_factory):
    original = make_image("PNG")
    with authenticated_client(app_factory) as (_app, client):
        default = client.post(
            "/upload", files={"file": ("default.png", original, "image/png")}, follow_redirects=False
        )
        skipped = client.post(
            "/upload",
            data={"send_to_ai": "false"},
            files={"file": ("manual.png", original, "image/png")},
            follow_redirects=False,
        )

        assert default.status_code == skipped.status_code == 303
        assert "Trích xuất thất bại" in client.get(default.headers["location"]).text
        assert "Chưa cấu hình khóa API DeepSeek." in client.get(default.headers["location"]).text
        skipped_review = client.get(skipped.headers["location"])
        assert "Đã tắt trích xuất AI" in skipped_review.text
        assert "Chưa có dòng hàng" in skipped_review.text


def test_invoice_list_shows_new_drafts_first(app_factory):
    image = make_image("JPEG")
    with authenticated_client(app_factory) as (_app, client):
        for name in ("old-photo.jpg", "new-photo.jpg"):
            assert client.post(
                "/upload",
                files={"file": (name, image, "image/jpeg")},
                follow_redirects=False,
            ).status_code == 303
        listing = client.get("/")

        assert listing.status_code == 200
        assert listing.text.index("new-photo.jpg") < listing.text.index("old-photo.jpg")
        assert "Trích xuất thất bại" in listing.text
        assert ">pending<" not in listing.text


def test_invalid_image_and_oversized_upload_show_vietnamese_errors(app_factory):
    with authenticated_client(app_factory, max_upload_mb=1) as (_app, client):
        invalid = client.post(
            "/upload",
            files={"file": ("fake.jpg", b"not an image", "image/jpeg")},
        )
        oversized = client.post(
            "/upload",
            files={"file": ("large.jpg", b"x" * (1024 * 1024 + 1), "image/jpeg")},
        )

        assert invalid.status_code == 400
        assert "không phải ảnh" in invalid.text
        assert oversized.status_code == 413
        assert "vượt quá giới hạn 1 MB" in oversized.text


def test_upload_rejects_images_above_pixel_limit(app_factory):
    with authenticated_client(app_factory) as (_app, client):
        oversized = bytearray(make_image("JPEG"))
        start = oversized.index(b"\xff\xc0")
        oversized[start + 5 : start + 7] = (7000).to_bytes(2, "big")
        oversized[start + 7 : start + 9] = (10000).to_bytes(2, "big")

        response = client.post(
            "/upload",
            files={"file": ("huge.jpg", bytes(oversized), "image/jpeg")},
        )

        assert response.status_code == 400
        assert "độ phân giải quá lớn" in response.text


def test_upload_rejects_multi_image_heif(app_factory):
    with authenticated_client(app_factory) as (_app, client):
        response = client.post(
            "/upload",
            files={"file": ("two-invoices.heic", make_multi_image_heif(), "image/heic")},
        )

        assert response.status_code == 400
        assert "Chỉ hỗ trợ ảnh HEIC/HEIF đơn" in response.text


def test_upload_and_image_routes_require_sign_in(app_factory):
    app = app_factory()
    with TestClient(app) as client:
        assert client.get("/upload", follow_redirects=False).status_code == 303
        assert client.get("/", follow_redirects=False).status_code == 303
        assert client.get("/invoices/missing", follow_redirects=False).status_code == 303
        assert client.get("/invoices/missing/status", follow_redirects=False).status_code == 303
        assert client.get("/invoices/missing/image", follow_redirects=False).status_code == 303
        assert client.get("/invoices/missing/original", follow_redirects=False).status_code == 303
        assert client.get("/static/app.css").status_code == 200
        assert client.post(
            "/upload", files={"file": ("invoice.jpg", make_image(), "image/jpeg")},
            follow_redirects=False,
        ).status_code == 303


