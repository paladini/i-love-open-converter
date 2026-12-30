from __future__ import annotations

import base64
import json
import re
import socket
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from io import BytesIO
from typing import TYPE_CHECKING
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

import pytest
import uvicorn
from PIL import Image

from i_love_open_converter.main import create_app
from i_love_open_converter.worker import process_one_job

if TYPE_CHECKING:
    from playwright.sync_api import FilePayload

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="install the dev group to run browser tests"
)
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright


@contextmanager
def _serve_app(settings):
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server_socket.bind(("127.0.0.1", 0))
    server_socket.listen(128)
    base_url = f"http://127.0.0.1:{server_socket.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(create_app(settings), log_level="critical"))
    thread = threading.Thread(
        target=server.run,
        kwargs={"sockets": [server_socket]},
        daemon=True,
    )
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                with urlopen(f"{base_url}/", timeout=0.5) as response:
                    if response.status == 200:
                        break
            except OSError, URLError:
                time.sleep(0.05)
        else:
            pytest.fail("The local test server did not start within 10 seconds")
        yield base_url
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        server_socket.close()


@pytest.mark.parametrize(
    ("language", "label"), [("en", "Convert to JPG"), ("pt-BR", "Converter para JPG")]
)
def test_jpg_shortcut_downloads_jpeg_by_default(settings, language, label):
    source = BytesIO()
    Image.new("RGB", (120, 80), (40, 120, 210)).save(source, "PNG")
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 360, "height": 800})
            page.goto(base_url)
            page.locator("#language").select_option(language)
            shortcut = page.locator('[data-tool="image.convert"]')
            expect(shortcut).to_contain_text(label)
            shortcut.press("Enter")
            expect(page.locator("#output-format")).to_have_value("JPEG")
            expect(page.locator("#format-target-label")).to_have_text("JPG")
            page.locator("#file-input").set_input_files(
                {"name": "photo.png", "mimeType": "image/png", "buffer": source.getvalue()}
            )
            with page.expect_response(lambda r: r.url.endswith("/api/jobs") and r.status == 202):
                page.locator("#submit-button").click()
            assert process_one_job(settings)
            with page.expect_download() as result:
                page.locator("#download-button").click()
            assert result.value.suggested_filename == "photo.jpg"
            data = result.value.path().read_bytes()
            assert data.startswith(b"\xff\xd8\xff")
            with Image.open(BytesIO(data)) as converted:
                assert converted.format == "JPEG"
                assert converted.size == (120, 80)
        finally:
            browser.close()


@pytest.mark.parametrize(
    ("language", "guide_title", "succeeded_text", "download_text"),
    [
        ("pt-BR", "O que você precisa fazer?", "Seus arquivos estão prontos.", "Baixar arquivo"),
        ("en", "What do you need to do?", "Your files are ready.", "Download file"),
    ],
)
def test_home_conversion_flow_is_usable_at_360px(
    settings, language, guide_title, succeeded_text, download_text
):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 360, "height": 900}, accept_downloads=True)
        page = context.new_page()

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                assert "image.convert" in body
                assert '"format":"GIF"' in body
                route.fulfill(
                    status=202,
                    json={
                        "job_id": "mobile-review",
                        "status_url": "/api/jobs/mobile-review",
                    },
                )
            elif request.url.endswith("/download"):
                route.fulfill(
                    status=200,
                    body=b"GIF89a",
                    headers={
                        "Content-Type": "image/gif",
                        "Content-Disposition": 'attachment; filename="review.gif"',
                    },
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "review.gif", "size_bytes": 6}],
                        "download_url": "/api/jobs/mobile-review/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator("#language").select_option(language)
            page.locator('[data-tool="image.convert"]').click()

            expect(page.locator("#first-use-title")).to_have_text(guide_title)
            expect(page.locator("#converter-title")).to_be_visible()
            expect(page.locator("#file-input")).to_be_visible()
            expect(page.locator("#output-format")).to_be_visible()
            page.locator("#output-format").select_option("GIF")
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")

            page.locator("#file-input").set_input_files(
                {"name": "source.jpg", "mimeType": "image/jpeg", "buffer": b"test image"}
            )
            page.locator("#submit-button").click()
            expect(page.locator("#job-status-text")).to_have_text(succeeded_text)
            expect(page.locator("#job-result")).to_be_visible()
            expect(page.locator("#result-name")).to_have_text("review.gif")
            download_link = page.get_by_role("link", name=download_text)
            expect(download_link).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")

            with page.expect_download() as download_info:
                download_link.click()
            assert download_info.value.suggested_filename == "review.gif"
        finally:
            context.close()
            browser.close()


@pytest.mark.parametrize(
    ("page_path", "language", "expected_message"),
    [
        (
            "/",
            "en",
            (
                "Conversions are paused: the worker is unavailable. Jobs waiting in the queue are "
                "kept on this server and will start when it returns."
            ),
        ),
        (
            "/",
            "pt-BR",
            (
                "As conversões estão pausadas: o worker está indisponível. Os jobs que aguardam na "
                "fila são mantidos neste servidor e começam quando o worker voltar."
            ),
        ),
        (
            "/tools/pdf-to-word",
            "en",
            (
                "Conversions are paused: the worker is unavailable. Jobs waiting in the queue are "
                "kept on this server and will start when it returns."
            ),
        ),
        (
            "/tools/pdf-to-word",
            "pt-BR",
            (
                "As conversões estão pausadas: o worker está indisponível. Os jobs que aguardam na "
                "fila são mantidos neste servidor e começam quando o worker voltar."
            ),
        ),
    ],
)
def test_worker_unavailable_banner_is_localized_and_clears(
    settings, page_path, language, expected_message
):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        status = {"available": False}
        page.route(
            "**/api/worker-status",
            lambda route: route.fulfill(status=200, json=status),
        )

        try:
            page.goto(f"{base_url}{page_path}", wait_until="networkidle")
            page.locator("#language").select_option(language)
            banner = page.locator("#worker-status-banner")
            expect(banner).to_have_text(expected_message)

            status["available"] = True
            expect(banner).to_be_hidden(timeout=7000)
        finally:
            context.close()
            browser.close()


def test_pdf_organize_password_revalidation_preserves_selected_sources_and_pages(settings):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page_requests = []

        def inspect_pdf(route):
            page_requests.append(route.request.post_data or "")
            route.fulfill(status=200, json={"page_count": 2})

        page.route("**/api/pdf/pages", inspect_pdf)
        try:
            page.goto(f"{base_url}/tools/pdf-organize", wait_until="networkidle")
            with page.expect_response("**/api/pdf/pages"):
                page.locator("#primary").set_input_files(
                    {"name": "primary.pdf", "mimeType": "application/pdf", "buffer": b"%PDF"}
                )
            with page.expect_response("**/api/pdf/pages"):
                page.locator("#secondary").set_input_files(
                    {"name": "secondary.pdf", "mimeType": "application/pdf", "buffer": b"%PDF"}
                )
            page.locator("#insert-ranges").fill("2")
            page.locator("#insert-position").fill("2")
            page.locator("#insert").click()
            expect(page.locator("#pages li")).to_have_count(3)
            expect(page.locator("#pages")).to_contain_text("secondary.pdf")

            with page.expect_response("**/api/pdf/pages"):
                page.locator("#primary-password").fill("updated-primary-password")
                page.locator("#primary-password").press("Tab")
            assert (
                page.locator("#secondary").evaluate("input => input.files[0]?.name")
                == "secondary.pdf"
            )
            expect(page.locator("#pages li")).to_have_count(3)
            expect(page.locator("#pages")).to_contain_text("secondary.pdf")

            with page.expect_response("**/api/pdf/pages"):
                page.locator("#secondary-password").fill("updated-secondary-password")
                page.locator("#secondary-password").press("Tab")
            expect(page.locator("#pages li")).to_have_count(3)
            expect(page.locator("#pages")).to_contain_text("secondary.pdf")
            assert len(page_requests) == 4
            assert "updated-primary-password" in page_requests[2]
            assert "updated-secondary-password" in page_requests[3]
        finally:
            browser.close()


def test_pdf_organize_replacing_secondary_protected_file_discards_old_pages_and_retries(settings):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page_requests = []
        submitted_jobs = []

        def inspect_pdf(route):
            body = route.request.post_data or ""
            page_requests.append(body)
            if 'filename="replacement.pdf"' in body:
                if "replacement-correct-password" in body:
                    route.fulfill(status=200, json={"page_count": 1})
                elif "replacement-wrong-password" in body:
                    route.fulfill(
                        status=422,
                        json={"error": {"code": "pdf_password_invalid"}},
                    )
                else:
                    route.fulfill(
                        status=422,
                        json={"error": {"code": "pdf_password_required"}},
                    )
            else:
                route.fulfill(status=200, json={"page_count": 3})

        def submit_job(route):
            submitted_jobs.append(route.request.post_data or "")
            route.fulfill(
                status=202,
                json={
                    "job_id": "organize-retry",
                    "status_url": "/api/jobs/organize-retry",
                },
            )

        page.route("**/api/pdf/pages", inspect_pdf)
        page.route("**/api/jobs", submit_job)
        page.route(
            "**/api/jobs/organize-retry",
            lambda route: route.fulfill(
                status=200,
                json={"state": "succeeded", "download_url": "/download"},
            ),
        )
        try:
            page.goto(f"{base_url}/tools/pdf-organize", wait_until="networkidle")
            with page.expect_response("**/api/pdf/pages"):
                page.locator("#primary").set_input_files(
                    {"name": "primary.pdf", "mimeType": "application/pdf", "buffer": b"%PDF"}
                )
            with page.expect_response("**/api/pdf/pages"):
                page.locator("#secondary").set_input_files(
                    {"name": "secondary-b.pdf", "mimeType": "application/pdf", "buffer": b"%PDF"}
                )
            page.locator("#insert-ranges").fill("3")
            page.locator("#insert-position").fill("2")
            page.locator("#insert").click()
            expect(page.locator("#pages li")).to_have_count(4)
            expect(page.locator("#pages")).to_contain_text("secondary-b.pdf")

            with page.expect_response("**/api/pdf/pages"):
                page.locator("#secondary").set_input_files(
                    {
                        "name": "replacement.pdf",
                        "mimeType": "application/pdf",
                        "buffer": b"%PDF",
                    }
                )
            expect(page.locator("#pages li")).to_have_count(3)
            expect(page.locator("#pages")).not_to_contain_text("secondary-b.pdf")
            expect(page.locator("#submit")).to_be_disabled()
            expect(page.locator("#message")).to_have_text("Enter this PDF password.")

            with page.expect_response("**/api/pdf/pages"):
                page.locator("#secondary-password").fill("replacement-wrong-password")
                page.locator("#secondary-password").press("Tab")
            expect(page.locator("#pages li")).to_have_count(3)
            expect(page.locator("#pages")).not_to_contain_text("secondary-b.pdf")
            expect(page.locator("#submit")).to_be_disabled()
            expect(page.locator("#message")).to_have_text(
                "The password was not accepted. Check it and try again."
            )

            with page.expect_response("**/api/pdf/pages"):
                page.locator("#secondary-password").fill("replacement-correct-password")
                page.locator("#secondary-password").press("Tab")
            expect(page.locator("#pages li")).to_have_count(3)
            expect(page.locator("#pages")).not_to_contain_text("secondary-b.pdf")
            expect(page.locator("#submit")).to_be_enabled()

            page.locator("#insert-ranges").fill("1")
            page.locator("#insert-position").fill("2")
            page.locator("#insert").click()
            expect(page.locator("#pages li")).to_have_count(4)
            expect(page.locator("#pages")).to_contain_text("replacement.pdf")
            page.locator("#submit").click()
            expect(page.locator("#message")).to_have_text("Your PDF is ready.", timeout=5000)

            assert len(page_requests) == 5
            assert "replacement-correct-password" in page_requests[-1]
            assert len(submitted_jobs) == 1
            job = submitted_jobs[0]
            assert 'filename="primary.pdf"' in job
            assert 'filename="replacement.pdf"' in job
            assert 'filename="secondary-b.pdf"' not in job
            assert '{"pages":[[1,1],[2,1],[1,2],[1,3]]}' in job
            assert "replacement-correct-password" in job
        finally:
            browser.close()


def test_home_shows_neutral_chooser_and_starter_actions(settings):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        try:
            page.goto(base_url, wait_until="networkidle")
            expect(page.locator("#first-use-title")).to_have_text("What do you need to do?")
            expect(page.locator("#converter-panel")).to_be_hidden()
            expect(page.locator(".tool-card.active")).to_have_count(0)
            expect(page.locator("#file-input")).to_be_hidden()

            page.goto(f"{base_url}/?tool=not-a-real-tool", wait_until="networkidle")
            expect(page.locator("#converter-panel")).to_be_hidden()
            expect(page.locator(".tool-card.active")).to_have_count(0)

            compress_pdf = page.locator('[data-starter-tool="pdf.compress"]')
            merge_pdf = page.locator('[data-starter-tool="pdf.merge"]')
            compress_image = page.locator('[data-starter-tool="image.compress"]')
            pdf_to_word = page.locator('.starter-action[href="/tools/pdf-to-word"]')
            for action in (compress_pdf, merge_pdf, compress_image, pdf_to_word):
                expect(action).to_be_visible()

            compress_pdf.click()
            expect(page.locator("#converter-panel")).to_be_visible()
            expect(page.locator("#converter-title")).to_have_text("Compress PDF")
            expect(page.locator("#converter-panel")).to_have_attribute("data-domain", "pdf")
            expect(page.locator("#file-input")).to_have_attribute("accept", ".pdf,application/pdf")
            expect(page.locator("#pdf-compression-profile")).to_be_visible()

            merge_pdf.click()
            expect(page.locator("#converter-title")).to_have_text("Merge PDF")
            expect(page.locator("#file-input")).to_have_js_property("multiple", True)

            compress_image.click()
            expect(page.locator("#converter-title")).to_have_text("Compress image")
            expect(page.locator("#converter-panel")).to_have_attribute("data-domain", "image")
            expect(page.locator("#file-input")).to_have_attribute("multiple", "")

            page.locator('[data-tool="pdf.compress"]').click()
            expect(page.locator("#converter-title")).to_have_text("Compress PDF")
            expect(page.locator("#converter-panel")).to_have_attribute("data-domain", "pdf")
            expect(page.locator("#file-input")).to_have_attribute("accept", ".pdf,application/pdf")
            expect(page.locator("#pdf-compression-profile")).to_be_visible()

            page.goto(f"{base_url}/?tool=pdf.compress", wait_until="networkidle")
            expect(page.locator("#converter-title")).to_have_text("Compress PDF")
            expect(page.locator("#converter-panel")).to_be_visible()
            expect(page.locator("#converter-panel")).to_have_attribute("data-domain", "pdf")
            expect(page.locator("#file-input")).to_have_attribute("accept", ".pdf,application/pdf")
            expect(page.locator("#pdf-compression-profile")).to_be_visible()

            pdf_to_word.click()
            expect(page).to_have_url(f"{base_url}/tools/pdf-to-word")
        finally:
            context.close()
            browser.close()


def test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results(settings):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        requests = []

        try:
            page.on("request", lambda request: requests.append(request.url))
            page.goto(base_url, wait_until="networkidle")
            page.locator("#language").select_option("pt-BR")
            initial_requests = list(requests)
            search = page.locator("[data-catalog-search]")

            search.fill("diminuir tamanho")
            expect(page.locator('[data-tool="pdf.compress"]')).to_be_visible()
            expect(page.locator('[data-tool="image.compress"]')).to_be_visible()
            expect(page.locator("#catalog-result-count")).to_contain_text("2")

            search.fill("juntar PDF")
            expect(page.locator('[data-tool="pdf.merge"]')).to_be_visible()
            expect(page.locator(".tool-card:visible")).to_have_count(1)

            page.locator(".category-chip[data-category='organize']").click()
            expect(page.locator(".category-chip[data-category='organize']")).to_have_attribute(
                "aria-pressed", "true"
            )
            expect(page.locator(".category-chip[data-category='all']")).to_have_attribute(
                "aria-pressed", "false"
            )
            assert page.locator(".category-chip").evaluate_all(
                "chips => chips.every(chip => ['true', 'false'].includes("
                "chip.getAttribute('aria-pressed')))"
            )
            expect(page.locator("#catalog-result-count")).to_contain_text("1")

            page.locator(".category-chip[data-category='all']").click()
            page.locator("#language").select_option("en")
            search.fill("remove background")
            expect(page.locator('[data-tool="image.remove_background"]')).to_be_visible()
            expect(page.locator(".tool-card:visible")).to_have_count(1)

            search.fill("a tool name that does not exist")
            expect(page.locator("#empty-category")).to_be_visible()
            expect(page.locator("#empty-category")).to_contain_text("No tools match")
            recovery = page.get_by_role("button", name="Clear search and filters")
            expect(recovery).to_be_visible()
            expect(page.locator("#catalog-result-count")).to_have_attribute("aria-live", "polite")

            recovery.click()
            expect(search).to_have_value("")
            expect(page.locator(".category-chip[data-category='all']")).to_have_attribute(
                "aria-pressed", "true"
            )
            expect(page.locator("#empty-category")).to_be_hidden()
            expect(page.locator(".tool-card:visible").first).to_be_visible()
            assert requests == initial_requests

            search.focus()
            page.keyboard.press("Tab")
            focused_category = page.evaluate("document.activeElement.dataset.category")
            assert focused_category == "all"
            assert page.evaluate("document.activeElement.matches(':focus-visible')")
            for _ in range(14):
                page.keyboard.press("Tab")
            assert page.evaluate("document.activeElement.classList.contains('tool-card')")
            assert page.evaluate("document.activeElement.matches(':focus-visible')")

            page.goto(base_url, wait_until="networkidle")
            for _ in range(12):
                if (
                    page.evaluate("document.activeElement?.getAttribute('data-starter-tool')")
                    == "pdf.compress"
                ):
                    break
                page.keyboard.press("Tab")
            assert (
                page.evaluate("document.activeElement?.getAttribute('data-starter-tool')")
                == "pdf.compress"
            )
            assert page.evaluate("document.activeElement.matches(':focus-visible')")
        finally:
            context.close()
            browser.close()


@pytest.mark.parametrize(
    (
        "path",
        "file_selector",
        "submit_selector",
        "download_selector",
        "operation",
        "output_name",
        "mime_type",
    ),
    [
        (
            "/tools/pdf-to-word",
            "#file",
            "#submit",
            "#download",
            "pdf.to_word",
            "editable.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            "/tools/office-to-pdf/word",
            "#office-file",
            "#office-submit",
            "#office-download",
            "office.word_to_pdf",
            "converted.pdf",
            "application/pdf",
        ),
        (
            "/tools/pdf-watermark",
            "#pdf-file",
            "#submit-button",
            "#download-link",
            "pdf.watermark",
            "marked.pdf",
            "application/pdf",
        ),
    ],
)
def test_dedicated_result_metadata_for_all_link_hooks(
    settings,
    pdf_bytes,
    path,
    file_selector,
    submit_selector,
    download_selector,
    operation,
    output_name,
    mime_type,
):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(
            viewport={"width": 1280, "height": 900}, accept_downloads=True
        )
        page = context.new_page()
        page.add_init_script("localStorage.setItem('i-love-open-converter-language', 'en')")

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                assert operation in (request.post_data or "")
                route.fulfill(
                    status=202,
                    json={"job_id": "dedicated-result", "status_url": "/api/jobs/dedicated-result"},
                )
            elif request.url.endswith("/download"):
                route.fulfill(
                    status=200,
                    body=pdf_bytes,
                    headers={
                        "Content-Type": mime_type,
                        "Content-Disposition": f'attachment; filename="{output_name}"',
                    },
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": output_name, "size_bytes": len(pdf_bytes)}],
                        "download_url": "/api/jobs/dedicated-result/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(f"{base_url}{path}", wait_until="networkidle")
            input_payload: FilePayload = (
                {
                    "name": "source.docx",
                    "mimeType": (
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    ),
                    "buffer": b"word",
                }
                if file_selector == "#office-file"
                else {"name": "source.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}
            )
            page.locator(file_selector).set_input_files(input_payload)
            if path == "/tools/pdf-watermark":
                page.locator("#continue-button").click()
                page.locator("#position").select_option("top_left")
            elif path == "/tools/pdf-to-word":
                page.locator("#ocr").check()
                page.locator("#ocr-language").select_option("por")
            page.locator(submit_selector).click()

            expect(page.locator(download_selector)).to_be_visible(timeout=10000)
            expect(page.locator("#result-filename")).to_have_text(output_name)
            expect(page.locator("#choose-another-file")).to_be_visible()
            with page.expect_download() as download_info:
                page.locator(download_selector).click()
            assert download_info.value.suggested_filename == output_name

            page.evaluate(
                "selector => { window.fileChooserRequested = false; "
                "document.querySelector(selector).click = () => { "
                "window.fileChooserRequested = true; }; }",
                file_selector,
            )
            page.locator("#choose-another-file").click()
            assert page.evaluate("window.fileChooserRequested")
            if path == "/tools/pdf-to-word":
                expect(page.locator("#ocr")).to_be_checked()
                expect(page.locator("#ocr-language")).to_have_value("por")
            elif path == "/tools/pdf-watermark":
                expect(page.locator("#position")).to_have_value("top_left")
        finally:
            context.close()
            browser.close()


def test_dedicated_tool_completion_and_retry(settings, pdf_bytes):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script("localStorage.setItem('i-love-open-converter-language', 'en')")
        submissions = 0
        failure_polls = 0

        def stub_job_api(route):
            nonlocal submissions, failure_polls
            request = route.request
            if request.method == "POST":
                submissions += 1
                job_id = "failed-job" if submissions == 1 else "retry-job"
                route.fulfill(
                    status=202, json={"job_id": job_id, "status_url": f"/api/jobs/{job_id}"}
                )
            elif request.url.endswith("/download"):
                route.fulfill(
                    status=200,
                    body=b"PK",
                    headers={"Content-Disposition": 'attachment; filename="editable.docx"'},
                )
            elif "failed-job" in request.url:
                failure_polls += 1
                state = (
                    "queued"
                    if failure_polls == 1
                    else "processing"
                    if failure_polls == 2
                    else "failed"
                )
                route.fulfill(
                    status=200, json={"state": state, "error": {"code": "conversion_failed"}}
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "editable.docx", "size_bytes": 2}],
                        "download_url": "/api/jobs/retry-job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(f"{base_url}/tools/pdf-to-word", wait_until="networkidle")
            page.locator("#file").set_input_files(
                {"name": "source.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}
            )
            page.locator("#ocr").check()
            page.locator("#ocr-language").select_option("por")
            status = page.locator("#message")
            expect(status).to_have_attribute("role", "status")
            expect(status).to_have_attribute("aria-live", "polite")

            page.locator("#submit").click()
            expect(status).to_contain_text("Queued")
            expect(status).to_contain_text("Converting", timeout=5000)
            expect(page.locator("#submit")).to_be_enabled(timeout=10000)
            expect(status).not_to_have_text("")
            assert page.locator("#file").evaluate("input => input.files[0].name") == "source.pdf"
            expect(page.locator("#ocr")).to_be_checked()
            expect(page.locator("#ocr-language")).to_have_value("por")

            page.locator("#submit").click()
            expect(page.locator("#download")).to_be_visible(timeout=10000)
            expect(page.locator("#result-filename")).to_have_text("editable.docx")
            expect(page.locator("#ocr")).to_be_checked()
            expect(page.locator("#ocr-language")).to_have_value("por")
        finally:
            context.close()
            browser.close()


def test_dedicated_tool_queued_processing_and_failure_states(settings, pdf_bytes):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script("localStorage.setItem('i-love-open-converter-language', 'en')")
        polls = 0

        def stub_job_api(route):
            nonlocal polls
            request = route.request
            if request.method == "POST":
                route.fulfill(
                    status=202, json={"job_id": "state-job", "status_url": "/api/jobs/state-job"}
                )
            else:
                polls += 1
                state = "queued" if polls == 1 else "processing" if polls == 2 else "failed"
                route.fulfill(
                    status=200, json={"state": state, "error": {"code": "conversion_failed"}}
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(f"{base_url}/tools/pdf-to-word", wait_until="networkidle")
            page.locator("#file").set_input_files(
                {"name": "retry.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}
            )
            status = page.locator("#message")
            expect(status).to_have_attribute("role", "status")
            expect(status).to_have_attribute("aria-live", "polite")
            page.locator("#submit").click()
            expect(status).to_contain_text("Queued")
            expect(status).to_contain_text("Converting", timeout=5000)
            expect(page.locator("#submit")).to_be_enabled(timeout=10000)
            expect(status).not_to_have_text("")
            assert page.locator("#file").evaluate("input => input.files[0].name") == "retry.pdf"
            expect(page.locator("#download")).to_be_hidden()
        finally:
            context.close()
            browser.close()


def test_pdf_compression_profile_is_localized_and_submitted(settings, pdf_bytes):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                assert '"profile":"extreme"' in body
                route.fulfill(
                    status=202,
                    json={
                        "job_id": "compression-profile",
                        "status_url": "/api/jobs/compression-profile",
                    },
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "compressed.pdf", "size_bytes": 100}],
                        "download_url": "/api/jobs/compression-profile/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="pdf.compress"]').click()
            profile = page.locator("#pdf-compression-profile")
            expect(profile).to_be_visible()
            expect(profile).to_have_value("lossless")
            expect(profile.locator('option[value="lossless"]')).to_have_text("Lossless")
            page.locator("#language").select_option("pt-BR")
            expect(page.locator('[data-option="pdf-compression-profile"] span')).to_have_text(
                "Perfil de compressão"
            )
            expect(profile.locator('option[value="recommended"]')).to_have_text("Recomendado")
            page.locator("#language").select_option("en")
            profile.select_option("extreme")
            page.locator("#file-input").set_input_files(
                {"name": "source.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}
            )
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
        finally:
            context.close()
            browser.close()


def test_pdf_page_number_selection_options_and_errors_in_browser(settings, pdf_bytes):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script(
            """
            localStorage.setItem("i-love-open-converter-language", "en");
            window.__pageNumberOptions = [];
            const originalFetch = window.fetch.bind(window);
            window.fetch = async (input, init) => {
              if (String(input) === "/api/jobs" && init?.method === "POST") {
                window.__pageNumberOptions.push(JSON.parse(init.body.get("options")));
                if (window.__pageNumberOptions.length < 3) {
                  const errorPayload = {error:{code:"page_range_out_of_bounds",page_count:2}};
                  return new Response(JSON.stringify(errorPayload), {
                    status: 422,
                    headers: {"Content-Type": "application/json"},
                  });
                }
                const job = {job_id:"page-numbers",status_url:"/api/jobs/page-numbers"};
                return new Response(JSON.stringify(job), {
                  status: 202,
                  headers: {"Content-Type": "application/json"},
                });
              }
              if (String(input) === "/api/jobs/page-numbers") {
                return new Response(JSON.stringify({
                  state:"succeeded",
                  files:[{name:"numbered.pdf",size_bytes:100}],
                  download_url:"/api/jobs/page-numbers/download",
                }), {headers:{"Content-Type":"application/json"}});
              }
              return originalFetch(input, init);
            };
            """
        )

        try:
            page.goto(f"{base_url}/tools/pdf-page-numbers", wait_until="networkidle")
            page.locator("#pdf-file").set_input_files(
                {"name": "source.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}
            )
            page.locator("#continue-button").click()
            expect(page.locator("#options-step")).to_be_visible()
            expect(page.locator("#page-range-options")).to_be_hidden()
            expect(page.locator("#skip-first-option")).to_be_hidden()

            page.locator("#page-selection").select_option("range")
            expect(page.locator("#page-range-options")).to_be_visible()
            page.locator("#range-start").fill("1")
            page.locator("#range-end").fill("3")
            page.locator("#start").fill("7")
            page.locator("#facing-pages").check()
            page.locator("#submit-button").click()
            expect(page.locator("#form-error")).to_have_text(
                "The selection exceeds this 2-page PDF. Adjust the range "
                "or number of pages to skip."
            )

            page.locator("#language").select_option("pt-BR")
            page.locator("#page-selection").select_option("skip_first")
            expect(page.locator("#page-range-options")).to_be_hidden()
            expect(page.locator("#skip-first-option")).to_be_visible()
            page.locator("#skip-first").fill("2")
            page.locator("#start").fill("9")
            page.locator("#submit-button").click()
            expect(page.locator("#form-error")).to_have_text(
                "A seleção excede o PDF, que tem 2 páginas. "
                "Ajuste o intervalo ou a quantidade a pular."
            )

            page.locator("#language").select_option("en")
            page.locator("#page-selection").select_option("all")
            expect(page.locator("#skip-first-option")).to_be_hidden()
            page.locator("#facing-pages").uncheck()
            page.locator("#submit-button").click()
            expect(page.locator("#download-link")).to_be_visible(timeout=5000)

            options = page.evaluate("window.__pageNumberOptions")
            assert options[0]["page_selection"] == "range"
            assert options[0]["range_start"] == 1 and options[0]["range_end"] == 3
            assert options[0]["start"] == 7 and options[0]["facing_pages"] is True
            assert "skip_first" not in options[0]
            assert options[1]["page_selection"] == "skip_first"
            assert options[1]["skip_first"] == 2 and options[1]["start"] == 9
            assert options[1]["facing_pages"] is True
            assert "range_start" not in options[1] and "range_end" not in options[1]
            assert options[2]["page_selection"] == "all"
            assert options[2]["facing_pages"] is False
            assert "range_start" not in options[2] and "skip_first" not in options[2]
        finally:
            context.close()
            browser.close()


def test_pdf_compression_accepts_multiple_files_in_selection_order(settings, pdf_bytes):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                assert body.count('name="files"') == 2
                route.fulfill(
                    status=202,
                    json={
                        "job_id": "compression-batch",
                        "status_url": "/api/jobs/compression-batch",
                    },
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "converted-files.zip", "size_bytes": 200}],
                        "download_url": "/api/jobs/compression-batch/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="pdf.compress"]').click()
            file_input = page.locator("#file-input")
            assert file_input.evaluate("input => input.multiple")
            file_input.set_input_files(
                [
                    {"name": "first.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes},
                    {"name": "second.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes},
                ]
            )
            expect(page.locator("#selected-file-name li").nth(0)).to_contain_text("first.pdf")
            expect(page.locator("#selected-file-name li").nth(1)).to_contain_text("second.pdf")
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
        finally:
            context.close()
            browser.close()


def test_certificate_signing_report_is_localized_safe_and_mobile_friendly(settings):
    report = {
        "version": 1,
        "signature_count": 1,
        "signatures": [
            {
                "field_name": '<img src=x onerror="alert(1)">',
                "signer": "<script>alert(1)</script>",
                "integrity": "intact",
                "coverage": "entire_file",
                "changes_since_signature": "none_detected",
                "trust": "not_evaluated",
                "certificate_validity": "valid_at_processing_time",
                "docmdp_status": "not_applicable",
            }
        ],
        "trust": "not_evaluated",
    }

    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 360, "height": 900})
        page = context.new_page()

        def stub_job_api(route):
            request_url = route.request.url
            if route.request.method == "POST":
                assert "pdf.sign_certificate" in (route.request.post_data or "")
                route.fulfill(
                    status=202,
                    json={
                        "job_id": "signature-ui",
                        "status_url": "/api/jobs/signature-ui",
                    },
                )
            elif request_url.endswith("/signature-report"):
                route.fulfill(status=200, json=report, headers={"Cache-Control": "no-store"})
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "download_url": "/api/jobs/signature-ui/download",
                        "signature_report_url": "/api/jobs/signature-ui/signature-report",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(f"{base_url}/tools/pdf-sign-certificate", wait_until="networkidle")
            page.locator("#file").set_input_files(
                {"name": "document.pdf", "mimeType": "application/pdf", "buffer": b"pdf"}
            )
            page.locator("#certificate").set_input_files(
                {
                    "name": "signer.p12",
                    "mimeType": "application/x-pkcs12",
                    "buffer": b"pfx",
                }
            )
            page.locator("#password").fill("temporary-passphrase")
            page.locator("#submit").click()
            expect(page.locator("#report")).to_be_visible(timeout=10000)
            expect(page.locator("#download")).to_be_visible()
            expect(page.locator("#report-download")).to_be_visible()
            expect(page.locator("#signature-list")).to_contain_text(
                '<img src=x onerror="alert(1)">'
            )
            expect(page.locator("#signature-list")).to_contain_text("<script>alert(1)</script>")
            assert page.locator("#signature-list img, #signature-list script").count() == 0
            page.locator("#language").select_option("pt-BR")
            expect(page.locator("#report-summary")).to_contain_text(
                "A nova assinatura está íntegra"
            )
            assert page.locator("html").get_attribute("lang") == "pt-BR"
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert page.locator("#password").input_value() == ""
        finally:
            context.close()
            browser.close()


def test_certificate_upload_api_errors_use_the_selected_language(settings):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 900})

        def reject_upload(route):
            route.fulfill(
                status=415,
                json={
                    "error": {
                        "code": "unsupported_format",
                        "message": "Envie um certificado PKCS#12 válido.",
                    }
                },
            )

        try:
            page.route("**/api/jobs", reject_upload)
            page.goto(f"{base_url}/tools/pdf-sign-certificate", wait_until="networkidle")
            page.locator("#file").set_input_files(
                {"name": "document.pdf", "mimeType": "application/pdf", "buffer": b"pdf"}
            )
            page.locator("#certificate").set_input_files(
                {
                    "name": "signer.p12",
                    "mimeType": "application/x-pkcs12",
                    "buffer": b"pfx",
                }
            )
            page.locator("#submit").click()
            expect(page.locator("#message")).to_have_text(
                "Use a PDF and a PKCS#12 certificate (.p12 or .pfx)."
            )
        finally:
            browser.close()


def test_existing_text_editor_supports_mobile_selection_queue_and_output_review(settings):
    image_buffer = BytesIO()
    Image.new("RGB", (320, 220), "white").save(image_buffer, format="PNG")
    preview_png = image_buffer.getvalue()
    preview_base64 = base64.b64encode(preview_png).decode("ascii")
    runs_by_page = {
        1: [
            {
                "index": 0,
                "text": "Replace 1",
                "rectangle": [0.12, 0.2, 0.48, 0.3],
                "can_delete": True,
                "can_replace": True,
                "reason": None,
            }
        ],
        2: [
            {
                "index": 0,
                "text": "Replace 2",
                "rectangle": [0.12, 0.2, 0.48, 0.3],
                "can_delete": True,
                "can_replace": True,
                "reason": None,
            }
        ],
        3: [
            {
                "index": 0,
                "text": "Hidden signature",
                "rectangle": [0.12, 0.2, 0.48, 0.3],
                "can_delete": False,
                "can_replace": False,
                "reason": "signature_state_unknown",
            }
        ],
    }

    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 360, "height": 900})
        page = context.new_page()
        page.add_init_script(
            """window.deferNextTextRuns = false; window.releaseTextRuns = null;
            const nativeFetch = window.fetch.bind(window);
            window.fetch = async (resource, options) => {
              const url = typeof resource === 'string' ? resource : resource.url;
              if (url.endsWith('/api/pdf/text-runs') && window.deferNextTextRuns) {
                window.deferNextTextRuns = false;
                await new Promise(resolve => { window.releaseTextRuns = resolve; });
              }
              return nativeFetch(resource, options);
            };"""
        )

        def stub_pdf_inspection(route):
            if route.request.url.endswith("/pages"):
                route.fulfill(status=200, json={"page_count": 3})
            else:
                route.fulfill(status=200, body=preview_png, headers={"Content-Type": "image/png"})

        def selected_page(route):
            match = re.search(r'name="page"\r\n\r\n(\d+)', route.request.post_data or "")
            assert match
            return int(match.group(1))

        def stub_text_runs(route):
            page_number = selected_page(route)
            route.fulfill(
                status=200,
                json={
                    "status": "unsupported" if page_number == 3 else "editable",
                    "reason": "signature_state_unknown" if page_number == 3 else None,
                    "page": page_number,
                    "page_count": 3,
                    "page_size": [320, 220],
                    "preview": preview_base64,
                    "runs": runs_by_page[page_number],
                },
                headers={"Cache-Control": "no-store"},
            )

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                assert "pdf.edit_text" in body
                assert "rectangle" not in body
                route.fulfill(
                    status=202,
                    json={"job_id": "text-review", "status_url": "/api/jobs/text-review"},
                )
            elif "/preview?" in request.url:
                route.fulfill(status=200, body=preview_png, headers={"Content-Type": "image/png"})
            elif request.url.endswith("/download"):
                route.fulfill(
                    status=200,
                    body=b"%PDF-mock",
                    headers={"Content-Type": "application/pdf"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={"state": "succeeded", "download_url": "/api/jobs/text-review/download"},
                )

        try:
            page.route("**/api/pdf/pages", stub_pdf_inspection)
            page.route("**/api/pdf/preview", stub_pdf_inspection)
            page.route("**/api/pdf/text-runs", stub_text_runs)
            page.route("**/api/jobs**", stub_job_api)
            page.goto(f"{base_url}/tools/pdf-edit", wait_until="networkidle")
            page.locator("#file").set_input_files(
                {"name": "source.pdf", "mimeType": "application/pdf", "buffer": b"pdf"}
            )
            expect(page.locator("#editor")).to_be_visible()
            page.locator("#mode-existing-text").click()
            expect(page.locator("#text-run-list")).to_contain_text("Replace 1")
            page.locator("#text-run-list button").first.click()
            page.locator("#replacement-text").fill("Changed")
            page.locator("#queue-replacement").click()
            expect(page.locator("#pending-text-edits li")).to_have_count(1)
            page.evaluate("window.deferNextTextRuns = true")
            page.locator("#next").click()
            expect(page.locator("#text-run-list button")).to_have_count(0)
            expect(page.locator("#queue-replacement")).to_be_disabled()
            expect(page.locator("#queue-removal")).to_be_disabled()
            assert page.evaluate("window.releaseTextRuns !== null") is True
            page.evaluate("window.releaseTextRuns()")
            expect(page.locator("#text-run-list")).to_contain_text("Replace 2")
            page.locator("#text-run-list button").first.click()
            page.locator("#queue-removal").click()
            expect(page.locator("#pending-text-edits li")).to_have_count(2)
            page.locator("#next").click()
            expect(page.locator("#text-edit-message")).to_contain_text(
                "The PDF signature state could not be confirmed"
            )
            expect(page.locator("#text-run-list button").first).to_be_disabled()
            page.locator("#language").select_option("pt-BR")
            expect(page.locator("#text-edit-message")).to_contain_text(
                "Não foi possível confirmar se este PDF contém assinaturas digitais"
            )
            page.locator("#language").select_option("en")
            page.locator("#previous").click()
            page.evaluate("window.deferNextTextRuns = true")
            page.locator("#mode-add-content").click()
            page.locator("#mode-existing-text").click()
            assert page.evaluate("window.releaseTextRuns !== null") is True
            page.locator("#mode-add-content").click()
            expect(page.locator("#text-run-overlay")).to_be_hidden()
            assert page.locator(".text-run-hitbox").count() == 0
            page.evaluate("window.releaseTextRuns()")
            page.evaluate(
                """const language = document.querySelector('#language');
                language.value = 'pt-BR';
                language.dispatchEvent(new Event('change'));"""
            )
            expect(page.locator("#text-run-overlay")).to_be_hidden()
            assert page.locator(".text-run-hitbox").count() == 0
            page.evaluate(
                """const language = document.querySelector('#language');
                language.value = 'en';
                language.dispatchEvent(new Event('change'));"""
            )
            page.locator("#mode-existing-text").click()
            expect(page.locator("#text-run-list")).to_contain_text("Replace 2")
            page.locator("#apply-text-edits").click()
            expect(page.locator("#review-text")).to_contain_text("Review each changed page")
            expect(page.locator("#download")).to_be_hidden()
            page.locator("#language").select_option("pt-BR")
            expect(page.locator("#review-text")).to_contain_text(
                "Revise cada página alterada antes de baixar"
            )
            expect(page.locator("#text-run-overlay")).to_be_hidden()
            assert page.locator(".text-run-hitbox").count() == 0
            page.locator("#next").click()
            expect(page.locator("#review-text")).to_contain_text(
                "Todas as páginas alteradas estão prontas"
            )
            expect(page.locator("#download")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert page.locator("#kind").count() == 1
        finally:
            context.close()
            browser.close()


def test_pdf_rotation_batch_preserves_selection_order(settings, pdf_bytes):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                assert '"degrees":"180"' in body
                assert body.count('name="files"') == 2
                route.fulfill(
                    status=202,
                    json={"job_id": "rotation-batch", "status_url": "/api/jobs/rotation-batch"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "converted-files.zip", "size_bytes": 200}],
                        "download_url": "/api/jobs/rotation-batch/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="pdf.rotate"]').click()
            file_input = page.locator("#file-input")
            assert file_input.evaluate("input => input.multiple")
            page.locator("#degrees").select_option("180")
            file_input.set_input_files(
                [
                    {"name": "first.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes},
                    {"name": "second.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes},
                ]
            )
            expect(page.locator("#selected-file-name li").nth(0)).to_contain_text("first.pdf")
            expect(page.locator("#selected-file-name li").nth(1)).to_contain_text("second.pdf")
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
        finally:
            context.close()
            browser.close()


@pytest.mark.parametrize(
    ("tool", "operation"),
    [
        ("html-to-pdf", "html.to_pdf"),
        ("html-to-image", "html.to_image"),
    ],
)
@pytest.mark.parametrize("language", ["pt-BR", "en"])
def test_public_url_conversion_controls_are_usable_at_360px(settings, tool, operation, language):
    done_text = (
        "Seu PDF est\u00e1 pronto."
        if operation == "html.to_pdf" and language == "pt-BR"
        else "Your PDF is ready."
        if operation == "html.to_pdf"
        else "Suas imagens est\u00e3o prontas."
        if language == "pt-BR"
        else "Your images are ready."
    )
    with (
        _serve_app(replace(settings, allow_url_capture=True)) as base_url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 360, "height": 800})
        page = context.new_page()

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                assert operation in body
                assert "https://public.example/guide" in body
                route.fulfill(
                    status=202,
                    json={"job_id": "url-review", "status_url": "/api/jobs/url-review"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "converted-result.pdf", "size_bytes": 12}],
                        "download_url": "/api/jobs/url-review/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(f"{base_url}/tools/{tool}", wait_until="networkidle")
            page.locator("#language").select_option(language)
            page.locator('input[name="source-mode"][value="url"]').check()
            expect(page.locator("#url")).to_be_visible()
            expect(page.locator("#file")).to_be_hidden()
            page.locator("#url").fill("https://public.example/guide")
            if operation == "html.to_image":
                page.locator("#format").select_option("svg")
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            page.locator("#submit").click()
            expect(page.locator("#message")).to_have_text(done_text, timeout=5000)
            expect(page.locator("#download")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
        finally:
            context.close()
            browser.close()


def test_studio_workspace_switches_domain_theme_and_renders_visual_file_cards(settings, pdf_bytes):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        try:
            page.goto(base_url, wait_until="networkidle")
            panel = page.locator("#converter-panel")
            expect(panel).to_have_attribute("data-domain", "image")
            expect(page.locator("#active-domain-pill")).to_have_text("Images")

            page.locator('[data-tool="pdf.merge"]').click()
            expect(panel).to_have_attribute("data-domain", "pdf")
            expect(page.locator("#active-domain-pill")).to_have_text("PDF")

            page.locator("#file-input").set_input_files(
                [
                    {"name": "alpha.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes},
                    {"name": "beta.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes},
                ]
            )
            cards = page.locator("#selected-file-name li")
            expect(cards).to_have_count(2)
            expect(cards.nth(0).locator(".file-card-badge")).to_have_text("PDF")
            expect(cards.nth(0)).to_contain_text("alpha.pdf")
            expect(page.locator("#add-more-files")).to_be_visible()

            cards.nth(0).locator("[data-remove-index]").click()
            expect(cards).to_have_count(1)
            expect(cards.nth(0)).to_contain_text("beta.pdf")

            search = page.locator("[data-catalog-search]")
            expect(search).to_be_visible()
            search.fill("Markdown")
            visible_cards = page.locator(".tool-card:visible")
            expect(visible_cards).to_have_count(1)
            expect(visible_cards.first).to_contain_text("Markdown")
        finally:
            context.close()
            browser.close()


def test_dedicated_tool_page_supports_dropzone_shell_and_brand_asset(settings, pdf_bytes):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        try:
            page.goto(f"{base_url}/tools/pdf-to-markdown", wait_until="networkidle")
            brand_mark = page.locator(".brand-mark img")
            expect(brand_mark).to_be_visible()
            expect(brand_mark).to_have_attribute("src", "/static/brand/mark.png")
            assert page.evaluate("Boolean(window.__ilovepdfDropzoneReady)")
        finally:
            context.close()
            browser.close()


def test_pdf_watermark_dropzone_rejects_invalid_files_without_duplicate_changes(settings):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        try:
            page.goto(f"{base_url}/tools/pdf-watermark", wait_until="networkidle")
            page.evaluate(
                """() => {
                  const input = document.querySelector('#pdf-file');
                  window.pdfInputChanges = 0;
                  input.addEventListener('change', () => { window.pdfInputChanges += 1; });
                  const drop = (file) => {
                    const transfer = new DataTransfer();
                    transfer.items.add(file);
                    document.querySelector('.pdf-upload').dispatchEvent(new DragEvent('drop', {
                      bubbles: true, cancelable: true, dataTransfer: transfer,
                    }));
                  };
                  drop(new File(['image'], 'wrong.png', { type: 'image/png' }));
                }"""
            )
            expect(page.locator("#continue-button")).to_be_disabled()
            assert page.locator("#pdf-file").evaluate("input => input.files.length") == 0
            assert page.evaluate("window.pdfInputChanges") == 0

            page.evaluate(
                """() => {
                  const transfer = new DataTransfer();
                  transfer.items.add(new File(
                    ['%PDF-1.4'], 'source.pdf', { type: 'application/pdf' },
                  ));
                  document.querySelector('.pdf-upload').dispatchEvent(new DragEvent('drop', {
                    bubbles: true, cancelable: true, dataTransfer: transfer,
                  }));
                }"""
            )
            expect(page.locator("#continue-button")).to_be_enabled()
            assert (
                page.locator("#pdf-file").evaluate("input => input.files[0].name") == "source.pdf"
            )
            assert page.evaluate("window.pdfInputChanges") == 1
        finally:
            browser.close()


def test_generic_dropzone_respects_file_input_accept(settings):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        try:
            page.goto(f"{base_url}/tools/html-to-pdf", wait_until="networkidle")
            page.evaluate(
                """() => {
                  const transfer = new DataTransfer();
                  transfer.items.add(new File(['image'], 'wrong.png', { type: 'image/png' }));
                  document.querySelector('.pdf-upload').dispatchEvent(new DragEvent('drop', {
                    bubbles: true, cancelable: true, dataTransfer: transfer,
                  }));
                }"""
            )
            assert page.locator("#file").evaluate("input => input.files.length") == 0

            page.evaluate(
                """() => {
                  const transfer = new DataTransfer();
                  transfer.items.add(new File(
                    ['<p>source</p>'], 'source.html', { type: 'text/html' },
                  ));
                  document.querySelector('.pdf-upload').dispatchEvent(new DragEvent('drop', {
                    bubbles: true, cancelable: true, dataTransfer: transfer,
                  }));
                }"""
            )
            assert page.locator("#file").evaluate("input => input.files[0].name") == "source.html"
        finally:
            browser.close()


def test_pdf_compare_choose_another_resets_both_inputs(settings, pdf_bytes):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                route.fulfill(
                    status=202,
                    json={"job_id": "compare-result", "status_url": "/api/jobs/compare-result"},
                )
            elif request.url.endswith("/download"):
                route.fulfill(
                    status=200,
                    body='<p id="summary">No differences</p>',
                    headers={"Content-Type": "text/html"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "comparison.html", "size_bytes": 17}],
                        "download_url": "/api/jobs/compare-result/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(f"{base_url}/tools/pdf-compare", wait_until="networkidle")
            page.locator("#before").set_input_files(
                {"name": "before.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}
            )
            page.locator("#after").set_input_files(
                {"name": "after.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}
            )
            page.locator("#submit").click()
            expect(page.locator("#download")).to_be_visible(timeout=10000)
            choose_again = page.locator("#choose-another-file")
            expect(choose_again).to_have_text("Choose both PDFs again")

            with page.expect_file_chooser():
                choose_again.click()

            assert page.locator("#before").evaluate("input => input.files.length") == 0
            assert page.locator("#after").evaluate("input => input.files.length") == 0
        finally:
            browser.close()


def test_guided_completion_responsive_and_local(settings):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        requests = []

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                route.fulfill(
                    status=202,
                    json={
                        "job_id": "responsive-result",
                        "status_url": "/api/jobs/responsive-result",
                    },
                )
            elif request.url.endswith("/download"):
                route.fulfill(
                    status=200,
                    body=b"%PDF-1.4 result",
                    headers={
                        "Content-Type": "application/pdf",
                        "Content-Disposition": 'attachment; filename="converted.pdf"',
                    },
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "converted.pdf", "size_bytes": 15}],
                        "download_url": "/api/jobs/responsive-result/download",
                    },
                )

        try:
            page.on(
                "request", lambda request: requests.append((request.url, request.resource_type))
            )
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            for width in (360, 1280):
                page.set_viewport_size({"width": width, "height": 900})
                expect(page.locator("#first-use-title")).to_be_visible()
                for action in page.locator(".starter-action").all():
                    expect(action).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")

            page.goto(f"{base_url}/tools/office-to-pdf/word", wait_until="networkidle")
            page.locator("#office-file").set_input_files(
                {
                    "name": "source.docx",
                    "mimeType": (
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    ),
                    "buffer": b"source document",
                }
            )
            page.locator("#office-submit").click()
            expect(page.locator("#office-download")).to_be_visible(timeout=10000)
            expect(page.locator("#result-filename")).to_have_text("converted.pdf")
            expect(page.locator("#next-tools-bar .next-tool-pill").first).to_be_visible()

            for width in (360, 1280):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
                actions = [page.locator("#office-download"), page.locator("#choose-another-file")]
                actions.extend(page.locator("#next-tools-bar .next-tool-pill").all())
                assert len(actions) <= 6
                for action in actions:
                    action.scroll_into_view_if_needed()
                    expect(action).to_be_visible()
                    bounds = action.bounding_box()
                    assert bounds is not None
                    assert bounds["x"] >= 0
                    assert bounds["x"] + bounds["width"] <= width
                    assert bounds["height"] >= 40

            local_resource_types = {"stylesheet", "script", "font", "image"}
            loaded_assets = [(url, kind) for url, kind in requests if kind in local_resource_types]
            assert any(kind == "stylesheet" for _, kind in loaded_assets)
            assert any(kind == "script" for _, kind in loaded_assets)
            origin = urlsplit(base_url).netloc
            assert all(urlsplit(url).netloc == origin for url, _ in loaded_assets)
        finally:
            context.close()
            browser.close()


def test_full_guided_tool_journey(settings, pdf_bytes):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 360, "height": 900}, accept_downloads=True)
        page = context.new_page()
        page.add_init_script("localStorage.setItem('i-love-open-converter-language', 'pt-BR')")
        requests = []
        jobs = {}

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                if "pdf.compress" in body:
                    assert "recommended" in body
                    job_id = "journey-compress"
                elif "pdf.watermark" in body:
                    job_id = "journey-watermark"
                else:
                    raise AssertionError(f"Unexpected operation submission: {body[:300]}")
                jobs[job_id] = {
                    "state": "succeeded",
                    "files": [
                        {
                            "name": "optimized.pdf" if "compress" in job_id else "watermarked.pdf",
                            "size_bytes": len(pdf_bytes),
                        }
                    ],
                    "download_url": f"/api/jobs/{job_id}/download",
                }
                route.fulfill(
                    status=202, json={"job_id": job_id, "status_url": f"/api/jobs/{job_id}"}
                )
                return

            job_id = request.url.split("/api/jobs/", 1)[1].split("/", 1)[0]
            if request.url.endswith("/download"):
                if job_id == "journey-watermark" and request.resource_type == "fetch":
                    route.fulfill(status=503, json={"error": "simulated local handoff failure"})
                else:
                    filename = (
                        "optimized.pdf" if job_id == "journey-compress" else "watermarked.pdf"
                    )
                    route.fulfill(
                        status=200,
                        body=pdf_bytes,
                        headers={
                            "Content-Type": "application/pdf",
                            "Content-Disposition": f'attachment; filename="{filename}"',
                        },
                    )
                return
            route.fulfill(status=200, json=jobs[job_id])

        try:
            page.on(
                "request", lambda request: requests.append((request.url, request.resource_type))
            )
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            expect(page.locator("#first-use-title")).to_be_visible()
            expect(page.locator(".starter-action")).to_have_count(4)
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")

            page.locator('[data-starter-tool="pdf.compress"]').click()
            expect(page.locator("#converter-title")).to_have_text("Comprimir PDF")
            request_count = len(requests)
            search = page.locator("[data-catalog-search]")
            search.fill("diminuir tamanho")
            expect(page.locator('[data-tool="pdf.compress"]')).to_be_visible()
            page.locator("#language").select_option("en")
            search.fill("reduce pdf size")
            expect(page.locator('[data-tool="pdf.compress"]')).to_be_visible()
            expect(page.locator("#catalog-result-count")).to_contain_text("1")
            search.fill("no matching converter exists")
            expect(page.locator("#empty-category")).to_be_visible()
            page.get_by_role("button", name="Clear search and filters").click()
            expect(search).to_have_value("")
            expect(page.locator(".category-chip[data-category='all']")).to_have_attribute(
                "aria-pressed", "true"
            )
            assert len(requests) == request_count

            page.locator('[data-tool="pdf.compress"]').click()
            expect(page.locator("#converter-title")).to_have_text("Compress PDF")
            expect(page.locator("#converter-panel")).to_have_attribute("data-domain", "pdf")
            expect(page.locator("#file-input")).to_have_attribute("accept", ".pdf,application/pdf")
            page.locator("#pdf-compression-profile").select_option("recommended")
            page.locator("#file-input").set_input_files(
                {"name": "source.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}
            )
            page.locator("#submit-button").click()
            expect(page.locator("#job-status-text")).to_have_text("Your files are ready.")
            expect(page.locator("#download-button")).to_be_visible()
            expect(page.locator("#result-name")).to_have_text("optimized.pdf")
            expect(page.locator("#reset-button")).to_be_visible()
            expect(page.locator("#reset-button")).to_have_text("Convert another file")
            expect(page.locator('#next-tools-bar [data-next-tool="pdf.watermark"]')).to_be_visible()

            for width in (360, 1280):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
                for action in (
                    page.locator("#download-button"),
                    page.locator('#next-tools-bar [data-next-tool="pdf.watermark"]'),
                ):
                    action.scroll_into_view_if_needed()
                    expect(action).to_be_visible()
                    bounds = action.bounding_box()
                    assert bounds and bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= width

            page.locator('#next-tools-bar [data-next-tool="pdf.watermark"]').click()
            expect(page).to_have_url(f"{base_url}/tools/pdf-watermark")
            expect(page.locator("#pdf-file-name")).to_have_text("optimized.pdf", timeout=10000)
            assert page.evaluate("window.ToolChaining.consumeHandoff().then(file => file === null)")
            page.locator("#continue-button").click()
            expect(page.locator("#options-step")).to_be_visible()
            page.locator("#watermark-text").fill("Review copy")
            page.locator("#submit-button").click()
            expect(page.locator("#job-message")).to_have_text("Seu PDF está pronto.")
            expect(page.locator("#download-link")).to_be_visible()
            expect(page.locator("#result-filename")).to_have_text("watermarked.pdf")

            for width in (360, 1280):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
                page.locator("#choose-another-file").scroll_into_view_if_needed()
                expect(page.locator("#choose-another-file")).to_be_visible()

            page.locator('#next-tools-bar [data-next-tool="pdf.compress"]').click()
            expect(page.locator("#next-tools-bar .next-tool-manual-fallback")).to_contain_text(
                "Não foi possível transferir o arquivo automaticamente"
            )
            manual_link = page.locator("#next-tools-bar .next-tool-manual-link")
            expect(manual_link).to_have_attribute("href", "/?tool=pdf.compress")
            expect(page.locator("#next-tools-bar .next-tool-manual-fallback")).to_have_attribute(
                "role", "status"
            )
            expect(manual_link).to_be_focused()
            expect(page.locator("#download-link")).to_be_visible()
            assert page.url == f"{base_url}/tools/pdf-watermark"
            with page.expect_download() as download_info:
                page.locator("#download-link").click()
            assert download_info.value.suggested_filename == "watermarked.pdf"

            origin = urlsplit(base_url).netloc
            assert all(urlsplit(url).netloc == origin for url, _ in requests)
        finally:
            context.close()
            browser.close()


def test_scan_to_pdf_keyboard_crop_presets_order_and_rotation(settings):
    images: list[FilePayload] = []
    for name, color in (("red.jpg", (220, 30, 30)), ("green.jpg", (20, 190, 50))):
        buffer = BytesIO()
        Image.new("RGB", (320, 240), color).save(buffer, format="JPEG")
        images.append({"name": name, "mimeType": "image/jpeg", "buffer": buffer.getvalue()})

    submitted = {}
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 1000})
        page = context.new_page()

        def create_job(route):
            submitted["body"] = route.request.post_data or ""
            route.fulfill(
                status=202,
                json={"job_id": "scan-review", "status_url": "/api/jobs/scan-review"},
            )

        def job_status(route):
            route.fulfill(
                status=200,
                json={
                    "state": "succeeded",
                    "files": [{"name": "scan.pdf", "size_bytes": 1024}],
                    "download_url": "/api/jobs/scan-review/download",
                },
            )

        try:
            page.route("**/api/jobs", create_job)
            page.route("**/api/jobs/*", job_status)
            page.goto(f"{base_url}/tools/scan-to-pdf", wait_until="networkidle")
            page.locator("#page-input").set_input_files(images)
            cards = page.locator(".scan-page")
            expect(cards).to_have_count(2)
            expect(cards.nth(0).locator(".scan-page-status")).to_contain_text(
                "could not be detected confidently"
            )
            expect(cards.nth(1).locator(".scan-page-status")).to_contain_text(
                "could not be detected confidently"
            )

            for card in (cards.nth(0), cards.nth(1)):
                corner = card.locator(".scan-crop-handle").nth(0)
                corner.focus()
                page.keyboard.press("ArrowRight")
                expect(card.locator(".scan-page-status")).to_contain_text("Crop adjusted")

            green_page = cards.nth(1)
            green_page.get_by_label("Appearance for this page").select_option("grayscale")
            green_page.get_by_role("button", name="Move page up").click()
            cards.nth(0).get_by_role("button", name="Rotate page").click()
            page.locator("#submit").click()
            expect(page.locator("#message")).to_have_text(
                "PDF ready. Review the result before using it."
            )

            body = submitted["body"]
            marker = 'name="options"\r\n\r\n'
            options_start = body.index(marker) + len(marker)
            options_end = body.index("\r\n--", options_start)
            options = json.loads(body[options_start:options_end])
            assert options["rotations"] == [90, 0]
            assert options["scan_pages"][0]["preset"] == "grayscale"
            assert options["scan_pages"][0]["cleanup"] is True
            assert options["scan_pages"][0]["corners"][0][0] > 0
            assert options["scan_pages"][1]["corners"][0][0] > 0
            assert body.index('filename="green.jpg"') < body.index('filename="red.jpg"')
        finally:
            context.close()
            browser.close()


def test_scan_to_pdf_rejects_oversized_header_before_browser_bitmap_decode(settings):
    oversized_jpeg = bytes.fromhex("ffd8ffc00011081f40177003011100021100031100")
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script(
            "window.scanBitmapCalls = 0;"
            "const original = window.createImageBitmap?.bind(window);"
            "if (original) window.createImageBitmap = (...args) => {"
            "window.scanBitmapCalls += 1; return original(...args); };"
        )
        try:
            page.goto(f"{base_url}/tools/scan-to-pdf", wait_until="networkidle")
            page.locator("#page-input").set_input_files(
                {"name": "oversized.jpg", "mimeType": "image/jpeg", "buffer": oversized_jpeg}
            )
            card = page.locator(".scan-page")
            expect(card.locator(".scan-page-status")).to_contain_text("40 megapixels")
            expect(page.locator("#submit")).to_be_disabled()
            assert page.evaluate("window.scanBitmapCalls") == 0
        finally:
            context.close()
            browser.close()


def test_scan_to_pdf_keyboard_crop_respects_source_pixel_minimum(settings):
    buffer = BytesIO()
    Image.new("RGB", (320, 240), (50, 90, 180)).save(buffer, format="JPEG")
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        try:
            page.goto(f"{base_url}/tools/scan-to-pdf", wait_until="networkidle")
            page.locator("#page-input").set_input_files(
                {"name": "small.jpg", "mimeType": "image/jpeg", "buffer": buffer.getvalue()}
            )
            card = page.locator(".scan-page")
            expect(card.locator(".scan-page-status")).to_contain_text(
                "could not be detected confidently"
            )
            corner = card.locator(".scan-crop-handle").nth(1)
            corner.focus()
            corner.evaluate(
                "handle => { for (let index = 0; index < 100; index += 1) "
                "handle.dispatchEvent(new KeyboardEvent('keydown', "
                "{ key: 'ArrowLeft', bubbles: true })); }"
            )
            expect(card.locator(".scan-page-status")).to_contain_text("Crop adjusted")
            left = (
                card.locator(".scan-crop-handle")
                .nth(1)
                .evaluate("handle => Number.parseFloat(handle.style.left)")
            )
            assert left >= 5, left
            assert left < 8, left
        finally:
            context.close()
            browser.close()


def test_scan_to_pdf_uncertain_reset_shows_the_original_output_preview(settings):
    buffer = BytesIO()
    Image.new("RGB", (320, 240), (50, 90, 180)).save(buffer, format="JPEG")
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        try:
            page.goto(f"{base_url}/tools/scan-to-pdf", wait_until="networkidle")
            page.locator("#page-input").set_input_files(
                {"name": "plain.jpg", "mimeType": "image/jpeg", "buffer": buffer.getvalue()}
            )
            card = page.locator(".scan-page")
            expect(card.locator(".scan-page-status")).to_contain_text(
                "could not be detected confidently"
            )
            card.locator(".scan-original-option input").uncheck()
            preset = card.locator(".scan-preset-option select")
            preset.select_option("grayscale")
            original = card.locator(".scan-preview-card img").nth(0).get_attribute("src")
            result = card.locator(".scan-preview-card img").nth(1)
            assert original is not None
            assert result.get_attribute("src") != original

            card.get_by_role("button", name="Redetect crop").click()
            expect(card.locator(".scan-original-option input")).to_be_checked()
            expect(result).to_have_attribute("src", original)
            expect(preset).to_be_disabled()
        finally:
            context.close()
            browser.close()


def test_scan_to_pdf_uses_server_preview_when_browser_cannot_decode_tiff(settings):
    buffer = BytesIO()
    Image.new("RGB", (320, 240), (50, 90, 180)).save(buffer, format="TIFF")
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script(
            "const original = window.createImageBitmap.bind(window);"
            "window.createImageBitmap = (image, ...options) => image.type === 'image/tiff'"
            " ? Promise.reject(new Error('unsupported')) : original(image, ...options);"
        )
        preview_requests = []
        page.on(
            "request",
            lambda request: (
                preview_requests.append(request)
                if request.url.endswith("/api/scan/preview") and request.method == "POST"
                else None
            ),
        )
        try:
            page.goto(f"{base_url}/tools/scan-to-pdf", wait_until="networkidle")
            page.locator("#page-input").set_input_files(
                {"name": "plain.tiff", "mimeType": "image/tiff", "buffer": buffer.getvalue()}
            )
            card = page.locator(".scan-page")
            expect(card.locator(".scan-page-status")).to_contain_text(
                "could not be detected confidently"
            )
            expect(page.locator("#submit")).to_be_enabled()
            assert len(preview_requests) == 1
            assert (
                card.locator(".scan-preview-card img")
                .nth(0)
                .evaluate("image => image.naturalWidth")
                > 0
            )
        finally:
            context.close()
            browser.close()


@pytest.mark.parametrize("orientation", [6, 8])
def test_scan_to_pdf_resizes_proxy_after_exif_orientation(settings, orientation):
    buffer = BytesIO()
    image = Image.new("RGB", (2400, 1800), (50, 90, 180))
    exif = Image.Exif()
    exif[274] = orientation
    image.save(buffer, format="JPEG", quality=85, exif=exif)
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        try:
            page.goto(f"{base_url}/tools/scan-to-pdf", wait_until="networkidle")
            page.locator("#page-input").set_input_files(
                {"name": "portrait.jpg", "mimeType": "image/jpeg", "buffer": buffer.getvalue()}
            )
            card = page.locator(".scan-page")
            expect(card.locator(".scan-page-status")).to_contain_text(
                "could not be detected confidently"
            )
            crop_stage = card.locator(".scan-crop-stage").bounding_box()
            assert crop_stage and crop_stage["height"] / crop_stage["width"] > 1.2
            source_size = (
                card.locator(".scan-preview-card img")
                .nth(0)
                .evaluate("image => [image.naturalWidth, image.naturalHeight]")
            )
            assert source_size[1] > source_size[0]
        finally:
            context.close()
            browser.close()


@pytest.mark.parametrize("tool", ["html-to-pdf", "html-to-image"])
def test_html_default_hides_url_mode_but_accepts_local_file(settings, tool):
    with _serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        try:
            page.goto(f"{base_url}/tools/{tool}", wait_until="networkidle")
            expect(page.locator('input[name="source-mode"][value="url"]')).to_be_hidden()
            expect(page.locator("#file")).to_be_attached()
            page.locator("#file").set_input_files(
                {"name": "local.html", "mimeType": "text/html", "buffer": b"<p>Local</p>"}
            )
            expect(page.locator("#submit")).to_be_enabled()
            page.locator("#language").select_option("en")
            expect(page.locator(".local-note")).to_contain_text("URL capture is disabled")
        finally:
            browser.close()
