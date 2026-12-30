from __future__ import annotations

import json
import sqlite3
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from i_love_open_converter import conversion_dispatch, image_ops, worker
from i_love_open_converter.main import create_app
from i_love_open_converter.worker import process_one_job

from .type_helpers import gray_extrema, read_pixel


def _image_bytes(format_name, size, color):
    buffer = BytesIO()
    Image.new("RGBA" if format_name == "PNG" else "RGB", size, color).save(
        buffer, format=format_name
    )
    return buffer.getvalue()


def _submit(client, sources, options, overlay=None):
    files = [("files", (name, content, mime)) for name, content, mime in sources]
    if overlay:
        files.append(("watermark_image", overlay))
    return client.post(
        "/api/jobs",
        data={"operation": "image.watermark", "options": json.dumps(options)},
        files=files,
    )


def test_text_watermark_is_applied_at_selected_position_and_opacity(settings):
    source = _image_bytes("PNG", (120, 80), "blue")
    with TestClient(create_app(settings)) as client:
        response = _submit(
            client,
            [("photo.png", source, "image/png")],
            {
                "kind": "text",
                "text": "SAMPLE",
                "position": "bottom_right",
                "opacity": 100,
                "format": "PNG",
            },
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        download = client.get(response.json()["status_url"] + "/download")

    with Image.open(BytesIO(download.content)) as result:
        assert result.size == (120, 80)
        assert result.getpixel((0, 0)) == (0, 0, 255, 255)
        assert any(
            isinstance(pixel, tuple) and pixel[:3] != (0, 0, 255)
            for pixel in result.crop((65, 50, 120, 80)).get_flattened_data()
        )


def test_text_watermark_opacity_controls_blend_strength(settings):
    source = _image_bytes("PNG", (120, 80), (0, 0, 255, 255))
    with TestClient(create_app(settings)) as client:
        response = _submit(
            client,
            [("photo.png", source, "image/png")],
            {
                "kind": "text",
                "text": "FAINT",
                "position": "top_left",
                "opacity": 25,
                "format": "PNG",
            },
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        download = client.get(response.json()["status_url"] + "/download")

    with Image.open(BytesIO(download.content)) as result:
        red_max = gray_extrema(result.crop((0, 0, 60, 25)).getchannel("R"))[1]
        assert 50 <= red_max <= 80


def test_image_overlay_batch_is_reused_but_not_returned_as_output(settings):
    sources = [
        ("first.png", _image_bytes("PNG", (100, 80), (0, 0, 255, 255)), "image/png"),
        ("second.png", _image_bytes("PNG", (80, 100), (0, 0, 255, 255)), "image/png"),
    ]
    overlay = ("logo.png", _image_bytes("PNG", (16, 16), (255, 0, 0, 255)), "image/png")
    with TestClient(create_app(settings)) as client:
        response = _submit(
            client,
            sources,
            {"kind": "image", "position": "bottom_right", "opacity": 100, "format": "PNG"},
            overlay,
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        download = client.get(response.json()["status_url"] + "/download")

    with ZipFile(BytesIO(download.content)) as archive:
        assert archive.namelist() == ["first.png", "second.png"]
        with Image.open(BytesIO(archive.read("first.png"))) as first:
            assert read_pixel(first, (82, 62))[:3] == (255, 0, 0)
            assert read_pixel(first, (40, 40))[:3] == (0, 0, 255)
        with Image.open(BytesIO(archive.read("second.png"))) as second:
            assert second.size == (80, 100)
            assert read_pixel(second, (62, 82))[:3] == (255, 0, 0)


def test_image_overlay_opacity_is_applied(settings):
    source = _image_bytes("PNG", (80, 80), (0, 0, 255, 255))
    overlay = ("logo.png", _image_bytes("PNG", (8, 8), (255, 0, 0, 255)), "image/png")
    with TestClient(create_app(settings)) as client:
        response = _submit(
            client,
            [("photo.png", source, "image/png")],
            {"kind": "image", "position": "center", "opacity": 10, "format": "PNG"},
            overlay,
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        download = client.get(response.json()["status_url"] + "/download")

    with Image.open(BytesIO(download.content)) as result:
        red, green, blue, alpha = read_pixel(result, (40, 40))
        assert 15 <= red <= 45
        assert green == 0 and blue >= 210 and alpha == 255


def test_image_overlay_preserves_alpha_aspect_ratio_and_size_bounds(settings):
    source = _image_bytes("PNG", (100, 80), (0, 0, 255, 255))
    half_alpha = Image.new("RGBA", (40, 20), (255, 0, 0, 128))
    overlay_buffer = BytesIO()
    half_alpha.save(overlay_buffer, format="PNG")
    half_alpha.close()
    overlay = ("logo.png", overlay_buffer.getvalue(), "image/png")
    with TestClient(create_app(settings)) as client:
        response = _submit(
            client,
            [("photo.png", source, "image/png")],
            {"kind": "image", "position": "bottom_right", "opacity": 50, "format": "PNG"},
            overlay,
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        download = client.get(response.json()["status_url"] + "/download")

    with Image.open(BytesIO(download.content)) as result:
        # The 40x20 mark fits the 20-pixel bound as 20x10 at x=76, y=66.
        assert result.getpixel((76, 66)) == (64, 0, 191, 255)
        assert result.getpixel((96, 66)) == (0, 0, 255, 255)


def test_small_image_overlay_is_not_enlarged(settings):
    source = _image_bytes("PNG", (100, 80), (0, 0, 255, 255))
    overlay = ("logo.png", _image_bytes("PNG", (2, 2), (255, 0, 0, 255)), "image/png")
    with TestClient(create_app(settings)) as client:
        response = _submit(
            client,
            [("photo.png", source, "image/png")],
            {"kind": "image", "position": "bottom_right", "opacity": 100, "format": "PNG"},
            overlay,
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        download = client.get(response.json()["status_url"] + "/download")

    with Image.open(BytesIO(download.content)) as result:
        assert read_pixel(result, (94, 74))[:3] == (255, 0, 0)
        assert read_pixel(result, (92, 74))[:3] == (0, 0, 255)


def test_text_watermark_is_applied_after_exif_orientation(settings):
    buffer = BytesIO()
    image = Image.new("RGB", (40, 80), (0, 0, 255))
    exif = Image.Exif()
    exif[274] = 6
    image.save(buffer, format="JPEG", exif=exif)
    image.close()
    with Image.open(BytesIO(buffer.getvalue())) as original:
        expected = Image.Transpose.ROTATE_270
        oriented = original.transpose(expected).convert("RGB")
    with TestClient(create_app(settings)) as client:
        response = _submit(
            client,
            [("rotated.jpg", buffer.getvalue(), "image/jpeg")],
            {
                "kind": "text",
                "text": "EXIF",
                "position": "top_left",
                "opacity": 35,
                "format": "PNG",
            },
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        download = client.get(response.json()["status_url"] + "/download")

    with Image.open(BytesIO(download.content)) as result:
        assert result.size == (80, 40)
        result_rgb = result.convert("RGB")
        changed_pixels = [
            (x, y)
            for y in range(result.height)
            for x in range(result.width)
            if result_rgb.getpixel((x, y)) != oriented.getpixel((x, y))
        ]
        assert any(x < 35 and y < 20 for x, y in changed_pixels)
        assert not any(x >= 45 and y < 20 for x, y in changed_pixels)
        oriented.close()
        result_rgb.close()


@pytest.mark.parametrize(
    ("options", "overlay", "expected_code"),
    [
        (
            {"kind": "text", "text": " ", "position": "center", "opacity": 50},
            None,
            "invalid_options",
        ),
        (
            {"kind": "text", "text": "x" * 121, "position": "center", "opacity": 50},
            None,
            "invalid_options",
        ),
        (
            {"kind": "text", "text": "x", "position": "unknown", "opacity": 50},
            None,
            "invalid_options",
        ),
        (
            {"kind": "text", "text": "x", "position": "center", "opacity": 9},
            None,
            "invalid_options",
        ),
        (
            {"kind": "text", "text": "x", "position": "center", "opacity": 101},
            None,
            "invalid_options",
        ),
        (
            {
                "kind": "text",
                "text": "x",
                "position": "center",
                "opacity": 50,
                "format": "GIF",
            },
            None,
            "invalid_options",
        ),
        ({"kind": "image", "position": "center", "opacity": 50}, None, "invalid_options"),
        (
            {"kind": "image", "position": "center", "opacity": 50},
            ("logo.tif", _image_bytes("TIFF", (4, 4), "red"), "image/tiff"),
            "unsupported_format",
        ),
    ],
)
def test_watermark_rejects_invalid_options_or_overlay_before_job(
    settings, options, overlay, expected_code
):
    with TestClient(create_app(settings)) as client:
        response = _submit(
            client,
            [("photo.png", _image_bytes("PNG", (8, 8), "blue"), "image/png")],
            options,
            overlay,
        )

    assert response.status_code in {415, 422}
    assert response.json()["error"]["code"] == expected_code
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_image_watermark_rejects_duplicate_overlays_before_job(settings):
    overlay = ("logo.png", _image_bytes("PNG", (4, 4), "red"), "image/png")
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={
                "operation": "image.watermark",
                "options": json.dumps({"kind": "image", "position": "center", "opacity": 50}),
            },
            files=[
                ("files", ("photo.png", _image_bytes("PNG", (8, 8), "blue"), "image/png")),
                ("watermark_image", overlay),
                ("watermark_image", overlay),
            ],
        )

    assert response.status_code == 422
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_image_watermark_enforces_ten_total_upload_file_limit(settings):
    source = _image_bytes("PNG", (2, 2), "blue")
    overlay = ("logo.png", _image_bytes("PNG", (2, 2), "red"), "image/png")
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={
                "operation": "image.watermark",
                "options": json.dumps({"kind": "image", "position": "center", "opacity": 50}),
            },
            files=[
                *(("files", (f"photo-{index}.png", source, "image/png")) for index in range(10)),
                ("watermark_image", overlay),
            ],
        )

    assert response.status_code == 422
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_image_watermark_rejects_malformed_or_oversized_overlay_before_job(settings, monkeypatch):
    malformed = ("logo.png", b"not an image", "image/png")
    oversized = ("large.png", _image_bytes("PNG", (5, 5), "red"), "image/png")
    with TestClient(create_app(settings)) as client:
        malformed_response = _submit(
            client,
            [("photo.png", _image_bytes("PNG", (4, 4), "blue"), "image/png")],
            {"kind": "image", "position": "center", "opacity": 50},
            malformed,
        )
        assert malformed_response.status_code == 422
        assert malformed_response.json()["error"]["code"] == "invalid_file"

        monkeypatch.setattr(image_ops.Image, "MAX_IMAGE_PIXELS", 12)
        oversized_response = _submit(
            client,
            [("photo.png", _image_bytes("PNG", (2, 2), "blue"), "image/png")],
            {"kind": "image", "position": "center", "opacity": 50},
            oversized,
        )

    assert oversized_response.status_code == 422
    assert oversized_response.json()["error"]["code"] == "invalid_file"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_failed_image_watermark_batch_has_no_partial_download(settings, monkeypatch):
    first = _image_bytes("PNG", (16, 16), "blue")
    second = _image_bytes("PNG", (16, 16), "green")
    real_process_image = conversion_dispatch.process_image
    calls = 0

    def fail_second_source(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise worker.InvalidImageError
        return real_process_image(*args, **kwargs)

    monkeypatch.setattr(
        "i_love_open_converter.conversion_dispatch.process_image", fail_second_source
    )
    with TestClient(create_app(settings)) as client:
        response = _submit(
            client,
            [
                ("first.png", first, "image/png"),
                ("second.png", second, "image/png"),
            ],
            {"kind": "text", "text": "LOCAL", "position": "center", "opacity": 50},
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        status = client.get(response.json()["status_url"])
        download = client.get(response.json()["status_url"] + "/download")

    assert calls == 2
    assert status.json()["state"] == "failed"
    assert "download_url" not in status.json()
    assert download.status_code == 409
    assert not list(settings.jobs_dir.glob("*/output/*"))


def test_image_watermark_catalog_and_mode_controls_are_active(settings):
    with TestClient(create_app(settings)) as client:
        page = client.get("/")

    assert 'data-tool="image.watermark"' in page.text
    assert "watermark-kind" in page.text
    assert "watermark-text" in page.text
    assert "watermark-image" in page.text
    assert "watermark-position" in page.text
    assert "watermark-opacity" in page.text
