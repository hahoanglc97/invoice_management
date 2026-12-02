from pillow_heif import register_heif_opener

HEIC_MIME = "image/heic"
IMAGE_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp", "HEIF": HEIC_MIME}

register_heif_opener(decode_threads=1, thumbnails=False, depth_images=False, aux_images=False)
