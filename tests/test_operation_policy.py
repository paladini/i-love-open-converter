from __future__ import annotations

from dataclasses import replace
from types import MappingProxyType

import pytest
from fastapi.testclient import TestClient

from i_love_open_converter import worker
from i_love_open_converter.capabilities import CapabilityManifestError
from i_love_open_converter.config import get_settings
from i_love_open_converter.database import get_job, record_worker_heartbeat, worker_is_available
from i_love_open_converter.main import DEFAULT_CAPABILITY_MANIFEST, create_app
from i_love_open_converter.worker import process_one_job

from .type_helpers import require_job


@pytest.mark.parametrize("policy", [" ", "image.resize,", "pdf.merge,pdf.merge", "pdf.unknown"])
def test_invalid_allowlist_rejected_by_both_processes(settings, policy, monkeypatch):
    monkeypatch.setenv("ALLOWED_OPERATIONS", policy)
    config = replace(get_settings(), data_dir=settings.data_dir)
    with pytest.raises(CapabilityManifestError, match="ALLOWED_OPERATIONS"):
        create_app(config)
    with pytest.raises(CapabilityManifestError, match="ALLOWED_OPERATIONS"):
        process_one_job(config)
    assert not settings.database_path.exists()


def test_allowlist_cannot_reactivate_omitted_packs():
    original = DEFAULT_CAPABILITY_MANIFEST
    operations = dict(original.operations)
    operations["pdf.merge"] = replace(operations["pdf.merge"], status="omitted", handler=None)
    reduced = replace(original, operations=MappingProxyType(operations))
    limited = reduced.restrict_operations(" pdf.merge, image.resize ")
    assert limited.implemented_operation_ids == {"image.resize"}
    assert limited.worker_handler("pdf.merge") is None
    assert not limited.office_families
    assert not limited.route_paths
    with pytest.raises(CapabilityManifestError, match="no installed operation"):
        reduced.restrict_operations("pdf.merge")
    assert original.restrict_operations("") is original
    assert original.worker_handler("pdf.merge") == "pdf"


def test_worker_requires_web_policy_before_recovery(settings, monkeypatch):
    monkeypatch.setattr(worker, "get_settings", lambda: settings)
    monkeypatch.setattr(
        worker, "recover_interrupted_jobs", lambda _: pytest.fail("recovery before validation")
    )
    with pytest.raises(RuntimeError, match="Start web before worker"):
        worker.main()
    with TestClient(create_app(replace(settings, allowed_operations="image.resize"))):
        with pytest.raises(RuntimeError, match="ALLOWED_OPERATIONS"):
            worker.main()


def test_extract_images_stays_reachable_without_page_conversion(settings):
    with TestClient(
        create_app(replace(settings, allowed_operations="pdf.extract_images"))
    ) as client:
        assert 'class="tool-card" href="/tools/pdf-extract-images"' in client.get("/").text
        assert "/?tool=pdf.to_image" not in client.get("/tools/pdf-extract-images").text


def test_catalog_routes_and_submissions_share_the_policy(settings, jpeg_bytes):
    config = replace(settings, allowed_operations="image.resize,office.word_to_pdf,pdf.protect")
    with TestClient(create_app(config)) as client:
        home = client.get("/").text
        assert 'data-tool="image.resize"' in home
        assert 'data-tool="image.convert"' not in home
        assert 'class="first-use"' not in home
        assert 'href="/tools/pdf-unlock"' not in home
        assert 'href="/tools/office-to-pdf/excel"' not in home
        for path in ["/tools/pdf-protect", "/tools/office-to-pdf/word"]:
            assert f'href="{path}"' in home
            page = client.get(path)
            assert page.status_code == 200
            assert (
                'data-enabled-operations="image.resize,office.word_to_pdf,pdf.protect"' in page.text
            )
        for path in ["/tools/pdf-unlock", "/tools/office-to-pdf/excel", "/tools/pdf-crop"]:
            assert client.get(path).status_code == 404
        for path in ["/api/scan/preview", "/api/pdf/preview", "/api/pdf/text-runs"]:
            assert client.post(path).status_code == 404
        disabled = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files={"files": ("photo.jpg", jpeg_bytes, "image/jpeg")},
        )
        assert disabled.status_code == 422
        assert disabled.json()["error"]["code"] == "unsupported_operation"
        assert not list(settings.jobs_dir.iterdir())


@pytest.mark.parametrize(
    ("operation", "path"),
    [
        ("pdf.crop", "/api/pdf/pages"),
        ("pdf.watermark", "/api/pdf/preview"),
        ("pdf.edit_text", "/api/pdf/text-runs"),
        ("pdf.to_word", "/api/pdf/pages"),
    ],
)
def test_single_tool_keeps_required_preview(settings, pdf_bytes, operation, path):
    config = replace(settings, allowed_operations=operation)
    with TestClient(create_app(config)) as client:
        result = client.post(path, files={"files": ("test.pdf", pdf_bytes, "application/pdf")})
        assert result.status_code == 200
        assert client.post("/api/pdf/thumbnails").status_code == 404


def test_policy_mismatch_blocks_claim_and_rollback_preserves_queue(settings, jpeg_bytes):
    config = replace(settings, allowed_operations="image.convert, image.resize")
    with TestClient(create_app(config)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files={"files": ("photo.jpg", jpeg_bytes, "image/jpeg")},
        )
        job_id = submitted.json()["job_id"]
        with pytest.raises(RuntimeError, match="ALLOWED_OPERATIONS"):
            process_one_job(settings)
        assert require_job(get_job(settings.database_path, job_id))["state"] == "queued"
        assert (settings.jobs_dir / job_id / "input").is_dir()
        assert process_one_job(replace(config, allowed_operations="image.resize,image.convert"))
        assert client.get(f"/api/jobs/{job_id}/download").status_code == 200


def test_policy_change_stops_stale_worker_and_fails_newly_disabled_queued_job(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files={"files": ("photo.jpg", jpeg_bytes, "image/jpeg")},
        )
        record_worker_heartbeat(settings.database_path)
    config = replace(settings, allowed_operations="image.resize")
    with TestClient(create_app(config)) as client:
        assert not worker_is_available(settings.database_path)
        with pytest.raises(RuntimeError, match="ALLOWED_OPERATIONS"):
            process_one_job(settings)
        assert process_one_job(config)
        status = client.get(submitted.json()["status_url"]).json()
        assert status["state"] == "failed"
        assert status["error"]["code"] == "operation_unavailable"
        assert not (settings.jobs_dir / submitted.json()["job_id"] / "input").exists()
    with TestClient(create_app(settings)) as client:
        assert 'data-tool="image.convert"' in client.get("/").text


@pytest.mark.parametrize("retired", ["image.blur_faces", "image.blur_plates"])
def test_retired_allowlist_fails_closed_until_admin_updates_it(settings, retired):
    old = replace(settings, allowed_operations=f"image.resize,{retired}")
    with pytest.raises(CapabilityManifestError, match="Remove them before upgrading"):
        create_app(old)
    with pytest.raises(CapabilityManifestError, match="image.blur_regions"):
        process_one_job(old)
    assert not settings.database_path.exists()
    updated = replace(settings, allowed_operations="image.resize,image.blur_regions")
    with TestClient(create_app(updated)) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert 'data-tool="image.blur_regions"' in home.text
        assert f'data-tool="{retired}"' not in home.text
