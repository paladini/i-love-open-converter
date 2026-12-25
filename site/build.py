"""Build two static landing pages using only tracked files and the standard library."""

import argparse
import json
import shutil
from html import escape
from pathlib import Path
from string import Template

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
# Essentials candidate shown in the walkthrough. Keep the pre-release link immutable.
PREVIEW = "7654b4487021225a4b90dad20485d9d32a939dbc"
RELEASE = "v1.9.0"


def build(output: Path, released: bool) -> None:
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
            version=RELEASE if released else labels["preview"],
            ref=RELEASE if released else PREVIEW,
            archive=f"refs/tags/{RELEASE}" if released else PREVIEW,
        )
        (output / filename).write_text(html, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--released", action="store_true")
    args = parser.parse_args()
    build(args.output, args.released)
