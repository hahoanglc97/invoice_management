import warnings
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

MAX_IMAGE_PIXELS = 60_000_000
MAX_DISPLAY_EDGE = 3000
MAX_AI_EDGE = 2000

_IMAGE_MIME_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "HEIF": "image/heic",
    "HEIC": "image/heic",
}
_DECODER_FORMATS = ("JPEG", "PNG", "HEIF")
register_heif_opener(decode_threads=1, thumbnails=False, depth_images=False, aux_images=False)


class InvalidInvoiceImage(ValueError):
    """Raised when uploaded bytes do not contain one supported invoice image."""


class InvoiceImageTooLarge(ValueError):
    """Raised when an image exceeds the supported pixel limit."""


def render_invoice_images(original: bytes) -> tuple[bytes, bytes, str]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(original), formats=_DECODER_FORMATS) as source:
                image_format = source.format
                if image_format not in _IMAGE_MIME_TYPES:
                    raise InvalidInvoiceImage
                width, height = source.size
                if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                    raise InvoiceImageTooLarge
                if image_format in {"HEIF", "HEIC"} and getattr(source, "n_frames", 1) != 1:
                    raise InvalidInvoiceImage("Chỉ hỗ trợ ảnh HEIC/HEIF đơn.")
                source.load()
                oriented = ImageOps.exif_transpose(source)
                rgb = _to_rgb(oriented)
                display = _encode_jpeg(rgb, MAX_DISPLAY_EDGE)
                ai = _encode_jpeg(rgb, MAX_AI_EDGE)
                return display, ai, _IMAGE_MIME_TYPES[image_format]
    except InvoiceImageTooLarge:
        raise
    except InvalidInvoiceImage:
        raise
    except (Image.DecompressionBombWarning, Image.DecompressionBombError):
        raise InvoiceImageTooLarge from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise InvalidInvoiceImage from None


def _to_rgb(image: Image.Image) -> Image.Image:
    if image.mode in {"RGBA", "LA"} or "transparency" in image.info:
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return image.convert("RGB")


def _encode_jpeg(image: Image.Image, max_edge: int) -> bytes:
    rendered = image.copy()
    rendered.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    output = BytesIO()
    rendered.save(output, format="JPEG", quality=88, optimize=True)
    return output.getvalue()
