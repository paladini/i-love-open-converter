"""Validate profile startup, required executables, and offline model payloads."""

from __future__ import annotations

import asyncio
import importlib.util
import os
import shutil
from pathlib import Path

from i_love_open_converter.capabilities import load_capability_manifest
from i_love_open_converter.main import BASE_DIR, app
from i_love_open_converter.worker import DEFAULT_CAPABILITY_MANIFEST as WORKER_MANIFEST


def require_executable(name: str) -> None:
    if name == "verapdf":
        path = Path(os.environ.get("VERAPDF_BIN", "/opt/verapdf/verapdf"))
        if not path.is_file():
            raise RuntimeError(f"Required veraPDF executable is missing at {path}.")
    elif shutil.which(name) is None:
        raise RuntimeError(f"Required profile executable {name!r} was not installed.")


def require_model_directory(path: Path, expected_file: str | None = None) -> None:
    if not path.is_dir():
        raise RuntimeError(f"Required offline model directory is missing: {path}.")
    if expected_file is not None and not (path / expected_file).is_file():
        raise RuntimeError(f"Required offline model file is missing: {path / expected_file}.")


def verify_scan() -> None:
    from tempfile import TemporaryDirectory

    import pymupdf
    from PIL import Image

    from i_love_open_converter.pdf_ops import process_pdf
    from i_love_open_converter.scan_ops import make_scan_preview

    with TemporaryDirectory() as folder:
        source = Path(folder) / "scan.png"
        Image.new("RGB", (256, 320), "white").save(source)
        preview = make_scan_preview(source.read_bytes())
        options = {
            "scan_pages": [{"cleanup": True, "corners": preview.corners, "preset": "black_white"}]
        }
        paths, _ = process_pdf("image.to_pdf", [(source, source.name)], options, Path(folder))
        with pymupdf.open(paths[0]) as result:
            if result.page_count != 1 or not result[0].get_images():
                raise RuntimeError("The scan pack did not produce a one-page image PDF.")


def validate_profile(manifest) -> None:
    if manifest.profile == "essentials":
        for module in ("onnxruntime", "rembg", "ctranslate2", "ocrmypdf", "cv2"):
            if importlib.util.find_spec(module) is not None:
                raise RuntimeError(f"Unexpected module in essentials: {module}")
        if shutil.which("tesseract"):
            raise RuntimeError("Unexpected OCR engine in essentials.")
    if WORKER_MANIFEST.profile != manifest.profile:
        raise RuntimeError("The web and worker loaded different capability profiles.")
    if WORKER_MANIFEST.selected_packs != manifest.selected_packs:
        raise RuntimeError("The web and worker selected different capability packs.")
    if WORKER_MANIFEST.included_pack_ids != manifest.included_pack_ids:
        raise RuntimeError("The web and worker installed different capability packs.")
    if WORKER_MANIFEST.implemented_operation_ids != manifest.implemented_operation_ids:
        raise RuntimeError("The web and worker exposed different operations.")
    if manifest.schema_version != 2:
        raise RuntimeError("The packaged profile has an unexpected capability schema.")
    for operation_id in manifest.implemented_operation_ids:
        operation = manifest.operations[operation_id]
        pack = manifest.packs[operation.pack]
        if not pack.included:
            raise RuntimeError(f"Operation {operation_id!r} has no installed capability pack.")
        if any(not manifest.packs[required].included for required in pack.requires):
            raise RuntimeError(f"Operation {operation_id!r} is missing a required pack.")

    for executable in {
        name for pack in manifest.packs.values() if pack.included for name in pack.executables
    }:
        require_executable(executable)
    included = manifest.included_pack_ids
    if "image-raw" in included:
        if importlib.util.find_spec("rawpy") is None:
            raise RuntimeError("The image-raw pack is missing its rawpy module.")
        import rawpy

        if rawpy.libraw_version != (0, 22, 3) or rawpy.libraw_version_compiled != (0, 22, 3):
            raise RuntimeError("The image-raw pack does not use the pinned LibRaw build.")
        if rawpy.flags and (
            rawpy.flags["OPENMP"]
            or rawpy.flags["DEMOSAIC_PACK_GPL2"]
            or rawpy.flags["DEMOSAIC_PACK_GPL3"]
        ):
            raise RuntimeError("The image-raw pack has an unexpected LibRaw build option.")
    if "image-psd" in included and importlib.util.find_spec("psd_tools") is None:
        raise RuntimeError("The image-psd pack is missing psd-tools.")
    if "image-to-pdf" in included:
        verify_scan()
    if "image-background" in included:
        if importlib.util.find_spec("onnxruntime") is None:
            raise RuntimeError("The image-background pack is missing onnxruntime.")
        require_model_directory(Path(os.environ["U2NET_HOME"]), "u2netp.onnx")
    if "pdf-summary" in included:
        require_model_directory(Path(os.environ["LOCAL_SUMMARY_MODEL_DIR"]), "config.json")
    if "pdf-translation" in included:
        root = Path(os.environ["TRANSLATION_MODEL_DIR"])
        for model in ("translate-pb_en-1_9", "translate-en_pb-1_9"):
            require_model_directory(root / model)
    if "html-render" in included and importlib.util.find_spec("weasyprint") is None:
        raise RuntimeError("The html-render pack is missing WeasyPrint.")


async def main() -> None:
    manifest = load_capability_manifest()
    validate_profile(manifest)
    notices_path = BASE_DIR.parent.parent / "THIRD_PARTY_NOTICES.md"
    if not notices_path.is_file():
        raise RuntimeError("The final image is missing THIRD_PARTY_NOTICES.md.")
    async with app.router.lifespan_context(app):
        if app.state.capability_manifest != manifest:
            raise RuntimeError("The API loaded a different capability manifest.")
        active_paths = {
            route.path
            for route in app.router.routes
            if route.path.startswith(("/tools/", "/api/scan/", "/api/pdf/"))
            or route.path
            in {
                "/api/jobs/{job_id}/signature-report",
                "/api/jobs/{job_id}/preview",
            }
        }
        if active_paths != set(app.state.capability_manifest.route_paths):
            raise RuntimeError("The active routes do not match the packaged profile manifest.")
    print(
        f"PROFILE_SMOKE_OK: {manifest.profile} profile has "
        f"{len(manifest.implemented_operation_ids)} operations and "
        f"{len(manifest.included_pack_ids)} installed packs"
    )


if __name__ == "__main__":
    asyncio.run(main())
