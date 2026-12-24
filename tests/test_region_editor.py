from __future__ import annotations

import json
from io import BytesIO

import pymupdf
import pytest
from PIL import Image

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="install the dev group to run browser tests"
)
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright


def _png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (300, 200), (80, 140, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


def _pdf() -> bytes:
    doc = pymupdf.open()
    for i in range(2):
        page = doc.new_page(width=300, height=400)
        page.insert_text((40, 60), f"Sensitive text {i + 1}")
    data = doc.tobytes()
    doc.close()
    return data


def test_shared_region_editor_blur_regions_and_pdf_redact(serve_app, settings):
    raw_png = _png()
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
                        "files": [{"name": "out.bin", "size_bytes": 500}],
                        "download_url": "/api/jobs/job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)

            # 1. image.blur_regions still draws and submits normalized regions
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="image.blur_regions"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "photo.png", "mimeType": "image/png", "buffer": raw_png}]
            )
            canvas = page.locator("#blur-region-canvas")
            expect(canvas).to_be_visible()
            page.wait_for_function(
                "() => document.querySelector('#blur-region-canvas')?.width === 300"
            )
            canvas.scroll_into_view_if_needed()
            cbox = canvas.bounding_box()
            assert cbox is not None
            page.mouse.move(cbox["x"] + cbox["width"] * 0.2, cbox["y"] + cbox["height"] * 0.2)
            page.mouse.down()
            page.mouse.move(
                cbox["x"] + cbox["width"] * 0.6, cbox["y"] + cbox["height"] * 0.6, steps=5
            )
            page.mouse.up()
            expect(page.locator("#blur-region-list li")).to_have_count(1)
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            assert len(submitted_options[-1]["regions"]) == 1

            # 2. /tools/pdf-redact allows drawing redaction boxes directly on the page canvas
            page.goto(f"{base_url}/tools/pdf-redact", wait_until="networkidle")
            page.locator("#file").set_input_files(
                [{"name": "secret.pdf", "mimeType": "application/pdf", "buffer": raw_pdf}]
            )
            rcanvas = page.locator("#redact-canvas")
            expect(rcanvas).to_be_visible()
            page.wait_for_function("() => document.querySelector('#preview')?.naturalWidth > 0")
            rcanvas.scroll_into_view_if_needed()
            rbox = rcanvas.bounding_box()
            assert rbox is not None
            page.mouse.move(rbox["x"] + rbox["width"] * 0.15, rbox["y"] + rbox["height"] * 0.15)
            page.mouse.down()
            page.mouse.move(
                rbox["x"] + rbox["width"] * 0.65, rbox["y"] + rbox["height"] * 0.35, steps=5
            )
            page.mouse.up()
            expect(page.locator("#regions li")).to_have_count(1)
            page.locator("#submit").click()
            expect(page.locator("#download")).to_be_visible()
            assert submitted_options[-1]["regions"][0]["page"] == 1
        finally:
            context.close()
            browser.close()
