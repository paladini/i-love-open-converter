from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from i_love_open_converter.capabilities import (
    CapabilityManifestError,
    load_capability_manifest,
)
from i_love_open_converter.database import create_job, get_job, initialize, publish_operation_policy
from i_love_open_converter.main import DEFAULT_CAPABILITY_MANIFEST, create_app
from i_love_open_converter.worker import process_one_job


def _manifest_for(*enabled_operation_ids: str):
    enabled = set(enabled_operation_ids)
    operations = {
        operation_id: operation
        if operation_id in enabled
        else replace(operation, status="omitted", handler=None, modules=())
        for operation_id, operation in DEFAULT_CAPABILITY_MANIFEST.operations.items()
    }
    return replace(
        DEFAULT_CAPABILITY_MANIFEST,
        profile="test-custom",
        operations=MappingProxyType(operations),
    )


def test_default_manifest_describes_all_operations_and_runtime_requirements():
    manifest = DEFAULT_CAPABILITY_MANIFEST

    assert len(manifest.implemented_operation_ids) == 51
    assert set(manifest.operations) == manifest.implemented_operation_ids
    assert {operation.pack for operation in manifest.operations.values()} <= set(manifest.packs)
    assert manifest.included_pack_ids == frozenset(manifest.packs)
    assert {"fastapi", "uvicorn", "jinja2"} <= set(manifest.core_runtime.python_packages)
    assert set(manifest.core_runtime.assets) == set(manifest.shared_assets)
    assert set(manifest.core_runtime.apt_packages) == {"ca-certificates", "libc6"}
    assert all(
        operation.name["en"] and operation.name["pt-BR"]
        for operation in manifest.operations.values()
    )
    assert all(
        pack.architectures == ("linux/amd64", "linux/arm64") and pack.worker_network == "none"
        for pack in manifest.packs.values()
    )
    assert all(
        operation.handler in {"image", "office", "pdf"} and operation.modules
        for operation in manifest.operations.values()
    )
    assert all(
        operation_id in manifest.operations
        for route in manifest.routes
        for operation_id in route.operations
    )


def test_invalid_manifest_schema_fails_with_actionable_error(tmp_path: Path):
    source = tmp_path / "capabilities.json"
    source.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")

    try:
        load_capability_manifest(source)
    except CapabilityManifestError as exc:
        assert "schema_version" in str(exc)
    else:
        raise AssertionError("incompatible schema was accepted")


def test_third_party_notices_route_serves_the_project_notice_file(settings):
    with TestClient(create_app(settings)) as client:
        response = client.get("/third-party-notices")

    assert response.status_code == 200
    assert "PyMuPDF4LLM" in response.text
    assert "AGPL-3.0" in response.text


def test_placeholder_requires_bilingual_display_name(tmp_path: Path):
    source = Path(__file__).parents[1] / "src/i_love_open_converter/capabilities.json"
    payload = json.loads(source.read_text(encoding="utf-8"))
    payload["catalog_placeholders"][0]["name"].pop("en")
    invalid = tmp_path / "capabilities.json"
    invalid.write_text(json.dumps(payload), encoding="utf-8")

    try:
        load_capability_manifest(invalid, asset_root=source.parent)
    except CapabilityManifestError as exc:
        assert "name en" in str(exc)
    else:
        raise AssertionError("placeholder without an English name was accepted")


def test_reduced_profile_hides_routes_and_rejects_operations_without_creating_jobs(settings):
    manifest = _manifest_for("image.convert")
    with TestClient(create_app(settings, manifest)) as client:
        home = client.get("/")
        assert home.status_code == 200
        assert 'data-enabled-operations="image.convert"' in home.text
        assert "pdf-thumbnails.js" not in home.text
        assert "cropper.min.js" not in home.text
        assert client.get("/tools/pdf-pdfa").status_code == 404

        rejected = client.post(
            "/api/jobs",
            data={"operation": "pdf.merge"},
            files=[("files", ("one.pdf", b"not a pdf", "application/pdf"))],
        )
        assert rejected.status_code == 422
        assert rejected.json()["error"]["code"] == "unsupported_operation"

    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT count(*) FROM conversion_jobs").fetchone()[0] == 0


def test_home_loads_feature_assets_only_when_an_operation_needs_them(settings):
    minimal_manifest = _manifest_for("image.convert")
    with TestClient(create_app(settings, minimal_manifest)) as client:
        home = client.get("/")
        assert "pdf-thumbnails.js" not in home.text
        assert "watermark-preview.js" not in home.text
        assert "region-editor.js" not in home.text
        assert "cropper.min.js" not in home.text

    asset_manifest = _manifest_for(
        "image.crop", "image.blur_regions", "image.watermark", "pdf.split"
    )
    with TestClient(create_app(settings, asset_manifest)) as client:
        home = client.get("/")
        assert "pdf-thumbnails.js" in home.text
        assert "watermark-preview.js" in home.text
        assert "region-editor.js" in home.text
        assert "cropper.min.js" in home.text


def test_worker_fails_unavailable_persisted_job_and_continues_to_next_job(settings):
    manifest = _manifest_for("image.convert")
    settings.prepare()
    initialize(settings.database_path)
    publish_operation_policy(settings.database_path, manifest.implemented_operation_ids)
    unavailable_id = str(uuid4())
    next_id = str(uuid4())
    create_job(
        settings.database_path,
        job_id=unavailable_id,
        operation="pdf.merge",
        options={"language": "en"},
        retention_hours=settings.job_retention_hours,
        artifacts=[],
    )
    create_job(
        settings.database_path,
        job_id=next_id,
        operation="image.convert",
        options={"format": "PNG"},
        retention_hours=settings.job_retention_hours,
        artifacts=[],
    )
    with sqlite3.connect(settings.database_path) as connection:
        connection.execute(
            "UPDATE conversion_jobs SET created_at = ? WHERE id = ?",
            ("2026-01-01T00:00:00.000001+00:00", unavailable_id),
        )
        connection.execute(
            "UPDATE conversion_jobs SET created_at = ? WHERE id = ?",
            ("2026-01-01T00:00:00.000002+00:00", next_id),
        )

    for job_id in (unavailable_id, next_id):
        inputs = settings.jobs_dir / job_id / "input"
        inputs.mkdir(parents=True)
        (inputs / "original").write_bytes(b"original")
    assert process_one_job(settings, manifest)
    assert not (settings.jobs_dir / unavailable_id / "input").exists()
    assert (settings.jobs_dir / next_id / "input" / "original").is_file()
    unavailable = get_job(settings.database_path, unavailable_id)
    assert unavailable is not None
    assert unavailable["state"] == "failed"
    assert unavailable["error_code"] == "operation_unavailable"
    assert unavailable["error_message"] is not None
    assert "not included" in unavailable["error_message"]

    assert process_one_job(settings, manifest)
    next_job = get_job(settings.database_path, next_id)
    assert next_job is not None
    assert next_job["state"] == "failed"
    assert process_one_job(settings, manifest) is False


def test_importing_core_app_and_worker_does_not_import_feature_packages():
    source = """
import importlib.abc
import sys

blocked = {
    "pymupdf",
    "PIL",
    "cv2",
    "onnxruntime",
    "rembg",
    "ocrmypdf",
    "weasyprint",
    "rawpy",
    "psd_tools",
    "pyhanko",
}

class BlockOptionalFeatures(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".", 1)[0] in blocked:
            raise AssertionError(f"core import attempted optional package {fullname}")
        return None

sys.meta_path.insert(0, BlockOptionalFeatures())
import i_love_open_converter.main
import i_love_open_converter.worker
assert not any(name.split(".", 1)[0] in blocked for name in sys.modules)
"""
    repository = Path(__file__).parents[1]
    result = subprocess.run(
        [sys.executable, "-c", source],
        cwd=repository,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("operation", ["image.blur_faces", "image.blur_plates"])
def test_retired_classifier_operations_reject_new_and_queued_jobs(settings, jpeg_bytes, operation):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": operation},
            files={"files": ("private.jpg", jpeg_bytes, "image/jpeg")},
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "unsupported_operation"

    job_id = str(uuid4())
    create_job(
        settings.database_path,
        job_id=job_id,
        operation=operation,
        options={"format": "PNG"},
        retention_hours=settings.job_retention_hours,
        artifacts=[],
    )
    input_dir = settings.jobs_dir / job_id / "input"
    input_dir.mkdir(parents=True)
    (input_dir / "private.jpg").write_bytes(jpeg_bytes)
    publish_operation_policy(
        settings.database_path, DEFAULT_CAPABILITY_MANIFEST.implemented_operation_ids
    )
    assert process_one_job(settings, DEFAULT_CAPABILITY_MANIFEST)
    job = get_job(settings.database_path, job_id)
    assert job is not None
    assert job["state"] == "failed"
    assert job["error_code"] == "operation_unavailable"
    assert not input_dir.exists()
    assert not list((settings.jobs_dir / job_id / "output").glob("*"))
