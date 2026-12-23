"""Exercise a raster conversion and the isolated HEIF decoder offline."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

from i_love_open_converter.heic_ops import convert_heic_to_image
from i_love_open_converter.image_ops import process_image

HEIC_FIXTURE = Path(os.getenv("CONVERSION_SMOKE_HEIC_FIXTURE", "/app/smoke-fixtures/example.heic"))

with tempfile.TemporaryDirectory(prefix="image-profile-smoke-") as temporary:
    root = Path(temporary)
    source = root / "source.png"
    raster_output = root / "converted.jpg"
    image = Image.new("RGB", (32, 24), "white")
    ImageDraw.Draw(image).rectangle((4, 4, 27, 19), fill=(30, 90, 170))
    image.save(source)

    content_type, size = process_image(source, raster_output, "image.convert", {"format": "JPEG"})
    with Image.open(raster_output) as result:
        if content_type != "image/jpeg" or size <= 0 or result.format != "JPEG":
            raise RuntimeError("Raster conversion did not produce a valid JPEG")
    print("IMAGE_PROFILE_SMOKE_OK: raster image converted to JPEG")

    heic_output = root / "heic.jpg"
    convert_heic_to_image(HEIC_FIXTURE, heic_output, "JPEG")
    with Image.open(heic_output) as result:
        if result.format != "JPEG" or result.width <= 0 or result.height <= 0:
            raise RuntimeError("HEIF conversion did not produce a valid JPEG")
    print("IMAGE_PROFILE_SMOKE_OK: HEIF fixture decoded by the packaged libheif")
