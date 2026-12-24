from __future__ import annotations

import json
from io import BytesIO

import numpy as np
import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from i_love_open_converter.http_runtime import _SCAN_PREVIEW_SLOTS
from i_love_open_converter.main import create_app
from i_love_open_converter.scan_ops import inspect_scan_dimensions
from i_love_open_converter.worker import process_one_job

from .type_helpers import read_pixel


def _image_bytes(size=(640, 800), color=(20, 50, 210), image_format="JPEG"):
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, format=image_format)
    return buffer.getvalue()


def _scan_corners():
    return [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]


def test_scan_preview_returns_nocache_preview_and_normalized_corners(settings):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/scan/preview",
            data={"preset": "grayscale", "corners": json.dumps(_scan_corners())},
            files={"files": ("page.jpg", _image_bytes(), "image/jpeg")},
        )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-scan-confidence"] == "manual"
    corners = json.loads(response.headers["x-scan-corners"])
    assert len(corners) == 4
    with Image.open(BytesIO(response.content)) as preview:
        assert preview.format == "JPEG"
        pixels = preview.convert("RGB")
        red, green, _ = read_pixel(pixels, (pixels.width // 2, pixels.height // 2))
        assert red == pytest.approx(green, abs=1)


def test_scan_preview_rejects_invalid_corners(settings):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/scan/preview",
            data={"corners": "[[0,0],[1,1],[1,0],[0,1]]"},
            files={"files": ("page.jpg", _image_bytes(), "image/jpeg")},
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_options"


def test_scan_preview_rejects_huge_integer_corners_without_server_error(settings):
    corners = [[10**400, 0], [1, 0], [1, 1], [0, 1]]
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/scan/preview",
            data={"corners": json.dumps(corners)},
            files={"files": ("page.jpg", _image_bytes(), "image/jpeg")},
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_options"


def test_scan_preview_uncertain_detection_keeps_full_original_frame(settings):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/scan/preview",
            files={"files": ("plain.jpg", _image_bytes(), "image/jpeg")},
        )

    assert response.status_code == 200
    assert response.headers["x-scan-confidence"] == "low"
    assert json.loads(response.headers["x-scan-corners"]) == [
        [0.0, 0.0],
        [1.0, 0.0],
        [1.0, 1.0],
        [0.0, 1.0],
    ]
    assert response.headers["cache-control"] == "no-store"


def test_scan_preview_rejects_when_global_capacity_is_full(settings):
    assert _SCAN_PREVIEW_SLOTS.acquire(blocking=False)
    assert _SCAN_PREVIEW_SLOTS.acquire(blocking=False)
    try:
        with TestClient(create_app(settings)) as client:
            response = client.post("/api/scan/preview", data={})
        assert response.status_code == 429
        assert response.headers["retry-after"] == "1"
    finally:
        _SCAN_PREVIEW_SLOTS.release()
        _SCAN_PREVIEW_SLOTS.release()


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_scan_to_pdf_applies_crop_preset_and_rotation(settings, rotation):
    image = _image_bytes(image_format="PNG")
    scan_config = {
        "cleanup": True,
        "preset": "black_white",
        "corners": _scan_corners(),
    }
    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/jobs",
            data={
                "operation": "image.to_pdf",
                "options": json.dumps({"rotations": [rotation], "scan_pages": [scan_config]}),
            },
            files={"files": ("page.png", image, "image/png")},
        )
        assert created.status_code == 202, created.json()
        assert process_one_job(settings)
        status = client.get(created.json()["status_url"]).json()
        assert status["state"] == "succeeded", status
        response = client.get(status["download_url"])

    assert response.status_code == 200
    with pymupdf.open(stream=response.content, filetype="pdf") as document:
        page = document[0]
        assert (
            page.rect.width > page.rect.height
            if rotation in {90, 270}
            else page.rect.height > page.rect.width
        )
        images = page.get_images(full=True)
        assert len(images) == 1
        extracted = document.extract_image(images[0][0])
    with Image.open(BytesIO(extracted["image"])) as result:
        assert 450 < result.width < 550
        assert 570 < result.height < 690
        assert set(np.unique(np.asarray(result.convert("L")))).issubset({0, 255})


def test_scan_to_pdf_combines_cleanup_with_layout_presets(settings):
    scan_config = {
        "cleanup": True,
        "preset": "grayscale",
        "corners": _scan_corners(),
    }
    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/jobs",
            data={
                "operation": "image.to_pdf",
                "options": json.dumps(
                    {
                        "page_size": "letter",
                        "orientation": "portrait",
                        "margin": "none",
                        "rotations": [0],
                        "scan_pages": [scan_config],
                    }
                ),
            },
            files={
                "files": ("page.png", _image_bytes((320, 240), image_format="PNG"), "image/png")
            },
        )
        assert created.status_code == 202, created.json()
        assert process_one_job(settings)
        status = client.get(created.json()["status_url"]).json()
        assert status["state"] == "succeeded", status
        response = client.get(status["download_url"])

    assert response.status_code == 200
    with pymupdf.open(stream=response.content, filetype="pdf") as document:
        page = document[0]
        assert (page.rect.width, page.rect.height) == (612, 792)
        image_xref = page.get_images(full=True)[0][0]
        image_rect = page.get_image_rects(image_xref)[0]
        assert image_rect.x0 == pytest.approx(0, abs=0.01)
        assert image_rect.x1 == pytest.approx(page.rect.width, abs=0.01)
        assert image_rect.width / image_rect.height == pytest.approx(4 / 3)
        extracted = document.extract_image(image_xref)
    with Image.open(BytesIO(extracted["image"])) as result:
        pixels = np.asarray(result.convert("RGB"))
    assert np.array_equal(pixels[:, :, 0], pixels[:, :, 1])
    assert np.array_equal(pixels[:, :, 1], pixels[:, :, 2])


def test_scan_preset_preserves_image_dimension_page_size_from_source_dpi(settings):
    source = BytesIO()
    Image.new("RGB", (300, 150), (25, 100, 220)).save(source, format="PNG", dpi=(300, 300))
    source_bytes = source.getvalue()
    with pymupdf.open(stream=source_bytes, filetype="png") as original:
        expected_size = (original[0].rect.width, original[0].rect.height)

    scan_config = {"cleanup": False, "preset": "grayscale", "corners": None}
    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/jobs",
            data={
                "operation": "image.to_pdf",
                "options": json.dumps(
                    {
                        "page_size": "image",
                        "orientation": "auto",
                        "margin": "none",
                        "scan_pages": [scan_config],
                    }
                ),
            },
            files={"files": ("page.png", source_bytes, "image/png")},
        )
        assert created.status_code == 202, created.json()
        assert process_one_job(settings)
        status = client.get(created.json()["status_url"]).json()
        assert status["state"] == "succeeded", status
        response = client.get(status["download_url"])

    with pymupdf.open(stream=response.content, filetype="pdf") as result:
        assert (result[0].rect.width, result[0].rect.height) == pytest.approx(expected_size)


def test_scan_crop_preserves_image_page_size_from_exif_oriented_source_dpi(settings):
    source = BytesIO()
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (300, 150), (25, 100, 220)).save(
        source, format="JPEG", dpi=(300, 300), exif=exif
    )
    source_bytes = source.getvalue()
    source_pixel_size = inspect_scan_dimensions(BytesIO(source_bytes))
    assert source_pixel_size == (150, 300)
    with pymupdf.open(stream=source_bytes, filetype="jpeg") as original:
        source_page_size = (original[0].rect.width, original[0].rect.height)
    assert source_page_size == pytest.approx((36, 72))

    scan_config = {
        "cleanup": True,
        "preset": "grayscale",
        "corners": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
    }
    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/jobs",
            data={
                "operation": "image.to_pdf",
                "options": json.dumps(
                    {
                        "page_size": "image",
                        "orientation": "auto",
                        "margin": "none",
                        "scan_pages": [scan_config],
                    }
                ),
            },
            files={"files": ("page.jpg", source_bytes, "image/jpeg")},
        )
        assert created.status_code == 202, created.json()
        assert process_one_job(settings)
        status = client.get(created.json()["status_url"]).json()
        assert status["state"] == "succeeded", status
        response = client.get(status["download_url"])

    assert response.status_code == 200
    with pymupdf.open(stream=response.content, filetype="pdf") as result:
        page = result[0]
        image_xref = page.get_images(full=True)[0][0]
        image = result.extract_image(image_xref)
        assert (image["width"], image["height"]) != source_pixel_size
        expected_size = (
            source_page_size[0] * image["width"] / source_pixel_size[0],
            source_page_size[1] * image["height"] / source_pixel_size[1],
        )
        assert (page.rect.width, page.rect.height) == pytest.approx(expected_size)
        image_rect = page.get_image_rects(image_xref)[0]
        assert image_rect.x0 == pytest.approx(0, abs=0.01)
        assert image_rect.y0 == pytest.approx(0, abs=0.01)
        assert image_rect.x1 == pytest.approx(page.rect.width, abs=0.01)
        assert image_rect.y1 == pytest.approx(page.rect.height, abs=0.01)


def test_scan_to_pdf_legacy_rotation_options_keep_original_color_pixels(settings):
    original = _image_bytes(size=(160, 120), color=(20, 70, 220))
    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/jobs",
            data={"operation": "image.to_pdf", "options": '{"rotations":[0]}'},
            files={"files": ("original.jpg", original, "image/jpeg")},
        )
        assert created.status_code == 202, created.json()
        assert process_one_job(settings)
        status = client.get(created.json()["status_url"]).json()
        assert status["state"] == "succeeded", status
        response = client.get(status["download_url"])

    with pymupdf.open(stream=response.content, filetype="pdf") as document:
        page = document[0]
        image_xref = page.get_images(full=True)[0][0]
        embedded = document.extract_image(image_xref)
    with Image.open(BytesIO(embedded["image"])) as result:
        red, green, blue = read_pixel(
            result.convert("RGB"), (result.width // 2, result.height // 2)
        )
    assert blue > red + 80
    assert blue > green + 50


def test_scan_to_pdf_cleans_a_tiff_source(settings):
    source = BytesIO()
    Image.new("RGB", (320, 240), (40, 120, 210)).save(source, format="TIFF")
    scan_config = {
        "cleanup": True,
        "preset": "grayscale",
        "corners": _scan_corners(),
    }
    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/jobs",
            data={
                "operation": "image.to_pdf",
                "options": json.dumps({"rotations": [0], "scan_pages": [scan_config]}),
            },
            files={"files": ("page.tiff", source.getvalue(), "image/tiff")},
        )
        assert created.status_code == 202, created.json()
        assert process_one_job(settings)
        status = client.get(created.json()["status_url"]).json()
        assert status["state"] == "succeeded", status
        response = client.get(status["download_url"])

    with pymupdf.open(stream=response.content, filetype="pdf") as document:
        image_xref = document[0].get_images(full=True)[0][0]
        embedded = document.extract_image(image_xref)
    with Image.open(BytesIO(embedded["image"])) as result:
        assert result.width < 320
        pixels = np.asarray(result.convert("RGB"))
    assert np.array_equal(pixels[:, :, 0], pixels[:, :, 1])
    assert np.array_equal(pixels[:, :, 1], pixels[:, :, 2])


def test_scan_to_pdf_rejects_mismatched_per_page_config(settings):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={
                "operation": "image.to_pdf",
                "options": json.dumps({"rotations": [0], "scan_pages": []}),
            },
            files={"files": ("page.jpg", _image_bytes(), "image/jpeg")},
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_options"


@pytest.mark.parametrize("dimensions", [(10_000, 5_000), (20_000, 1_000)])
def test_scan_to_pdf_rejects_output_that_exceeds_scan_dimensions(settings, monkeypatch, dimensions):
    monkeypatch.setattr(
        "i_love_open_converter.http_runtime.inspect_scan_dimensions", lambda _path: dimensions
    )
    scan_config = {"cleanup": False, "preset": "color", "corners": None}
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={
                "operation": "image.to_pdf",
                "options": json.dumps({"rotations": [0], "scan_pages": [scan_config]}),
            },
            files={"files": ("large.jpg", _image_bytes(), "image/jpeg")},
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "scan_image_too_large"
