from __future__ import annotations

import json
from io import BytesIO

import pymupdf
import pytest
from fastapi.testclient import TestClient

from i_love_open_converter.main import create_app
from i_love_open_converter.worker import process_one_job

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="install the dev group to run browser tests"
)
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright


def _make_pdf(pages: int = 3) -> bytes:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page(width=200, height=300)
        page.insert_text((40, 80), f"Page {i + 1}")
    data = doc.tobytes()
    doc.close()
    return data


def test_pdf_thumbnails_endpoint_and_per_page_rotation(settings):
    raw_pdf = _make_pdf(3)
    with TestClient(create_app(settings)) as client:
        thumb_res = client.post(
            "/api/pdf/thumbnails",
            data={"start": "2", "count": "2"},
            files=[("files", ("doc.pdf", raw_pdf, "application/pdf"))],
        )
        assert thumb_res.status_code == 200
        payload = thumb_res.json()
        assert payload["page_count"] == 3
        assert payload["start"] == 2
        assert [item["page"] for item in payload["thumbnails"]] == [2, 3]
        assert all(
            item["src"].startswith("data:image/jpeg;base64,") for item in payload["thumbnails"]
        )

        bad_start = client.post(
            "/api/pdf/thumbnails",
            data={"start": "9", "count": "2"},
            files=[("files", ("doc.pdf", raw_pdf, "application/pdf"))],
        )
        assert bad_start.status_code == 422

        bad_rot = client.post(
            "/api/jobs",
            data={"operation": "pdf.rotate", "options": '{"rotations":{"99":90}}'},
            files=[("files", ("doc.pdf", raw_pdf, "application/pdf"))],
        )
        assert bad_rot.status_code == 422

        rot_job = client.post(
            "/api/jobs",
            data={"operation": "pdf.rotate", "options": '{"rotations":{"1":90,"3":180}}'},
            files=[("files", ("doc.pdf", raw_pdf, "application/pdf"))],
        )
        assert rot_job.status_code == 202
        assert process_one_job(settings)
        out = client.get(f"/api/jobs/{rot_job.json()['job_id']}/download")
        assert out.status_code == 200
        with pymupdf.open(stream=BytesIO(out.content), filetype="pdf") as rotated_doc:
            assert [page.rotation for page in rotated_doc] == [90, 0, 180]


def test_pdf_thumbnails_grid_select_and_per_page_rotate_ui(serve_app, settings):
    raw_pdf = _make_pdf(3)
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
                        "files": [{"name": "out.pdf", "size_bytes": 500}],
                        "download_url": "/api/jobs/job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")

            # Split PDF: click-to-select thumbnails syncs with #ranges
            page.locator('[data-tool="pdf.split"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "sample.pdf", "mimeType": "application/pdf", "buffer": raw_pdf}]
            )
            cards = page.locator("#pdf-thumbnail-grid .pdf-thumb-card")
            expect(cards).to_have_count(3)
            expect(page.locator("#ranges")).to_have_value("1-3")
            cards.nth(1).click()
            expect(page.locator("#ranges")).to_have_value("1,3")
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            assert submitted_options[-1]["ranges"] == "1,3"

            # Rotate PDF: per-page rotate buttons submit rotations map
            page.locator('[data-tool="pdf.rotate"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "sample.pdf", "mimeType": "application/pdf", "buffer": raw_pdf}]
            )
            expect(cards).to_have_count(3)
            rot_btn_1 = cards.nth(0).locator(".pdf-thumb-rot button").nth(1)
            rot_btn_1.scroll_into_view_if_needed()
            expect(rot_btn_1).to_be_visible()
            rot_btn_1.click()  # +90
            rot_btn_3 = cards.nth(2).locator(".pdf-thumb-rot button").nth(0)
            rot_btn_3.scroll_into_view_if_needed()
            rot_btn_3.click()  # +270
            expect(cards.nth(0).locator(".pdf-thumb-deg")).to_have_text("90°")
            expect(cards.nth(2).locator(".pdf-thumb-deg")).to_have_text("270°")
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            assert submitted_options[-1]["rotations"] == {"1": 90, "3": 270}
        finally:
            context.close()
            browser.close()
