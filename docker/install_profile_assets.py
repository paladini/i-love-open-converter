"""Copy only the native libraries and models selected by the image profile."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path


def copy_tree(source: Path, destination: Path) -> None:
    if source.exists():
        shutil.copytree(source, destination, dirs_exist_ok=True)


def main(selection_path: Path) -> None:
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    included = set(selection["included_packs"])
    root = Path("/profile-assets")

    if "image-heif" in included:
        copy_tree(root / "heif/bin", Path("/usr/local/bin"))
        copy_tree(root / "heif/lib", Path("/usr/local/lib"))
        copy_tree(root / "heif/licenses", Path("/app/licenses/heif"))
    if "image-raw" in included:
        copy_tree(root / "rawpy/lib", Path("/usr/local/lib"))
        copy_tree(root / "rawpy/licenses/libraw", Path("/app/licenses/libraw"))
        copy_tree(root / "rawpy/licenses/rawpy", Path("/app/licenses/rawpy"))
    if "pdf-pdfa" in included:
        copy_tree(root / "verapdf", Path("/opt/verapdf"))
    if "image-background" in included:
        copy_tree(root / "u2net", Path("/opt/u2net"))
    if "pdf-summary" in included:
        copy_tree(root / "summary", Path("/opt/local-summary-model"))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: install_profile_assets.py PROFILE_SELECTION.json")
    main(Path(sys.argv[1]))
