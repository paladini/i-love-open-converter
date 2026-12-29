from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from i_love_open_converter.database import get_job
from i_love_open_converter.main import create_app
from i_love_open_converter.worker import cleanup_expired_jobs, process_one_job

CONFIRM = {"X-Delete-Result": "1"}


def submit(client, jpeg_bytes):
    response = client.post(
        "/api/jobs",
        data={"operation": "image.convert", "options": '{"format":"PNG"}'},
        files={"files": ("photo.jpg", jpeg_bytes, "image/jpeg")},
    )
    assert response.status_code == 202
    assert response.headers["cache-control"] == "no-store"
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=strict" in response.headers["set-cookie"]
    return response.json()["status_url"]


def test_deletion_is_bound_to_creator_and_job(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as owner:
        first = submit(owner, jpeg_bytes)
        assert owner.delete(first, headers=CONFIRM).status_code == 404
        assert process_one_job(settings)
        second = submit(owner, jpeg_bytes)
        assert process_one_job(settings)
        status = owner.get(first).json()
        assert datetime.fromisoformat(status["expires_at"]) > datetime.now(UTC)
        assert owner.delete(first).status_code == 404
        other = TestClient(owner.app)
        assert other.delete(first, headers=CONFIRM).status_code == 404
        wrong_token = owner.cookies.get("iloc_delete", path=second)
        assert wrong_token
        other.cookies.set("iloc_delete", wrong_token, path=first)
        assert other.delete(first, headers=CONFIRM).status_code == 404
        other.close()
        assert owner.get(first + "/download", headers={"Range": "bytes=0-3"}).content == b"\x89PNG"
        assert owner.delete(first, headers=CONFIRM).status_code == 204
        assert owner.get(first).status_code == 404
        assert owner.get(first + "/download").status_code == 404
        assert owner.get(second + "/download").status_code == 200
        assert not (settings.jobs_dir / status["job_id"]).exists()
        assert get_job(settings.database_path, status["job_id"]) is None


def test_expiry_without_worker(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        url = submit(client, jpeg_bytes)
        assert process_one_job(settings)
        with sqlite3.connect(settings.database_path) as db:
            db.execute("UPDATE conversion_jobs SET expires_at = '2000-01-01'")
        for suffix in ["", "/download", "/preview", "/signature-report"]:
            assert client.get(url + suffix).status_code == 404
        assert cleanup_expired_jobs(settings) == 1


def test_revoked_access_survives_failed_cleanup_and_restart(settings, jpeg_bytes, monkeypatch):
    with TestClient(create_app(settings)) as client:
        url = submit(client, jpeg_bytes)
        assert process_one_job(settings)

        def busy(*args, **kwargs):
            raise PermissionError()

        with monkeypatch.context() as patch:
            patch.setattr("i_love_open_converter.api.jobs.shutil.rmtree", busy)
            assert client.delete(url, headers=CONFIRM).status_code == 202
    with TestClient(create_app(settings)) as client:
        assert client.get(url + "/download").status_code == 404
        assert cleanup_expired_jobs(settings) == 1
        assert not any(settings.jobs_dir.iterdir())


@pytest.mark.parametrize("lang", ["en", "pt-BR"])
def test_expiry_controls(serve_app, settings, pdf_bytes, lang):
    from playwright.sync_api import expect, sync_playwright

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.add_init_script(f"localStorage.setItem('i-love-open-converter-language', '{lang}')")
        page.goto(base_url, wait_until="networkidle")
        page.locator('[data-tool="pdf.compress"]').click()
        page.locator("#file-input").set_input_files(
            [{"name": "in.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
        )
        with page.expect_response(lambda r: r.url.endswith("/api/jobs") and r.status == 202):
            page.locator("#submit-button").click()
        assert process_one_job(settings)
        row = page.locator(".result-retention")
        expect(row).to_contain_text("Available until" if lang == "en" else "Disponível até")
        download_url = page.locator("#download-button").get_attribute("href")
        assert download_url
        page.on("dialog", lambda dialog: dialog.accept())
        row.locator("button").click()
        expect(row).to_contain_text("Result deleted" if lang == "en" else "Resultado excluído")
        expect(page.locator("#download-button")).not_to_be_visible()
        page.locator("#language").select_option("pt-BR" if lang == "en" else "en")
        expect(page.locator("#download-button")).not_to_have_attribute("href", download_url)
        browser.close()


def test_started_download_finishes_after_deletion(settings, jpeg_bytes, monkeypatch):
    from i_love_open_converter.api.jobs import ResultFileResponse

    started = threading.Event()
    resume = threading.Event()
    send = ResultFileResponse._handle_simple

    async def delayed_send(self, *args, **kwargs):
        import anyio

        started.set()
        assert await anyio.to_thread.run_sync(resume.wait, 10)
        await send(self, *args, **kwargs)

    with TestClient(create_app(settings)) as owner, ThreadPoolExecutor(max_workers=1) as pool:
        url = submit(owner, jpeg_bytes)
        assert process_one_job(settings)
        expected = owner.get(url + "/download").content
        monkeypatch.setattr(ResultFileResponse, "_handle_simple", delayed_send)
        transfer = pool.submit(owner.get, url + "/download")
        try:
            assert started.wait(10)
            assert owner.delete(url, headers=CONFIRM).status_code in {202, 204}
            assert owner.get(url + "/download").status_code == 404
        finally:
            resume.set()
        assert transfer.result(timeout=10).content == expected
        cleanup_expired_jobs(settings)
        assert not any(settings.jobs_dir.iterdir())
