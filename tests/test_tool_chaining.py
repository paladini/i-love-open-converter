from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="install the dev group to run browser tests"
)
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright


def _png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (120, 80), (40, 120, 210)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_continue_with_another_tool_chaining(serve_app, settings, pdf_bytes):
    png_bytes = _png()

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script("localStorage.setItem('i-love-open-converter-language', 'en')")

        current_download = {"bytes": pdf_bytes, "mime": "application/pdf", "name": "compressed.pdf"}

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                route.fulfill(status=202, json={"job_id": "job", "status_url": "/api/jobs/job"})
            elif request.url.endswith("/download"):
                route.fulfill(
                    status=200,
                    body=current_download["bytes"],
                    content_type=current_download["mime"],
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "input_size_bytes": 4096,
                        "files": [
                            {
                                "name": current_download["name"],
                                "size_bytes": len(current_download["bytes"]),
                            }
                        ],
                        "download_url": "/api/jobs/job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")

            # 1. PDF output suggests PDF tools and chains in-page to pdf.rotate
            page.locator('[data-tool="pdf.compress"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "input.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
            )
            page.locator("#submit-button").click()
            bar = page.locator("#next-tools-bar")
            expect(bar).to_be_visible()
            expect(bar.locator('[data-next-tool="pdf.compress"]')).to_have_count(0)
            expect(bar.locator('[data-next-tool="pdf.rotate"]')).to_be_visible()
            expect(bar.locator('[data-next-tool="pdf.protect"]')).to_be_visible()

            bar.locator('[data-next-tool="pdf.rotate"]').click()
            expect(page.locator("#converter-title")).to_have_text("Rotate PDF")
            expect(page.locator("#selected-file-name")).to_contain_text("compressed.pdf")

            # 2. Image output suggests image tools
            current_download.update({"bytes": png_bytes, "mime": "image/png", "name": "small.png"})
            page.locator('[data-tool="image.compress"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "photo.png", "mimeType": "image/png", "buffer": png_bytes}]
            )
            page.locator("#submit-button").click()
            expect(bar).to_be_visible()
            expect(bar.locator('[data-next-tool="image.resize"]')).to_be_visible()
            expect(bar.locator('[data-next-tool="image.to_pdf"]')).to_be_visible()

            # 3. ZIP batch output hides chaining bar
            current_download.update(
                {"bytes": b"PK", "mime": "application/zip", "name": "converted-files.zip"}
            )
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            expect(bar).to_be_hidden()

            # 4. Cross-page handoff from PDF Compress -> /tools/pdf-protect via IndexedDB
            current_download.update(
                {"bytes": pdf_bytes, "mime": "application/pdf", "name": "handoff.pdf"}
            )
            page.locator('[data-tool="pdf.compress"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "input.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
            )
            page.locator("#submit-button").click()
            expect(bar).to_be_visible()
            bar.locator('[data-next-tool="pdf.protect"]').click()
            page.wait_for_url("**/tools/pdf-protect")
            expect(page.locator("#filename")).to_have_text("handoff.pdf")
            expect(page.locator("#options")).to_be_visible()

            # Reloading clears the consumed handoff
            page.reload(wait_until="networkidle")
            expect(page.locator("#filename")).to_have_text("")
        finally:
            context.close()
            browser.close()
