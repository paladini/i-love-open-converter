from __future__ import annotations

import json
from io import BytesIO

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from i_love_open_converter.main import create_app
from i_love_open_converter.worker import process_one_job

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="install the dev group to run browser tests"
)
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright


def _png(size: tuple[int, int] = (300, 200)) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, (220, 230, 240)).save(buffer, format="PNG")
    return buffer.getvalue()


def _pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=400)
    page.insert_text((40, 60), "Sample document")
    data = doc.tobytes()
    doc.close()
    return data


def test_watermark_normalized_coords_and_scale_api_and_worker(settings):
    raw_png = _png()
    raw_pdf = _pdf()
    with TestClient(create_app(settings)) as client:
        bad_x = client.post(
            "/api/jobs",
            data={
                "operation": "image.watermark",
                "options": json.dumps(
                    {
                        "kind": "text",
                        "text": "CONF",
                        "position": "center",
                        "opacity": 40,
                        "x": 1.5,
                        "y": 0.5,
                    }
                ),
            },
            files=[("files", ("sample.png", raw_png, "image/png"))],
        )
        assert bad_x.status_code == 422

        bad_scale = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.watermark",
                "options": json.dumps(
                    {
                        "kind": "text",
                        "text": "CONF",
                        "position": "center",
                        "opacity": 0.4,
                        "scale": 0.1,
                    }
                ),
            },
            files=[("files", ("sample.pdf", raw_pdf, "application/pdf"))],
        )
        assert bad_scale.status_code == 422

        img_job = client.post(
            "/api/jobs",
            data={
                "operation": "image.watermark",
                "options": json.dumps(
                    {
                        "kind": "text",
                        "text": "DEMO",
                        "position": "center",
                        "opacity": 50,
                        "x": 0.25,
                        "y": 0.75,
                        "scale": 1.4,
                    }
                ),
            },
            files=[("files", ("sample.png", raw_png, "image/png"))],
        )
        assert img_job.status_code == 202
        assert process_one_job(settings)
        img_out = client.get(f"/api/jobs/{img_job.json()['job_id']}/download")
        assert img_out.status_code == 200
        assert img_out.content != raw_png

        pdf_job = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.watermark",
                "options": json.dumps(
                    {
                        "kind": "text",
                        "text": "DEMO",
                        "position": "center",
                        "opacity": 0.5,
                        "x": 0.75,
                        "y": 0.25,
                        "scale": 1.2,
                    }
                ),
            },
            files=[("files", ("sample.pdf", raw_pdf, "application/pdf"))],
        )
        assert pdf_job.status_code == 202
        assert process_one_job(settings)
        pdf_out = client.get(f"/api/jobs/{pdf_job.json()['job_id']}/download")
        assert pdf_out.status_code == 200
        with pymupdf.open(stream=BytesIO(pdf_out.content), filetype="pdf") as out_doc:
            assert "DEMO" in out_doc[0].get_text()


def test_visual_watermark_preview_drag_and_snap_ui(serve_app, settings):
    raw_png = _png((320, 220))
    raw_pdf = _pdf()
    submitted_options: list[dict] = []

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                marker = 'name="options"\r\n\r\n'
                if marker in body:
                    raw_opts = body.split(marker, 1)[1].split("\r\n", 1)[0]
                    submitted_options.append(json.loads(raw_opts))
                route.fulfill(status=202, json={"job_id": "job", "status_url": "/api/jobs/job"})
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "out.png", "size_bytes": 500}],
                        "download_url": "/api/jobs/job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="image.watermark"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "photo.png", "mimeType": "image/png", "buffer": raw_png}]
            )
            page.locator("#watermark-text").fill("OPEN")
            panel = page.locator("#watermark-preview-panel")
            expect(panel).to_be_visible()

            # 3x3 snap updates the position select
            panel.locator('[data-preset="bottom_right"]').click()
            expect(page.locator("#watermark-position")).to_have_value("bottom_right")

            # Dragging overlay sets normalized x/y
            page.wait_for_function(
                "() => document.querySelector('#watermark-preview-panel .wm-bg')?.naturalWidth > 0"
            )
            stage = panel.locator(".wm-stage")
            stage.scroll_into_view_if_needed()
            sbox = stage.bounding_box()
            assert sbox is not None
            overlay = panel.locator(".wm-overlay")
            obox = overlay.bounding_box()
            assert obox is not None
            page.mouse.move(obox["x"] + obox["width"] / 2, obox["y"] + obox["height"] / 2)
            page.mouse.down()
            page.mouse.move(
                sbox["x"] + sbox["width"] * 0.25, sbox["y"] + sbox["height"] * 0.3, steps=5
            )
            page.mouse.up()

            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            assert 0.15 <= submitted_options[-1]["x"] <= 0.35
            assert 0.20 <= submitted_options[-1]["y"] <= 0.40

            # Dedicated PDF watermark page
            page.goto(f"{base_url}/tools/pdf-watermark", wait_until="networkidle")
            page.locator("#pdf-file").set_input_files(
                [{"name": "doc.pdf", "mimeType": "application/pdf", "buffer": raw_pdf}]
            )
            page.locator("#continue-button").click()
            pdf_panel = page.locator("#pdf-watermark-preview")
            expect(pdf_panel).to_be_visible()
            page.wait_for_function(
                "() => document.querySelector('#pdf-watermark-preview .wm-bg')?.naturalWidth > 0"
            )
            pdf_panel.locator(".wm-overlay").focus()
            page.keyboard.press("ArrowRight")
            page.locator("#submit-button").click()
            expect(page.locator("#download-link")).to_be_visible()
            assert submitted_options[-1]["x"] > 0.5
        finally:
            context.close()
            browser.close()
