"""Exercise the static site with release metadata fixtures, without network access."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from build import PREVIEW, build, download_paths

TAG = "v1.9.0"
BUNDLE = "i-love-open-converter-1.9.0-quick-start.zip"
ASSET = {"name": BUNDLE, "state": "uploaded", "size": 20038}
RELEASE = {"tagName": TAG, "isDraft": False, "isPrerelease": False, "assets": [ASSET]}
FILES = {"Start.cmd", "Stop.cmd", "converter.sh", ".env.essentials", "compose.yaml"}
REPO = "https://github.com/paladini/i-love-open-converter"


class DownloadsTest(unittest.TestCase):
    def test_setup_in_both_languages(self):
        cases = [
            ({}, PREVIEW, f"archive/{PREVIEW}.zip", ("Download ZIP", "Baixar ZIP")),
            (
                {**RELEASE, "assets": []},
                TAG,
                f"archive/refs/tags/{TAG}.zip",
                ("Download ZIP", "Baixar ZIP"),
            ),
            (
                RELEASE,
                TAG,
                f"releases/download/{TAG}/{BUNDLE}",
                ("Get quick-start ZIP", "Baixar ZIP de início rápido"),
            ),
        ]
        with TemporaryDirectory() as folder:
            output = Path(folder)
            for metadata, ref, target, labels in cases:
                build(output, *download_paths(metadata, FILES))
                for page, label in zip(("index.html", "pt-br.html"), labels, strict=True):
                    with self.subTest(page=page, target=target):
                        html = (output / page).read_text(encoding="utf-8")
                        self.assertIn(f'class="primary" href="{REPO}/{target}">{label}', html)
                        self.assertIn(f'href="{REPO}/tree/{ref}"', html)
                        self.assertIn(f'href="{REPO}/blob/{ref}/README', html)
                        self.assertIn("cp .env.essentials .env", html)
                        self.assertEqual("<div hidden>" in html, ref == PREVIEW)

    def test_incompatible_release_retains_preview(self):
        for change in [{"isDraft": True}, {"isPrerelease": True}, {"tagName": "v2.0.0-rc1"}]:
            self.assertEqual(download_paths(RELEASE | change, FILES)[0], PREVIEW)
        for missing in FILES:
            self.assertEqual(download_paths(RELEASE, FILES - {missing})[0], PREVIEW)

    def test_missing_or_incomplete_upload_uses_matching_source_archive(self):
        for change in [{"state": "starter"}, {"size": 0}, {"name": "other.zip"}]:
            metadata = RELEASE | {"assets": [ASSET | change]}
            self.assertEqual(download_paths(metadata, FILES), (TAG, f"archive/refs/tags/{TAG}.zip"))

    def test_future_release_never_reuses_an_old_bundle(self):
        metadata = RELEASE | {"tagName": "v2.10.1"}
        self.assertEqual(download_paths(metadata, FILES)[1], "archive/refs/tags/v2.10.1.zip")
        bundle = "i-love-open-converter-2.10.1-quick-start.zip"
        metadata["assets"] = [ASSET, ASSET | {"name": bundle}]
        self.assertEqual(download_paths(metadata, FILES)[1], f"releases/download/v2.10.1/{bundle}")


if __name__ == "__main__":
    unittest.main()
