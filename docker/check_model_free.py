"""Reject known model payloads from a conservatively reviewed image build.

This check complements the package allowlist and is not a general model detector.
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path

KNOWN_INFERENCE_MODULES = ("cv2", "onnxruntime", "rembg", "ctranslate2", "ocrmypdf")
KNOWN_MODEL_PATTERNS = ("*.onnx", "*.traineddata", "haarcascade*.xml", "*.tflite")


def known_model_files(roots: tuple[Path, ...]) -> list[Path]:
    return sorted(
        path
        for root in roots
        if root.exists()
        for pattern in KNOWN_MODEL_PATTERNS
        for path in root.rglob(pattern)
        if path.is_file()
    )


def main() -> None:
    for module in KNOWN_INFERENCE_MODULES:
        if importlib.util.find_spec(module) is not None:
            raise RuntimeError(f"Unexpected model-associated module: {module}")
    if shutil.which("tesseract"):
        raise RuntimeError("Unexpected Tesseract executable")
    roots = (Path("/app/.venv"), Path("/app/src"), Path("/opt"), Path("/usr/share"))
    if files := known_model_files(roots):
        raise RuntimeError(f"Unexpected known model asset: {files[0]}")
    print("Known model payload check passed")


if __name__ == "__main__":
    main()
