from __future__ import annotations

import json
from io import BytesIO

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


def _png(size: tuple[int, int]) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", size, (40, 120, 210)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_resize_percent_and_keep_aspect_api_and_worker(settings):
    raw = _png((400, 200))
    with TestClient(create_app(settings)) as client:
        invalid_mix = client.post(
            "/api/jobs",
            data={"operation": "image.resize", "options": '{"percent":50,"width":100}'},
            files=[("files", ("photo.png", raw, "image/png"))],
        )
        assert invalid_mix.status_code == 422

        invalid_pct = client.post(
            "/api/jobs",
            data={"operation": "image.resize", "options": '{"percent":1001}'},
            files=[("files", ("photo.png", raw, "image/png"))],
        )
        assert invalid_pct.status_code == 422

        job_pct = client.post(
            "/api/jobs",
            data={"operation": "image.resize", "options": '{"percent":50,"format":"PNG"}'},
            files=[("files", ("photo.png", raw, "image/png"))],
        )
        assert job_pct.status_code == 202
        assert process_one_job(settings)
        res_pct = client.get(f"/api/jobs/{job_pct.json()['job_id']}/download")
        assert res_pct.status_code == 200
        with Image.open(BytesIO(res_pct.content)) as out:
            assert out.size == (200, 100)

        job_stretch = client.post(
            "/api/jobs",
            data={
                "operation": "image.resize",
                "options": '{"width":150,"height":150,"keep_aspect":false,"format":"PNG"}',
            },
            files=[("files", ("photo.png", raw, "image/png"))],
        )
        assert job_stretch.status_code == 202
        assert process_one_job(settings)
        res_stretch = client.get(f"/api/jobs/{job_stretch.json()['job_id']}/download")
        assert res_stretch.status_code == 200
        with Image.open(BytesIO(res_stretch.content)) as out:
            assert out.size == (150, 150)


def test_resize_ui_aspect_lock_percent_presets_and_limit(serve_app, settings):
    raw = _png((400, 200))
    submitted_options: list[dict] = []

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script("localStorage.setItem('i-love-open-converter-language', 'en')")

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
                        "input_size_bytes": len(raw),
                        "files": [{"name": "out.png", "size_bytes": len(raw)}],
                        "download_url": "/api/jobs/job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="image.resize"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "sample.png", "mimeType": "image/png", "buffer": raw}]
            )

            # Aspect ratio lock is enabled by default: changing width updates height proportionally
            expect(page.locator("#resize-lock-ratio")).to_be_checked()
            page.locator("#width").fill("200")
            expect(page.locator("#height")).to_have_value("100")
            expect(page.locator("#resize-dimensions")).to_contain_text("200 × 100 px")

            # Unlocking allows independent dimensions and warns above 40 MP before submit
            page.locator("#resize-lock-ratio").uncheck()
            page.locator("#width").fill("8000")
            page.locator("#height").fill("8000")
            page.locator("#submit-button").click()
            expect(page.locator("#form-error")).to_contain_text("40 MP")
            assert len(submitted_options) == 0

            # Valid independent dimensions submit keep_aspect=false
            page.locator("#width").fill("200")
            page.locator("#height").fill("200")
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            assert submitted_options[-1]["keep_aspect"] is False
            assert submitted_options[-1]["width"] == "200"
            assert submitted_options[-1]["height"] == "200"

            # Switch to percentage mode and click 25% preset
            page.locator('[data-resize-mode="percent"]').click()
            expect(page.locator("#resize-percent")).to_be_visible()
            page.locator('[data-resize-percent="25"]').click()
            expect(page.locator("#resize-percent")).to_have_value("25")
            expect(page.locator("#resize-dimensions")).to_contain_text("100 × 50 px")
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            assert submitted_options[-1]["percent"] == "25"
            assert "width" not in submitted_options[-1]
            assert "height" not in submitted_options[-1]
        finally:
            context.close()
            browser.close()
