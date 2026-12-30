from __future__ import annotations

import json
from io import BytesIO

import pymupdf
import pytest
from fastapi.testclient import TestClient

from i_love_open_converter import pdf_constants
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


def _make_protected_pdf(password: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=300)
    page.insert_text((40, 80), "Protected page")
    data = doc.tobytes(
        encryption=pdf_constants.PDF_ENCRYPT_AES_256,
        owner_pw=f"owner-{password}",
        user_pw=password,
    )
    doc.close()
    return data


def test_pdf_thumbnails_accepts_per_request_password_without_caching(settings):
    password = "thumbnail-password"
    raw_pdf = _make_protected_pdf(password)
    with TestClient(create_app(settings)) as client:
        missing = client.post(
            "/api/pdf/thumbnails",
            data={"start": "1", "count": "1"},
            files=[("files", ("protected.pdf", raw_pdf, "application/pdf"))],
        )
        assert missing.status_code == 422
        assert missing.json()["error"]["code"] == "pdf_password_required"
        assert missing.json()["error"]["file_index"] == 0

        invalid = client.post(
            "/api/pdf/thumbnails",
            data={"start": "1", "count": "1", "password": "wrong-password"},
            files=[("files", ("protected.pdf", raw_pdf, "application/pdf"))],
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "pdf_password_invalid"

        accepted = client.post(
            "/api/pdf/thumbnails",
            data={"start": "1", "count": "1", "password": password},
            files=[("files", ("protected.pdf", raw_pdf, "application/pdf"))],
        )

    assert accepted.status_code == 200
    assert accepted.headers["cache-control"] == "no-store"
    assert accepted.json()["page_count"] == 1
    assert accepted.json()["thumbnails"][0]["src"].startswith("data:image/jpeg;base64,")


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
            expect(page.locator("#split-mode-ranges")).to_be_checked()
            expect(page.locator('[data-i18n="splitModePages"]')).to_contain_text("1,000")
            expect(page.locator(".split-mode-options p")).to_contain_text(
                "Ranges follow the order entered"
            )
            expect(page.locator("#ranges")).to_have_value("1-3")
            page.locator("#pdf-thumb-clear-selection").click()
            expect(page.locator("#ranges")).to_have_value("")
            page.locator("#submit-button").click()
            expect(page.locator("#form-error")).to_be_visible()
            expect(page.locator("#form-error")).to_contain_text("Select pages")
            expect(page.locator("#pdf-thumb-select-all")).to_be_focused()
            assert submitted_options == []
            page.locator("#pdf-thumb-select-all").click()
            expect(page.locator(".pdf-thumb-grid")).to_have_attribute("role", "group")
            expect(page.locator(".pdf-thumb-grid")).to_have_attribute(
                "aria-label", "PDF page selection"
            )
            expect(cards.nth(1)).to_have_role("button")
            expect(cards.nth(1)).to_have_attribute("aria-pressed", "true")
            cards.nth(1).focus()
            page.keyboard.press("Space")
            expect(cards.nth(1)).to_have_attribute("aria-pressed", "false")
            page.keyboard.press("Enter")
            expect(cards.nth(1)).to_have_attribute("aria-pressed", "true")
            page.keyboard.press("Space")
            expect(cards.nth(1)).to_have_attribute("aria-pressed", "false")
            expect(page.locator("#ranges")).to_have_value("1,3")
            page.locator("#split-mode-extract").check()
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            assert submitted_options[-1]["ranges"] == "1,3"
            assert submitted_options[-1]["split_mode"] == "extract"

            page.locator("#split-mode-pages").check()
            page.locator("#submit-button").click()
            page.wait_for_function("!document.querySelector('#submit-button').disabled")
            expect(page.locator("#job-result")).to_be_visible()
            assert submitted_options[-1]["split_mode"] == "pages"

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


def test_split_visual_thumbnails_retry_with_password_and_forward_it_to_the_job(serve_app, settings):
    password = "split-preview-password"
    raw_pdf = _make_protected_pdf(password)
    submitted_passwords: list[str] = []

    def password_fields(body: str) -> list[str]:
        marker = 'name="pdf_passwords"\r\n\r\n'
        return [part.split("\r\n", 1)[0] for part in body.split(marker)[1:]]

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        def stub_job_api(route):
            if route.request.method == "POST":
                submitted_passwords.extend(password_fields(route.request.post_data or ""))
                route.fulfill(
                    status=202,
                    json={"job_id": "split-job", "status_url": "/api/jobs/split-job"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "split.zip", "size_bytes": 500}],
                        "download_url": "/api/jobs/split-job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="pdf.split"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "protected.pdf", "mimeType": "application/pdf", "buffer": raw_pdf}]
            )
            password_input = page.locator('[data-pdf-password-index="0"]')
            expect(page.locator("#form-error")).to_contain_text("Enter the PDF password")
            expect(password_input).to_be_focused()

            password_input.fill(password)
            password_input.press("Tab")
            cards = page.locator("#pdf-thumbnail-grid .pdf-thumb-card")
            expect(cards).to_have_count(1)
            expect(cards.nth(0).locator("img")).to_have_class("is-loaded")
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            assert submitted_passwords == [password]
        finally:
            context.close()
            browser.close()


def test_visual_organizer_uses_each_pdf_password_and_shows_handoff_retry(serve_app, settings):
    primary_password = "organizer-primary-password"
    secondary_password = "organizer-secondary-password"
    primary_pdf = _make_protected_pdf(primary_password)
    secondary_pdf = _make_protected_pdf(secondary_password)
    submitted_passwords: list[str] = []

    def password_fields(body: str) -> list[str]:
        marker = 'name="pdf_passwords"\r\n\r\n'
        return [part.split("\r\n", 1)[0] for part in body.split(marker)[1:]]

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1100, "height": 900})
        page = context.new_page()

        def stub_job_api(route):
            if route.request.method == "POST":
                submitted_passwords.extend(password_fields(route.request.post_data or ""))
                route.fulfill(
                    status=202,
                    json={"job_id": "organize-job", "status_url": "/api/jobs/organize-job"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "failed",
                        "error": {"code": "credential_handoff_expired"},
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(f"{base_url}/tools/pdf-organize", wait_until="networkidle")
            primary_input = page.locator("#primary-password")
            page.locator("#primary").set_input_files(
                [
                    {
                        "name": "primary.pdf",
                        "mimeType": "application/pdf",
                        "buffer": primary_pdf,
                    }
                ]
            )
            expect(page.locator("#message")).to_have_text("Enter this PDF password.")
            expect(primary_input).to_be_focused()
            primary_input.fill(primary_password)
            primary_input.press("Tab")
            cards = page.locator("#pages .pdf-organize-page")
            expect(cards).to_have_count(1)
            page.wait_for_function(
                "document.querySelector('#pages img')?.classList.contains('is-loaded')"
            )

            secondary_input = page.locator("#secondary-password")
            page.locator("#secondary").set_input_files(
                [
                    {
                        "name": "secondary.pdf",
                        "mimeType": "application/pdf",
                        "buffer": secondary_pdf,
                    }
                ]
            )
            expect(page.locator("#message")).to_have_text("Enter this PDF password.")
            expect(secondary_input).to_be_focused()
            secondary_input.fill(secondary_password)
            secondary_input.press("Tab")
            page.locator("#insert-ranges").fill("1")
            page.locator("#insert-position").fill("2")
            page.locator("#insert").click()
            expect(cards).to_have_count(2)
            page.wait_for_function("document.querySelectorAll('#pages img.is-loaded').length === 2")

            page.locator("#submit").click()
            expect(page.locator("#message")).to_have_text(
                "The temporary password expired. Upload the files again to continue."
            )
            assert submitted_passwords == [primary_password, secondary_password]
        finally:
            context.close()
            browser.close()


def test_pdf_organize_visual_order_keyboard_drag_and_empty_recovery(serve_app, settings):
    raw_pdf = _make_pdf(3)
    submitted_options: list[dict] = []

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1100, "height": 900})
        page = context.new_page()

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                marker = 'name="options"\r\n\r\n'
                if marker in body:
                    raw_options = body.split(marker, 1)[1].split("\r\n", 1)[0]
                    submitted_options.append(json.loads(raw_options))
                route.fulfill(
                    status=202,
                    json={"job_id": "organize-job", "status_url": "/api/jobs/organize-job"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "organized.pdf", "size_bytes": 500}],
                        "download_url": "/api/jobs/organize-job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(f"{base_url}/tools/pdf-organize", wait_until="networkidle")
            page.locator("#primary").set_input_files(
                [{"name": "sample.pdf", "mimeType": "application/pdf", "buffer": raw_pdf}]
            )
            cards = page.locator("#pages .pdf-organize-page")
            expect(cards).to_have_count(3)
            page.wait_for_function(
                "document.querySelector('#pages img').getAttribute('src')?.startsWith("
                "'data:image/jpeg;base64,')"
            )
            expect(cards.nth(0).locator(".pdf-organize-order")).to_have_text("Output 1")
            expect(cards.nth(0).locator(".pdf-organize-source")).to_contain_text(
                "sample.pdf · Page 1"
            )

            # Keyboard-accessible reordering updates the preview and focus.
            cards.nth(2).locator('button[data-action="up"]').focus()
            page.keyboard.press("Enter")
            expect(
                page.locator("#pages .pdf-organize-page").nth(1).locator(".pdf-organize-source")
            ).to_contain_text("Page 3")
            expect(page.locator(':focus[data-action="up"]')).to_have_count(1)

            # Moving down keeps focus on the same direction when it remains available.
            cards.nth(0).locator('button[data-action="down"]').focus()
            page.keyboard.press("Enter")
            expect(
                page.locator("#pages .pdf-organize-page").nth(1).locator(".pdf-organize-source")
            ).to_contain_text("Page 1")
            expect(page.locator(':focus[data-action="down"]')).to_have_count(1)

            # Remove every page with the keyboard, then recover the original primary list.
            while cards.count() > 0:
                cards.last.locator('button[data-action="remove"]').focus()
                page.keyboard.press("Enter")
            expect(page.locator(".pdf-organize-empty")).to_be_visible()
            expect(page.locator("#submit")).to_be_disabled()
            expect(page.locator("#restore")).to_be_focused()
            page.keyboard.press("Enter")
            expect(cards).to_have_count(3)
            expect(cards.nth(0).locator(".pdf-organize-source")).to_contain_text("Page 1")

            # Inserted pages retain their source label and occupy the displayed output position.
            page.locator("#secondary").set_input_files(
                [{"name": "inserted.pdf", "mimeType": "application/pdf", "buffer": raw_pdf}]
            )
            page.locator("#insert-ranges").fill("2")
            page.locator("#insert-position").fill("2")
            page.locator("#insert").click()
            expect(cards).to_have_count(4)
            expect(cards.nth(1).locator(".pdf-organize-source")).to_contain_text(
                "inserted.pdf · Page 2"
            )
            page.wait_for_function(
                "document.querySelectorAll('#pages img')[1].getAttribute('src')?.startsWith("
                "'data:image/jpeg;base64,')"
            )

            # Dragging into the lower half of a middle row inserts after that row.
            page.set_viewport_size({"width": 1100, "height": 1500})
            page.locator("#pages").evaluate(
                "(element) => { element.style.maxHeight = 'none'; element.scrollTop = 0; }"
            )
            source_handle = (
                page.locator("#pages .pdf-organize-page")
                .nth(0)
                .locator(".pdf-organize-drag-handle")
            )
            target_card = page.locator("#pages .pdf-organize-page").nth(1)
            source_handle.scroll_into_view_if_needed()
            target_card.scroll_into_view_if_needed()
            source_box = source_handle.bounding_box()
            target_box = target_card.bounding_box()
            assert source_box and target_box
            page.mouse.move(
                source_box["x"] + source_box["width"] / 2,
                source_box["y"] + source_box["height"] / 2,
            )
            page.mouse.down()
            page.mouse.move(
                target_box["x"] + target_box["width"] / 2,
                target_box["y"] + target_box["height"] * 0.75,
            )
            expect(page.locator("#pages .pdf-organize-page.is-dragging")).to_have_count(1)
            expect(page.locator("#pages .pdf-organize-page.is-drop-target")).to_have_count(1)
            page.mouse.up()
            expect(
                page.locator("#pages .pdf-organize-page").nth(0).locator(".pdf-organize-source")
            ).to_contain_text("inserted.pdf")
            expect(
                page.locator("#pages .pdf-organize-page").nth(1).locator(".pdf-organize-source")
            ).to_contain_text("sample.pdf · Page 1")

            page.locator("#submit").click()
            assert submitted_options[-1]["pages"] == [[2, 2], [1, 1], [1, 2], [1, 3]]
        finally:
            context.close()
            browser.close()


def test_visual_pdf_page_lists_stop_before_building_excessive_cards(serve_app, settings):
    raw_pdf = _make_pdf(3)

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1100, "height": 900})
        try:
            page.route(
                "**/api/pdf/thumbnails",
                lambda route: route.fulfill(
                    status=200,
                    json={"page_count": 1001, "start": 1, "thumbnails": []},
                ),
            )
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="pdf.split"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "large.pdf", "mimeType": "application/pdf", "buffer": raw_pdf}]
            )
            expect(page.locator(".pdf-thumb-status")).to_contain_text("supports up to 1000 pages")
            expect(page.locator(".pdf-thumb-grid")).to_be_hidden()
            expect(page.locator("#ranges")).to_be_visible()
            expect(page.locator(".pdf-thumb-card")).to_have_count(0)

            page.locator('[data-tool="pdf.rotate"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "large.pdf", "mimeType": "application/pdf", "buffer": raw_pdf}]
            )
            expect(page.locator(".pdf-thumb-status")).to_contain_text("whole-document rotation")
            expect(page.locator("#degrees")).to_be_visible()
            expect(page.locator(".pdf-thumb-card")).to_have_count(0)

            page.route(
                "**/api/pdf/pages",
                lambda route: route.fulfill(status=200, json={"page_count": 1001}),
            )
            page.goto(f"{base_url}/tools/pdf-organize", wait_until="networkidle")
            page.locator("#primary").set_input_files(
                [{"name": "large.pdf", "mimeType": "application/pdf", "buffer": raw_pdf}]
            )
            expect(page.locator("#message")).to_contain_text("up to 1,000 pages")
            expect(page.locator("#pages .pdf-organize-page")).to_have_count(0)
            expect(page.locator("#submit")).to_be_disabled()
        finally:
            browser.close()


def test_pdf_organize_caps_total_output_pages_after_insertion(serve_app, settings):
    primary_pdf = _make_pdf(1000)
    secondary_pdf = _make_pdf(1)

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1100, "height": 900})
        try:
            page.goto(f"{base_url}/tools/pdf-organize", wait_until="networkidle")
            page.locator("#primary").set_input_files(
                [{"name": "primary.pdf", "mimeType": "application/pdf", "buffer": primary_pdf}]
            )
            cards = page.locator("#pages .pdf-organize-page")
            expect(cards).to_have_count(1000, timeout=15000)

            page.locator("#secondary").set_input_files(
                [{"name": "secondary.pdf", "mimeType": "application/pdf", "buffer": secondary_pdf}]
            )
            expect(page.locator("#insert-options")).to_be_visible()
            page.locator("#insert-ranges").fill("1")
            page.locator("#insert-position").fill("1001")
            page.locator("#insert").click()
            expect(page.locator("#message")).to_contain_text("up to 1,000 pages")
            expect(cards).to_have_count(1000)
        finally:
            browser.close()
