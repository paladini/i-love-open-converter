"""Build two static landing pages using only tracked files and the standard library."""

import argparse
import json
import re
import shutil
from html import escape
from pathlib import Path
from string import Template

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
# Essentials candidate shown in the walkthrough. Keep the pre-release link immutable.
PREVIEW = "7654b4487021225a4b90dad20485d9d32a939dbc"
SETUP_FILES = {"Start.cmd", "Stop.cmd", "converter.sh", ".env.essentials", "compose.yaml"}


def download_paths(metadata: dict, files: set[str]) -> tuple[str, str]:
    """Use only stable tags compatible with the setup instructions on both pages."""
    tag = metadata.get("tagName", "")
    if (
        not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag)
        or metadata["isDraft"]
        or metadata["isPrerelease"]
        or not SETUP_FILES <= files
    ):
        return PREVIEW, f"archive/{PREVIEW}.zip"

    bundle = f"i-love-open-converter-{tag[1:]}-quick-start.zip"
    for asset in metadata["assets"]:
        if asset["name"] == bundle and asset["state"] == "uploaded" and asset["size"] > 0:
            return tag, f"releases/download/{tag}/{bundle}"
    return tag, f"archive/refs/tags/{tag}.zip"


def build(output: Path, ref: str, download_path: str) -> None:
    released = ref != PREVIEW
    output.mkdir(parents=True, exist_ok=True)
    assets = [
        SITE / "site.css",
        SITE / "OFL.txt",
        SITE / "files/plus-jakarta-sans-latin-wght-normal.woff2",
        ROOT / "src/i_love_open_converter/static/brand/mark.png",
        ROOT / "docs/brand/media/exports/campaign-open-graph-en.png",
        *(
            ROOT / f"docs/screenshots/essentials/{screen}-{locale}.jpg"
            for screen in ("catalog", "compress", "merge", "deleted")
            for locale in ("en", "pt")
        ),
    ]
    for asset in assets:
        shutil.copyfile(asset, output / asset.name)
    template = Template((SITE / "page.html").read_text(encoding="utf-8"))
    translations = json.loads((SITE / "copy.json").read_text(encoding="utf-8"))
    for index, filename in enumerate(("index.html", "pt-br.html")):
        labels = {key: escape(pair[index]) for key, pair in translations.items()}
        html = template.substitute(
            locale="en" if index == 0 else "pt",
            manual_hidden="" if released else "hidden",
            default=labels["releaseDefault"] if released else labels["previewDefault"],
            **labels,
            page="" if index == 0 else filename,
            version=ref if released else labels["preview"],
            ref=ref,
            download_path=download_path,
            download_label=labels["quickStart"]
            if download_path.startswith("releases/")
            else labels["download"],
        )
        (output / filename).write_text(html, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--release", nargs=2, type=Path, metavar=("METADATA", "FILES"))
    args = parser.parse_args()
    metadata, files = {}, set()
    if args.release:
        release_json, file_list = args.release
        metadata = json.loads(release_json.read_text(encoding="utf-8"))
        files = set(file_list.read_text(encoding="utf-8").splitlines())
    build(args.output, *download_paths(metadata, files))
