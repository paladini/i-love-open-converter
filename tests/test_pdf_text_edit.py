from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from i_love_open_converter import pdf_constants, pdf_text_edit


def _source_pdf(
    *, image_background: bool = False, overlap: bool = False, adjacent_artwork: bool = False
) -> bytes:
    document = pymupdf.open()
    for page_number in range(2):
        page = document.new_page(width=320, height=220)
        if image_background and page_number == 0:
            page.draw_rect(pymupdf.Rect(0, 0, 320, 220), color=None, fill=(0.95, 0.95, 0.95))
            page.insert_image(
                pymupdf.Rect(20, 20, 300, 200),
                stream=_solid_png(),
            )
        if adjacent_artwork and page_number == 0:
            page.insert_image(pymupdf.Rect(230, 20, 280, 60), stream=_solid_png())
            page.draw_rect(pymupdf.Rect(200, 150, 280, 190), color=(0, 0, 0), width=1)
        page.insert_text((40, 70), f"Replace {page_number + 1}", fontname="helv", fontsize=12)
        page.insert_text((40, 120), "Keep this line", fontname="helv", fontsize=12)
        if overlap and page_number == 0:
            page.insert_text((40, 70), "Overlay", fontname="helv", fontsize=12)
    data = document.tobytes()
    document.close()
    return data


def _solid_png() -> bytes:
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", (20, 20), (245, 245, 245)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_text_runs_are_editable_and_rotation_cropbox_coordinates_match_preview():
    document = pymupdf.open(stream=_source_pdf(), filetype="pdf")
    page = document[0]
    page.set_cropbox(pymupdf.Rect(10, 10, 310, 210))
    page.set_rotation(90)

    result = pdf_text_edit.inspect_pdf_text_page(document, 1)
    raw = page.get_text("rawdict")
    span = raw["blocks"][0]["lines"][0]["spans"][0]
    visible = pymupdf.Rect(span["bbox"]) * page.rotation_matrix
    expected = [
        visible.x0 / page.rect.width,
        visible.y0 / page.rect.height,
        visible.x1 / page.rect.width,
        visible.y1 / page.rect.height,
    ]

    assert result["status"] == "editable"
    assert result["runs"][0]["can_replace"] is True
    assert result["runs"][0]["rectangle"] == pytest.approx(expected)

    document.close()


@pytest.mark.parametrize("replacement", ["Changed", ""])
def test_text_edits_replace_or_remove_only_the_selected_run(tmp_path, replacement):
    source = tmp_path / "source.pdf"
    destination = tmp_path / "edited.pdf"
    source.write_bytes(_source_pdf())
    document = pymupdf.open(source)
    changes = pdf_text_edit.validate_pdf_text_edit_options(
        {"changes": [{"page": 1, "run_index": 0, "text": replacement}]}, document.page_count
    )

    pdf_text_edit.apply_pdf_text_edits(document, changes, destination, tmp_path)
    document.close()

    with pymupdf.open(destination) as result:
        first_page = result[0].get_text()
        second_page = result[1].get_text()
        assert "Replace 1" not in first_page
        assert "Keep this line" in first_page
        assert "Replace 2" in second_page
        if replacement:
            assert replacement in first_page


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_text_replacement_preserves_orientation_on_rotated_cropped_pages(tmp_path, rotation):
    source = tmp_path / "rotated-source.pdf"
    destination = tmp_path / "rotated-edited.pdf"
    source.write_bytes(_source_pdf())
    document = pymupdf.open(source)
    page = document[0]
    page.set_cropbox(pymupdf.Rect(10, 10, 310, 210))
    page.set_rotation(rotation)
    original = pdf_text_edit._iter_text_runs(page)[0]
    changes = pdf_text_edit.validate_pdf_text_edit_options(
        {"changes": [{"page": 1, "run_index": original.index, "text": "Changed"}]},
        document.page_count,
    )

    pdf_text_edit.apply_pdf_text_edits(document, changes, destination, tmp_path)
    document.close()

    with pymupdf.open(destination) as result:
        edited = next(
            run for run in pdf_text_edit._iter_text_runs(result[0]) if run.text == "Changed"
        )
        assert edited.direction == pytest.approx(original.direction)
        assert edited.writing_mode == original.writing_mode


def test_text_replacement_preserves_source_opacity(tmp_path):
    source = tmp_path / "transparent-source.pdf"
    destination = tmp_path / "transparent-edited.pdf"
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((40, 70), "Faint", fontname="helv", fontsize=12, fill_opacity=0.25)
    source.write_bytes(document.tobytes())
    document.close()
    document = pymupdf.open(source)
    changes = pdf_text_edit.validate_pdf_text_edit_options(
        {"changes": [{"page": 1, "run_index": 0, "text": "Pale"}]}, document.page_count
    )

    pdf_text_edit.apply_pdf_text_edits(document, changes, destination, tmp_path)
    document.close()

    with pymupdf.open(destination) as result:
        page = result[0]
        edited = next(run for run in pdf_text_edit._iter_text_runs(page) if run.text == "Pale")
        assert edited.span["alpha"] == 64
        trace = next(
            trace
            for trace in page.get_texttrace()
            if "".join(chr(char[0]) for char in trace["chars"]) == "Pale"
        )
        assert trace["opacity"] == pytest.approx(0.25)


def test_text_replacement_reuses_embedded_font(tmp_path):
    source = tmp_path / "embedded-font-source.pdf"
    destination = tmp_path / "embedded-font-edited.pdf"
    font_path = Path(pdf_text_edit.__file__).parent / "static/fonts/DejaVuSans.ttf"
    document = pymupdf.open()
    document.new_page().insert_text(
        (40, 70), "Faint", fontname="SourceFont", fontfile=str(font_path), fontsize=12
    )
    source.write_bytes(document.tobytes())
    document.close()
    document = pymupdf.open(source)
    original_font = pdf_text_edit._iter_text_runs(document[0])[0].span["font"]
    changes = pdf_text_edit.validate_pdf_text_edit_options(
        {"changes": [{"page": 1, "run_index": 0, "text": "Pale"}]}, document.page_count
    )

    pdf_text_edit.apply_pdf_text_edits(document, changes, destination, tmp_path)
    document.close()

    with pymupdf.open(destination) as result:
        edited = next(run for run in pdf_text_edit._iter_text_runs(result[0]) if run.text == "Pale")
        assert edited.span["font"] == original_font


def test_non_fill_text_rendering_is_not_editable():
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((40, 70), "Outlined", fontname="helv", fontsize=12, render_mode=1)

    result = pdf_text_edit.inspect_pdf_text_page(document, 1)

    assert result["runs"][0]["can_delete"] is False
    assert result["runs"][0]["reason"] == "unsupported_text_rendering"
    document.close()


@pytest.mark.parametrize(
    ("kwargs", "expected_reason"),
    [
        ({"image_background": True}, "overlapping_image"),
        ({"overlap": True}, "overlapping_text"),
    ],
)
def test_runs_that_overlap_unrelated_content_are_not_editable(kwargs, expected_reason):
    document = pymupdf.open(stream=_source_pdf(**kwargs), filetype="pdf")

    result = pdf_text_edit.inspect_pdf_text_page(document, 1)

    assert result["runs"][0]["can_delete"] is False
    assert result["runs"][0]["reason"] == expected_reason
    document.close()


def test_drawings_over_text_are_not_editable():
    document = pymupdf.open(stream=_source_pdf(), filetype="pdf")
    document[0].draw_rect(pymupdf.Rect(38, 55, 140, 74), color=(0, 0, 0), width=1)

    result = pdf_text_edit.inspect_pdf_text_page(document, 1)

    assert result["runs"][0]["can_delete"] is False
    assert result["runs"][0]["reason"] == "overlapping_drawing"
    document.close()


def test_signed_and_tagged_documents_fail_closed(monkeypatch):
    document = pymupdf.open(stream=_source_pdf(), filetype="pdf")
    monkeypatch.setattr(pdf_text_edit, "document_has_signature_fields", lambda _: True)
    signed = pdf_text_edit.inspect_pdf_text_page(document, 1)
    assert signed["reason"] == "signed_document"
    assert not any(run["can_delete"] for run in signed["runs"])

    monkeypatch.setattr(pdf_text_edit, "document_has_signature_fields", lambda _: False)
    monkeypatch.setattr(pdf_text_edit, "document_has_accessibility_text", lambda _: True)
    tagged = pdf_text_edit.inspect_pdf_text_page(document, 1)
    assert tagged["reason"] == "tagged_document"
    assert not any(run["can_delete"] for run in tagged["runs"])
    document.close()


def test_inconclusive_signature_state_disables_edits_and_creates_no_output(tmp_path, monkeypatch):
    document = pymupdf.open(stream=_source_pdf(), filetype="pdf")

    def fail_signature_read(_):
        raise pdf_text_edit.PdfTextEditError("signature_state_unknown")

    monkeypatch.setattr(pdf_text_edit, "_document_signature_flags", lambda _: -1)
    monkeypatch.setattr(pdf_text_edit, "_has_embedded_pdf_signatures", fail_signature_read)

    inspection = pdf_text_edit.inspect_pdf_text_page(document, 1)
    output = tmp_path / "edited.pdf"
    with pytest.raises(pdf_text_edit.PdfTextEditError, match="signature_state_unknown"):
        pdf_text_edit.apply_pdf_text_edits(
            document,
            [{"page": 1, "run_index": 0, "text": "Changed"}],
            output,
            tmp_path,
        )

    assert inspection["status"] == "unsupported"
    assert inspection["reason"] == "signature_state_unknown"
    assert not output.exists()
    document.close()


def test_empty_signature_field_is_not_mistaken_for_a_signed_pdf():
    document = pymupdf.open(stream=_source_pdf(), filetype="pdf")
    widget = pymupdf.Widget()
    widget.field_type = pdf_constants.PDF_WIDGET_TYPE_SIGNATURE
    widget.field_name = "EmptySignature"
    widget.rect = pymupdf.Rect(200, 20, 260, 40)
    document[0].add_widget(widget)
    document.xref_set_key(document.pdf_catalog(), "AcroForm/SigFlags", "1")

    assert document.get_sigflags() == 1
    assert pdf_text_edit.document_has_signature_fields(document) is False
    result = pdf_text_edit.inspect_pdf_text_page(document, 1)
    assert result["status"] == "editable"
    assert result["runs"][0]["can_delete"] is True
    document.close()


@pytest.mark.parametrize(
    "changes",
    [
        [],
        [{"page": True, "run_index": 0, "text": "x"}],
        [{"page": 1, "run_index": True, "text": "x"}],
        [{"page": 1, "run_index": 0, "text": "two\nlines"}],
        [{"page": 1, "run_index": 0, "text": "x", "rectangle": [0, 0, 1, 1]}],
        [
            {"page": 1, "run_index": 0, "text": "x"},
            {"page": 1, "run_index": 0, "text": "y"},
        ],
    ],
)
def test_text_edit_options_reject_invalid_or_client_supplied_geometry(changes):
    with pytest.raises(pdf_text_edit.PdfTextEditError):
        pdf_text_edit.validate_pdf_text_edit_options({"changes": changes}, 2)


def test_apply_rejects_pages_over_the_text_run_limit(tmp_path, monkeypatch):
    document = pymupdf.open(stream=_source_pdf(), filetype="pdf")
    original_iter = pdf_text_edit._iter_text_runs
    monkeypatch.setattr(
        pdf_text_edit,
        "_iter_text_runs",
        lambda page: original_iter(page) * 251,
    )
    changes = [{"page": 1, "run_index": 0, "text": "Changed"}]

    with pytest.raises(pdf_text_edit.PdfTextEditError, match="too_many_text_runs"):
        pdf_text_edit.apply_pdf_text_edits(document, changes, tmp_path / "edited.pdf", tmp_path)
    document.close()


def test_page_without_selectable_text_is_classified_as_a_scan():
    document = pymupdf.open()
    page = document.new_page()
    page.insert_image(pymupdf.Rect(20, 20, 100, 100), stream=_solid_png())

    result = pdf_text_edit.inspect_pdf_text_page(document, 1)

    assert result["status"] == "no_text"
    assert result["reason"] == "no_selectable_text"
    assert result["runs"] == []
    document.close()


def test_edit_preserves_adjacent_images_and_vector_artwork(tmp_path):
    document = pymupdf.open(
        stream=_source_pdf(adjacent_artwork=True),
        filetype="pdf",
    )
    original_page = document[0]
    original_images = [info["bbox"] for info in original_page.get_image_info()]
    original_drawings = [tuple(drawing["rect"]) for drawing in original_page.get_drawings()]
    output = tmp_path / "edited.pdf"

    pdf_text_edit.apply_pdf_text_edits(
        document,
        [{"page": 1, "run_index": 0, "text": "Changed"}],
        output,
        tmp_path,
    )
    document.close()

    with pymupdf.open(output) as edited:
        page = edited[0]
        assert "Changed" in page.get_text()
        assert len(page.get_image_info()) == len(original_images) == 1
        assert page.get_image_info()[0]["bbox"] == pytest.approx(original_images[0])
        edited_drawings = [tuple(drawing["rect"]) for drawing in page.get_drawings()]
        assert len(edited_drawings) == len(original_drawings) == 1
        assert edited_drawings[0] == pytest.approx(original_drawings[0])
