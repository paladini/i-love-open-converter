"""Exercise PDF rotation and Markdown export with local synthetic files."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pymupdf

from i_love_open_converter.markdown_worker import main as export_markdown
from i_love_open_converter.pdf_ops import process_pdf

with tempfile.TemporaryDirectory(prefix="pdf-profile-smoke-") as temporary:
    root = Path(temporary)
    source = root / "source.pdf"
    document = pymupdf.open()
    document.new_page().insert_text((40, 60), "Offline PDF profile smoke")
    document.save(source)
    document.close()

    rotated_files, content_type = process_pdf(
        "pdf.rotate", [(source, source.name)], {"degrees": 90}, root / "rotated"
    )
    if content_type != "application/pdf" or len(rotated_files) != 1:
        raise RuntimeError("PDF rotation did not return one PDF")
    with pymupdf.open(rotated_files[0]) as result:
        if result.page_count != 1 or result[0].rotation != 90:
            raise RuntimeError("Rotated PDF did not preserve the requested page rotation")
        if "Offline PDF profile smoke" not in result[0].get_text():
            raise RuntimeError("Rotated PDF did not preserve selectable text")
    print("PDF_PROFILE_SMOKE_OK: PDF rotation completed and retained page content")

    markdown_output = root / "markdown"
    markdown_output.mkdir()
    export_markdown(source, markdown_output)
    markdown = (markdown_output / "document.md").read_text(encoding="utf-8")
    if "Offline PDF profile smoke" not in markdown:
        raise RuntimeError("PDF Markdown export did not preserve selectable text")
    print("PDF_PROFILE_SMOKE_OK: PDF exported to Markdown offline")
