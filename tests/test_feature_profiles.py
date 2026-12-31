from __future__ import annotations

import copy
import json
import re
import runpy
import subprocess
import sys
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageOps

from i_love_open_converter import pdf_constants
from i_love_open_converter.capabilities import load_capability_manifest
from i_love_open_converter.main import create_app
from i_love_open_converter.worker import process_one_job

ROOT = Path(__file__).parents[1]
PROFILE_TOOLS = runpy.run_path(str(ROOT / "scripts/feature_profiles.py"))
PROFILE_ERROR = PROFILE_TOOLS["ProfileError"]
resolve_profile = PROFILE_TOOLS["resolve_profile"]
profile_manifest = PROFILE_TOOLS["profile_manifest"]
load_inputs = PROFILE_TOOLS["load_inputs"]


@pytest.fixture
def source_manifest():
    manifest, _ = load_inputs()
    return manifest


def test_model_free_contract_accepts_reviewed_essentials_and_rejects_other_profiles(
    source_manifest,
):
    for architecture in ("linux/amd64", "linux/arm64"):
        selected = resolve_profile(
            source_manifest, "essentials", architecture=architecture, require_model_free=True
        )
        assert selected["require_model_free"] is True
        assert selected["models"] == []
        resolve_profile(
            source_manifest,
            "custom",
            ("image-raster",),
            architecture=architecture,
            require_model_free=True,
        )
        for profile in ("full", "images", "pdf"):
            with pytest.raises(PROFILE_ERROR, match="unreviewed packs"):
                resolve_profile(
                    source_manifest, profile, architecture=architecture, require_model_free=True
                )
        for pack in ("pdf-core", "pdf-office-export", "image-to-pdf"):
            with pytest.raises(PROFILE_ERROR, match="unreviewed packs"):
                resolve_profile(
                    source_manifest,
                    "custom",
                    (pack,),
                    architecture=architecture,
                    require_model_free=True,
                )


def test_model_free_contract_rejects_changed_reviewed_pack(source_manifest):
    manifest = copy.deepcopy(source_manifest)
    next(pack for pack in manifest["packs"] if pack["id"] == "image-raster")[
        "python_packages"
    ].append("onnxruntime")
    with pytest.raises(PROFILE_ERROR, match="dependencies differ"):
        resolve_profile(manifest, "essentials", require_model_free=True)


def test_model_free_contract_rejects_unreviewed_transitive_dependency(
    source_manifest, tmp_path, monkeypatch
):
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    # Add a dependency to an existing reviewed package in a copied lockfile.
    lock = lock.replace(
        'name = "pypdf"\nversion =',
        'name = "pypdf"\ndependencies = [{ name = "onnxruntime" }]\nversion =',
        1,
    )
    (tmp_path / "uv.lock").write_text(lock, encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        (ROOT / "pyproject.toml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    monkeypatch.setitem(resolve_profile.__globals__, "ROOT", tmp_path)
    with pytest.raises(PROFILE_ERROR, match="onnxruntime"):
        resolve_profile(source_manifest, "essentials", require_model_free=True)


@pytest.mark.parametrize("source", ["project", "group", "locked-project", "locked-group"])
def test_model_free_plan_rejects_extras_in_project_and_lock(tmp_path, source):
    script = tmp_path / "scripts" / "feature_profiles.py"
    manifest = tmp_path / "src" / "i_love_open_converter" / "capabilities.json"
    script.parent.mkdir(parents=True)
    manifest.parent.mkdir(parents=True)
    script.write_bytes((ROOT / "scripts/feature_profiles.py").read_bytes())
    manifest.write_bytes((ROOT / "src/i_love_open_converter/capabilities.json").read_bytes())
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    original_project, original_lock = project, lock
    if source == "project":
        project, count = re.subn(r'("uvicorn)(==[^"]+")', r"\1[standard]\2", project)
        assert count == 1
    elif source == "group":
        project = project.replace('image-raster = ["pillow==', 'image-raster = ["pillow[test]==')
    elif source == "locked-project":
        lock = lock.replace(
            '    { name = "uvicorn" },\n]', '    { name = "uvicorn", extra = ["standard"] },\n]', 1
        )
    else:
        lock = lock.replace(
            'image-raster = [\n    { name = "pillow" },',
            'image-raster = [\n    { name = "pillow", extra = ["test"] },',
            1,
        )
    if source in {"project", "group"}:
        assert project != original_project
    else:
        assert lock != original_lock
    (tmp_path / "pyproject.toml").write_text(project, encoding="utf-8")
    (tmp_path / "uv.lock").write_text(lock, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(script), "plan", "--profile", "essentials", "--require-model-free"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "extras" in result.stderr


@pytest.mark.parametrize(
    "filename",
    ["haarcascade_frontalface_default.xml", "sample.onnx", "eng.traineddata", "sample.tflite"],
)
def test_known_model_payload_check_finds_embedded_assets(tmp_path, filename):
    check = runpy.run_path(str(ROOT / "docker/check_model_free.py"))
    model = tmp_path / "nested" / filename
    model.parent.mkdir()
    model.write_text("synthetic", encoding="utf-8")
    assert check["known_model_files"]((tmp_path,)) == [model]


def test_canonical_profiles_keep_cross_product_dependencies_without_enabling_them(
    source_manifest,
):
    image_selection = resolve_profile(source_manifest, "images")
    assert "image.to_pdf" in image_selection["operations"]
    assert "html-render" in image_selection["included_packs"]
    assert "html.to_pdf" not in image_selection["operations"]
    assert "pdf-ocr" not in image_selection["included_packs"]
    assert "u2netp.onnx" in image_selection["models"]
    assert "FLAN-T5-small INT8" not in image_selection["models"]

    pdf_selection = resolve_profile(source_manifest, "pdf")
    assert "image.to_pdf" in pdf_selection["operations"]
    assert "pdf.ocr" in pdf_selection["operations"]
    assert "pdf-ocr" in pdf_selection["included_packs"]
    assert "u2netp.onnx" not in pdf_selection["models"]
    assert "FLAN-T5-small INT8" in pdf_selection["models"]


def test_custom_profile_closes_pack_dependencies_and_keeps_other_operations_omitted(
    source_manifest, tmp_path
):
    selection = resolve_profile(
        source_manifest,
        "custom",
        ("pdf-office-export",),
        architecture="linux/arm64",
    )
    assert set(selection["included_packs"]) == {
        "document-runtime",
        "pdf-core",
        "pdf-office-export",
    }
    assert set(selection["operations"]) == {
        "pdf.to_word",
        "pdf.to_powerpoint",
        "pdf.to_excel",
    }
    assert {"document-runtime", "pdf-office-export"} <= set(selection["python_groups"])
    assert "pdf-core" in selection["python_groups"]

    selected_manifest = profile_manifest(source_manifest, selection)
    manifest_path = tmp_path / "capabilities.json"
    manifest_path.write_text(json.dumps(selected_manifest), encoding="utf-8")
    built = load_capability_manifest(manifest_path, asset_root=ROOT / "src/i_love_open_converter")
    assert built.profile == "custom"
    assert built.included_pack_ids == frozenset(selection["included_packs"])
    assert built.implemented_operation_ids == frozenset(selection["operations"])


def test_markdown_profile_keeps_ocr_optional_without_enabling_other_pdf_operations(
    source_manifest,
):
    selection = resolve_profile(source_manifest, "custom", ("pdf-markdown",))

    assert set(selection["included_packs"]) == {
        "document-runtime",
        "pdf-markdown",
    }
    assert selection["operations"] == ["pdf.to_markdown"]
    assert "pdf.ocr" not in selection["operations"]
    assert {"document-runtime", "pdf-markdown"} <= set(selection["python_groups"])


@pytest.mark.parametrize(
    ("profile", "packs", "message"),
    [
        ("custom", (), "at least one"),
        ("custom", ("not-a-pack",), "Unknown capability packs"),
        ("custom", ("image-raster", "image-raster"), "cannot be repeated"),
        ("custom", ("document-runtime",), "installed automatically"),
        ("images", ("image-raster",), "only valid with the custom profile"),
    ],
)
def test_invalid_profile_selection_fails_with_actionable_error(
    source_manifest, profile, packs, message
):
    with pytest.raises(PROFILE_ERROR, match=message):
        resolve_profile(source_manifest, profile, packs)


def test_dependency_cycles_and_architecture_gaps_fail_before_build(source_manifest):
    image_raster = next(pack for pack in source_manifest["packs"] if pack["id"] == "image-raster")
    document_runtime = next(
        pack for pack in source_manifest["packs"] if pack["id"] == "document-runtime"
    )
    image_raster["requires"] = ["document-runtime"]
    document_runtime["requires"] = ["image-raster"]
    with pytest.raises(PROFILE_ERROR, match="dependency cycle"):
        resolve_profile(source_manifest, "custom", ("image-raster",))

    document_runtime["requires"] = []
    image_raster["architectures"] = ["linux/amd64"]
    with pytest.raises(PROFILE_ERROR, match="does not support linux/arm64"):
        resolve_profile(source_manifest, "custom", ("image-raster",), architecture="linux/arm64")


def test_prepare_writes_filtered_manifest_and_only_selected_templates(tmp_path):
    output_package = tmp_path / "image-package"
    selection_path = tmp_path / "selection.json"
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/feature_profiles.py"),
            "prepare",
            "--profile",
            "images",
            "--source-root",
            str(ROOT / "src/i_love_open_converter"),
            "--output-root",
            str(output_package),
            "--selection-output",
            str(selection_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    profile = load_capability_manifest(
        output_package / "capabilities.json", asset_root=output_package
    )
    assert profile.profile == "images"
    assert "image.to_pdf" in profile.implemented_operation_ids
    assert "pdf.merge" not in profile.implemented_operation_ids
    assert "pdf-to-word.html" not in {path.name for path in output_package.glob("templates/*")}
    assert "scan-to-pdf.html" in {path.name for path in output_package.glob("templates/*")}
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    assert selection["profile"] == "images"


def test_raster_only_upload_and_worker_without_document_runtime(tmp_path, source_manifest):
    # A fresh interpreter avoids optional modules already loaded by other tests.
    package = tmp_path / "i_love_open_converter"
    selection = resolve_profile(source_manifest, "custom", ("image-raster",))
    PROFILE_TOOLS["prepare_build_context"](
        ROOT / "src/i_love_open_converter", package, source_manifest, selection
    )
    script = """
import sys
from io import BytesIO
from pathlib import Path
from fastapi.testclient import TestClient
from PIL import Image

for name in ("pymupdf", "pypdf", "numpy", "weasyprint"):
    sys.modules[name] = None

from i_love_open_converter.config import Settings
from i_love_open_converter.main import create_app
from i_love_open_converter.worker import process_one_job

settings = Settings(data_dir=Path.cwd() / "jobs-data", allowed_operations="image.convert")
source = BytesIO()
Image.new("RGB", (20, 10)).save(source, "PNG")
with TestClient(create_app(settings)) as client:
    submitted = client.post(
        "/api/jobs",
        data={"operation": "image.convert", "options": '{"format":"JPEG"}'},
        files={"files": ("example.png", source.getvalue(), "image/png")},
    )
    assert submitted.status_code == 202, submitted.text
    assert process_one_job(settings)
    status = client.get(submitted.json()["status_url"]).json()
    assert status["state"] == "succeeded", status
    with Image.open(BytesIO(client.get(status["download_url"]).content)) as image:
        assert image.format == "JPEG" and image.size == (20, 10)
"""
    subprocess.run([sys.executable, "-c", script], cwd=tmp_path, check=True)


def test_prepare_prunes_optional_assets_for_a_small_custom_profile(tmp_path):
    output_package = tmp_path / "background-removal-package"
    selection_path = tmp_path / "selection.json"
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/feature_profiles.py"),
            "prepare",
            "--profile",
            "custom",
            "--packs",
            "image-background",
            "--source-root",
            str(ROOT / "src/i_love_open_converter"),
            "--output-root",
            str(output_package),
            "--selection-output",
            str(selection_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    static = output_package / "static"
    for asset in (
        "js/pdf-thumbnails.js",
        "vendor/cropper.min.css",
        "vendor/cropper.min.js",
        "js/region-editor.js",
        "js/watermark-preview.js",
    ):
        assert not (static / asset).exists()


@pytest.mark.parametrize("architecture", ["linux/amd64", "linux/arm64"])
def test_essentials_keeps_only_local_document_tools(source_manifest, tmp_path, architecture):
    selection = resolve_profile(source_manifest, "essentials", architecture=architecture)
    assert set(selection["included_packs"]) == {
        "image-raster",
        "image-manual-privacy",
        "pdf-core",
        "document-runtime",
    }
    assert selection["models"] == []
    assert selection["executables"] == []
    path = tmp_path / "capabilities.json"
    path.write_text(json.dumps(profile_manifest(source_manifest, selection)), encoding="utf-8")
    built = load_capability_manifest(path, asset_root=ROOT / "src/i_love_open_converter")
    assert {
        "image.compress",
        "pdf.merge",
        "image.to_pdf",
        "image.blur_regions",
    } <= built.implemented_operation_ids
    assert "scan" not in built.module_ids
    assert "/tools/scan-to-pdf" not in built.route_paths
    assert "/api/scan/preview" not in built.route_paths
    assert built.implemented_operation_ids.isdisjoint(
        {
            "pdf.forms",
            "pdf.ocr",
            "pdf.summary",
            "pdf.translate",
            "image.remove_background",
            "image.blur_faces",
            "image.blur_plates",
            "html.to_pdf",
            "html.to_image",
        }
    )


def test_retired_privacy_pack_is_rejected(source_manifest):
    with pytest.raises(PROFILE_ERROR, match="image-manual-privacy"):
        resolve_profile(source_manifest, "custom", ("image-privacy",))


def test_manual_privacy_pack_omits_classifiers_and_unrelated_tools(source_manifest):
    selection = resolve_profile(source_manifest, "custom", ("image-manual-privacy",))
    assert selection["operations"] == ["image.blur_regions"]
    assert set(selection["included_packs"]) == {"image-raster", "image-manual-privacy"}
    assert selection["python_groups"] == ["image-raster"]
    assert selection["models"] == []


@pytest.mark.parametrize("architecture", ["linux/amd64", "linux/arm64"])
@pytest.mark.parametrize("profile,packs", [("essentials", ""), ("custom", "image-manual-privacy")])
def test_strict_build_plan_allows_manual_blur(architecture, profile, packs):
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/feature_profiles.py"),
            "plan",
            "--profile",
            profile,
            "--packs",
            packs,
            "--architecture",
            architecture,
            "--require-model-free",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    plan = json.loads(result.stdout)
    assert "image.blur_regions" in plan["operations"]
    assert "image.blur_faces" not in plan["operations"]
    assert "image.blur_plates" not in plan["operations"]


def test_manual_only_custom_profile_runs_without_optional_image_or_document_libraries(
    tmp_path, source_manifest
):
    selection = resolve_profile(source_manifest, "custom", ("image-manual-privacy",))
    PROFILE_TOOLS["prepare_build_context"](
        ROOT / "src/i_love_open_converter",
        tmp_path / "i_love_open_converter",
        source_manifest,
        selection,
    )
    script = """
import sys
from io import BytesIO
from pathlib import Path
from fastapi.testclient import TestClient
from PIL import Image
for name in ("cv2", "numpy", "pymupdf", "pypdf", "weasyprint"):
    sys.modules[name] = None
from i_love_open_converter.config import Settings
from i_love_open_converter.main import create_app
from i_love_open_converter.worker import process_one_job
settings = Settings(data_dir=Path.cwd() / "data")
image = Image.effect_noise((80, 80), 90).convert("RGB")
buffer = BytesIO()
image.save(buffer, "PNG")
with TestClient(create_app(settings)) as client:
    result = client.post("/api/jobs", data={"operation": "image.blur_regions", "options":
        '{"format":"PNG","regions":[{"x":0.25,"y":0.25,"width":0.5,"height":0.5}]}'},
        files={"files": ("noise.png", buffer.getvalue(), "image/png")})
    assert result.status_code == 202, result.text
    assert process_one_job(settings)
    status = client.get(result.json()["status_url"]).json()
    assert status["state"] == "succeeded", status
    with Image.open(BytesIO(client.get(status["download_url"]).content)) as output:
        assert output.getpixel((40, 40)) != image.getpixel((40, 40))
        assert output.getpixel((2, 2)) == image.getpixel((2, 2))
"""
    subprocess.run([sys.executable, "-c", script], cwd=tmp_path, check=True)


def test_essentials_manual_blur_end_to_end_without_classifiers(
    essentials_manifest, settings, monkeypatch
):
    # Imports of either classifier runtime fail if this job inadvertently invokes them.
    monkeypatch.setitem(sys.modules, "cv2", None)
    monkeypatch.setitem(sys.modules, "numpy", None)
    image = Image.effect_noise((80, 80), 90).convert("RGB")
    data = BytesIO()
    image.save(data, format="PNG")
    with TestClient(create_app(settings, capability_manifest=essentials_manifest)) as client:
        page = client.get("/")
        assert 'data-tool="image.blur_regions"' in page.text
        assert 'data-tool="image.blur_faces"' not in page.text
        assert 'data-tool="image.blur_plates"' not in page.text
        for operation in ("image.blur_faces", "image.blur_plates"):
            rejected = client.post(
                "/api/jobs",
                data={"operation": operation},
                files={"files": ("photo.png", data.getvalue(), "image/png")},
            )
            assert rejected.status_code == 422
        response = client.post(
            "/api/jobs",
            data={
                "operation": "image.blur_regions",
                "options": json.dumps(
                    {
                        "format": "PNG",
                        "regions": [{"x": 0.25, "y": 0.25, "width": 0.5, "height": 0.5}],
                    }
                ),
            },
            files={"files": ("photo.png", data.getvalue(), "image/png")},
        )
        assert response.status_code == 202, response.text
        assert process_one_job(settings, essentials_manifest)
        status = client.get(response.json()["status_url"]).json()
        assert status["state"] == "succeeded", status
        download = client.get(status["download_url"])
        assert download.status_code == 200
        with Image.open(BytesIO(download.content)) as output:
            assert output.getpixel((40, 40)) != image.getpixel((40, 40))
            assert output.getpixel((2, 2)) == image.getpixel((2, 2))


def test_custom_pdf_core_preserves_form_suggestions(source_manifest):
    selection = resolve_profile(source_manifest, "custom", ("pdf-core",))
    assert "pdf.forms" in selection["operations"]
    assert "pdf-ocr" in selection["included_packs"]
    assert "pdf.ocr" not in selection["operations"]


@pytest.mark.parametrize("architecture", ["linux/amd64", "linux/arm64"])
def test_custom_pdf_forms_without_ocr_remains_usable(
    source_manifest, settings, tmp_path, architecture
):
    selection = resolve_profile(
        source_manifest, "custom", ("pdf-forms",), architecture=architecture
    )
    assert set(selection["included_packs"]) == {"pdf-core", "pdf-forms", "document-runtime"}
    assert "pdf-ocr" not in selection["python_groups"]
    assert not selection["models"]
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(profile_manifest(source_manifest, selection)), encoding="utf-8")
    manifest = load_capability_manifest(path, asset_root=ROOT / "src/i_love_open_converter")
    doc = pymupdf.open()
    page = doc.new_page()
    field = pymupdf.Widget()
    field.field_type = pdf_constants.PDF_WIDGET_TYPE_TEXT
    field.field_name = "name"
    field.rect = pymupdf.Rect(20, 20, 200, 50)
    field.field_value = "before"
    page.add_widget(field)
    payload = doc.tobytes()
    doc.close()
    files = {"files": ("form.pdf", payload, "application/pdf")}
    with TestClient(create_app(settings, capability_manifest=manifest)) as client:
        page_html = client.get("/tools/pdf-forms")
        assert page_html.status_code == 200
        assert 'id="suggest"' not in page_html.text
        assert client.post("/api/pdf/form-fields/suggest", files=files).status_code == 404
        fields = client.post("/api/pdf/fields", files=files).json()["fields"]
        job = client.post(
            "/api/jobs",
            files=files,
            data={
                "operation": "pdf.forms",
                "options": json.dumps({"updates": [{"id": fields[0]["id"], "value": "after"}]}),
            },
        )
        assert job.status_code == 202, job.text
        assert process_one_job(settings, manifest)
        output = client.get(job.json()["status_url"] + "/download")
        assert output.status_code == 200
        with pymupdf.open(stream=output.content, filetype="pdf") as result:
            assert next(result[0].widgets()).field_value == "after"


@pytest.mark.parametrize("architecture", ["linux/amd64", "linux/arm64"])
def test_scan_only_build_owns_opencv(source_manifest, architecture):
    selection = resolve_profile(
        source_manifest, "custom", ("image-to-pdf",), architecture=architecture
    )
    assert selection["operations"] == ["image.to_pdf"]
    assert selection["python_groups"] == ["document-runtime", "image-to-pdf"]
    pack = next(p for p in source_manifest["packs"] if p["id"] == "image-to-pdf")
    assert "opencv-python-headless" in pack["python_packages"]


@pytest.mark.parametrize(
    ("profile", "packs"),
    [
        ("essentials", ()),
        ("images", ()),
        ("pdf", ()),
        ("full", ()),
        ("custom", ("pdf-core",)),
    ],
)
def test_packaged_tools_keep_their_local_scripts_and_styles(
    source_manifest, tmp_path, profile, packs
):
    selection = resolve_profile(source_manifest, profile, packs)
    output = tmp_path / "package"
    PROFILE_TOOLS["prepare_build_context"](
        ROOT / "src/i_love_open_converter", output, source_manifest, selection
    )
    static = output / "static"
    for page in (output / "templates").glob("*.html"):
        if page.name == "index.html":
            # The catalog has conditional scripts selected by enabled operation.
            continue
        html = page.read_text(encoding="utf-8")
        for path in re.findall(r"""(?:src|href)=["']/static/([^'"?#]+)""", html):
            assert (static / path).is_file(), f"{page.name} is missing {path}"

    if profile == "essentials":
        assert (static / "js/pdf-organize.js").is_file()
        assert (static / "js/pdf-tool.js").is_file()
        assert (static / "js/region-editor.js").is_file()
        assert not (static / "js/pdf-translate.js").exists()


@pytest.fixture
def essentials_manifest(source_manifest, tmp_path):
    selection = resolve_profile(source_manifest, "essentials")
    manifest = profile_manifest(source_manifest, selection)
    assert resolve_profile(manifest, "essentials") == selection
    path = tmp_path / "capabilities.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return load_capability_manifest(path, asset_root=ROOT / "src/i_love_open_converter")


@pytest.mark.parametrize(
    "fmt,ext", [("JPEG", "jpg"), ("PNG", "png"), ("WEBP", "webp"), ("TIFF", "tiff")]
)
def test_essentials_photos_keep_order_margins_and_orientation(
    fmt, ext, essentials_manifest, settings
):
    assert (
        "image.to_pdf"
        not in essentials_manifest.restrict_operations("image.resize").implemented_operation_ids
    )
    settings = replace(settings, allowed_operations="image.to_pdf")
    files = []
    for orientation in range(1, 9):
        photo = Image.new("RGB", (120, 80), "red")
        photo.paste("blue", (0, 0, 60, 40))
        exif = Image.Exif()
        exif[274] = orientation
        stream = BytesIO()
        photo.save(stream, fmt, exif=exif)
        files.append(
            ("files", (f"{9 - orientation}.{ext}", stream.getvalue(), f"image/{fmt.lower()}"))
        )
    with TestClient(create_app(settings, capability_manifest=essentials_manifest)) as client:
        html = client.get("/").text
        assert 'data-tool="image.to_pdf"' in html and "/tools/scan-to-pdf" not in html
        assert client.post("/api/scan/preview").status_code == 404
        scan = {"scan_pages": [{"cleanup": False, "preset": "color", "corners": None}]}
        response = client.post(
            "/api/jobs",
            data={"operation": "image.to_pdf", "options": json.dumps(scan)},
            files=files[:1],
        )
        assert response.status_code == 422
        assert not process_one_job(settings, essentials_manifest)
        response = client.post("/api/jobs", data={"operation": "image.to_pdf"}, files=files)
        assert response.status_code == 202
        assert process_one_job(settings, essentials_manifest)
        output = client.get(f"/api/jobs/{response.json()['job_id']}/download")
        assert output.status_code == 200
        with pymupdf.open(stream=output.content, filetype="pdf") as pdf:
            assert len(pdf) == 8
            for page, (_, (_, raw, _)) in zip(pdf, files, strict=True):
                with Image.open(BytesIO(raw)) as source:
                    expected = ImageOps.exif_transpose(source)
                assert (page.rect.width > page.rect.height) == (expected.width > expected.height)
                pix = page.get_pixmap()
                assert pix.pixel(10, 10) == (255, 255, 255)
                for x, y in [(1, 1), (3, 1), (1, 3), (3, 3)]:
                    color = pix.pixel(x * pix.width // 4, y * pix.height // 4)
                    reference = expected.getpixel(
                        (x * expected.width // 4, y * expected.height // 4)
                    )
                    assert color == pytest.approx(reference, abs=4)


@pytest.mark.parametrize(
    "mode,color,expected",
    [("CMYK", (0, 255, 255, 0), (255, 0, 0)), ("F", 128.0, (128, 128, 128))],
)
def test_essentials_oriented_tiff_modes(mode, color, expected, essentials_manifest, settings):
    stream = BytesIO()
    exif = Image.Exif()
    exif[274] = 6
    Image.new(mode, (120, 80), color).save(stream, "TIFF", exif=exif)
    with TestClient(create_app(settings, capability_manifest=essentials_manifest)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.to_pdf"},
            files={"files": ("page.tiff", stream.getvalue(), "image/tiff")},
        )
        assert submitted.status_code == 202
        assert process_one_job(settings, essentials_manifest)
        output = client.get(f"/api/jobs/{submitted.json()['job_id']}/download")
        assert output.status_code == 200
        with pymupdf.open(stream=output.content, filetype="pdf") as pdf:
            assert pdf[0].rect.height > pdf[0].rect.width
            assert pdf[0].get_pixmap().pixel(297, 421) == pytest.approx(expected, abs=4)


def test_essentials_worker_rejects_scanner_job_queued_by_full(
    essentials_manifest, settings, jpeg_bytes
):
    settings = replace(settings, allowed_operations="image.to_pdf")
    scan = {"scan_pages": [{"cleanup": False, "preset": "color", "corners": None}]}
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.to_pdf", "options": json.dumps(scan)},
            files={"files": ("page.jpg", jpeg_bytes, "image/jpeg")},
        )
        assert submitted.status_code == 202
    with TestClient(create_app(settings, capability_manifest=essentials_manifest)) as client:
        assert process_one_job(settings, essentials_manifest)
        status = client.get(submitted.json()["status_url"]).json()
        assert status["state"] == "failed"
        assert status["error"]["code"] == "operation_unavailable"
        assert not (settings.jobs_dir / submitted.json()["job_id"] / "input").exists()


@pytest.mark.parametrize("profile", ["full", "images", "pdf", "essentials"])
def test_classifier_tools_are_absent_from_all_canonical_profiles(source_manifest, profile):
    selection = resolve_profile(source_manifest, profile)
    assert {"image.blur_faces", "image.blur_plates"}.isdisjoint(selection["operations"])
    assert "image-privacy" not in selection["included_packs"]
    assert "image-privacy" not in selection["python_groups"]


@pytest.mark.parametrize(
    "pack,operation,route",
    [
        ("pdf-markdown", "pdf.to_markdown", "/tools/pdf-to-markdown"),
        ("pdf-office-export", "pdf.to_word", "/tools/pdf-to-word"),
        ("pdf-office-export", "pdf.to_excel", "/tools/pdf-to-excel"),
    ],
)
def test_export_without_ocr_rejects_options_and_hides_controls(
    source_manifest, settings, tmp_path, pdf_bytes, pack, operation, route
):
    selection = resolve_profile(source_manifest, "custom", (pack,))
    assert "pdf-ocr" not in selection["included_packs"]
    built = profile_manifest(source_manifest, selection)
    active = next(op for op in built["operations"] if op["id"] == operation)
    assert "ocr" not in active["modules"]
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(built), encoding="utf-8")
    manifest = load_capability_manifest(path, asset_root=ROOT / "src/i_love_open_converter")
    files = {"files": ("sample.pdf", pdf_bytes, "application/pdf")}
    with TestClient(create_app(settings, capability_manifest=manifest)) as client:
        page = client.get(route)
        assert page.status_code == 200
        assert 'data-ocr-available="false"' in page.text
        assert 'class="option-grid" hidden' in page.text
        rejected = client.post(
            "/api/jobs",
            files=files,
            data={"operation": operation, "options": json.dumps({"ocr": True, "language": "eng"})},
        )
        assert rejected.status_code == 422
        assert rejected.json()["error"]["code"] == "ocr_unavailable"
        assert not list(settings.jobs_dir.iterdir())
        accepted = client.post("/api/jobs", files=files, data={"operation": operation})
        assert accepted.status_code == 202


def test_old_ocr_export_job_fails_closed_and_removes_inputs(
    source_manifest, settings, tmp_path, pdf_bytes
):
    with TestClient(create_app(settings)) as client:
        job = client.post(
            "/api/jobs",
            files={"files": ("sample.pdf", pdf_bytes, "application/pdf")},
            data={
                "operation": "pdf.to_markdown",
                "options": json.dumps({"ocr": True, "language": "eng"}),
            },
        )
        assert job.status_code == 202
    selection = resolve_profile(source_manifest, "custom", ("pdf-markdown",))
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(profile_manifest(source_manifest, selection)), encoding="utf-8")
    manifest = load_capability_manifest(path, asset_root=ROOT / "src/i_love_open_converter")
    with TestClient(create_app(settings, capability_manifest=manifest)) as client:
        assert process_one_job(settings, manifest)
        status = client.get(job.json()["status_url"]).json()
        assert status["state"] == "failed"
        assert status["error"]["code"] == "operation_unavailable"
        assert not (settings.jobs_dir / job.json()["job_id"] / "input").exists()


@pytest.mark.parametrize("pack", ["pdf-markdown", "pdf-office-export"])
def test_custom_export_can_explicitly_add_ocr(source_manifest, pack):
    selection = resolve_profile(source_manifest, "custom", (pack, "pdf-ocr"))
    assert "pdf-ocr" in selection["included_packs"]
    assert "pdf.ocr" in selection["operations"]
    built = profile_manifest(source_manifest, selection)
    operation = next(
        op
        for op in built["operations"]
        if op["id"] == ("pdf.to_markdown" if pack == "pdf-markdown" else "pdf.to_word")
    )
    assert "ocr" in operation["modules"]


@pytest.mark.parametrize(
    "pack,route",
    [
        ("pdf-markdown", "/tools/pdf-to-markdown"),
        ("pdf-office-export", "/tools/pdf-to-word"),
        ("pdf-office-export", "/tools/pdf-to-excel"),
    ],
)
@pytest.mark.parametrize("with_ocr", [False, True])
def test_export_heading_matches_ocr_availability(
    source_manifest, settings, tmp_path, pack, route, with_ocr
):
    import re

    packs = (pack, "pdf-ocr") if with_ocr else (pack,)
    selection = resolve_profile(source_manifest, "custom", packs)
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(profile_manifest(source_manifest, selection)), encoding="utf-8")
    manifest = load_capability_manifest(path, asset_root=ROOT / "src/i_love_open_converter")
    with TestClient(create_app(settings, capability_manifest=manifest)) as client:
        response = client.get(route)
        assert response.status_code == 200
        heading = re.search(
            r'<section class="pdf-tool-heading">(.*?)</section>', response.text, re.S
        )
        assert heading is not None
        paragraph = re.search(r'<p data-pt="([^"]+)" data-en="([^"]+)">', heading.group(1))
        assert paragraph is not None
        for text in paragraph.groups():
            assert ("OCR" in text) is with_ocr
