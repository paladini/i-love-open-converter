from __future__ import annotations

import pytest
from playwright.sync_api import expect, sync_playwright


@pytest.mark.parametrize(
    "restriction",
    [
        """Object.defineProperty(window, 'localStorage', {
            get() { throw new DOMException('Storage disabled', 'SecurityError'); }
        });""",
        """Storage.prototype.setItem = () => {
            throw new DOMException('Storage full', 'QuotaExceededError');
        };""",
    ],
)
def test_tools_work_without_language_storage(serve_app, settings, restriction):
    errors = []
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 760})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script(restriction)
        for path in ("/", "/tools/pdf-redact"):
            page.goto(base_url + path, wait_until="networkidle")
            picker = page.locator("#language")
            picker.select_option("pt-BR")
            expect(page.locator("html")).to_have_attribute("lang", "pt-BR")
            if path == "/":
                page.locator('[data-tool="image.compress"]').press("Enter")
                expect(page.locator("#converter-title")).to_contain_text("Comprimir")
            else:
                expect(page.locator("h1")).to_contain_text("Ocultar PDF")
            picker.select_option("en")
            expect(page.locator("html")).to_have_attribute("lang", "en")
        browser.close()
    assert not errors
