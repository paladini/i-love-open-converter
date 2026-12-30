from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

import pymupdf
from pyhanko.pdf_utils.reader import PdfFileReader

MAX_PDF_TEXT_EDIT_CHANGES = 50
MAX_PDF_TEXT_RUNS_PER_PAGE = 500
MAX_PDF_TEXT_RUN_CHARACTERS = 1_000
MAX_PDF_REPLACEMENT_CHARACTERS = 500
_SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")
_FONT_STYLE_SUFFIX = re.compile(
    r"(?:ultralight|extralight|semibold|demibold|extrabold|bold|italic|oblique|"
    r"regular|roman|medium|light|book|black|condensed|narrow)$"
)
_FORBIDDEN_ACCESSIBILITY_MARKERS = re.compile(rb"/(?:ActualText|Alt|StructTreeRoot)\b")


class PdfTextEditError(Exception):
    """A selected PDF text run cannot be edited without risking other content."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class _FontSpec:
    font: pymupdf.Font
    source_id: int
    fontfile_data: bytes | None
    extension: str | None
    base14_name: str | None


@dataclass(frozen=True)
class _TextRun:
    index: int
    text: str
    rectangle: pymupdf.Rect
    characters: tuple[pymupdf.Rect, ...]
    span: dict[str, Any]
    direction: tuple[float, float]
    writing_mode: int
    render_type: int | None


def document_has_accessibility_text(document: pymupdf.Document) -> bool:
    """Detect tagged or alternate text that a visual text edit cannot safely update."""

    def contains_forbidden(data: bytes) -> bool:
        decoded = re.sub(rb"#([0-9a-fA-F]{2})", lambda match: bytes([int(match[1], 16)]), data)
        return bool(_FORBIDDEN_ACCESSIBILITY_MARKERS.search(decoded))

    for xref in range(1, document.xref_length()):
        if contains_forbidden(document.xref_object(xref).encode("utf-8")):
            return True
        if not document.xref_is_stream(xref):
            continue
        subtype = document.xref_get_key(xref, "Subtype")
        if subtype == ("name", "/Image"):
            continue
        stream = document.xref_stream(xref) or b""
        if contains_forbidden(stream) or re.search(
            rb"(?<![A-Za-z])(?:BDC|BMC)(?![A-Za-z])", stream
        ):
            return True
    return False


def _document_signature_flags(document: pymupdf.Document) -> int:
    return document.get_sigflags()


def _has_embedded_pdf_signatures(document: pymupdf.Document) -> bool:
    source_name = getattr(document, "name", None)
    if source_name:
        source_path = Path(source_name)
        if source_path.is_file():
            try:
                with source_path.open("rb") as source:
                    return bool(PdfFileReader(source).embedded_signatures)
            except Exception as exc:
                raise PdfTextEditError("signature_state_unknown") from exc

    try:
        with BytesIO(document.tobytes()) as source:
            return bool(PdfFileReader(source).embedded_signatures)
    except Exception as exc:
        raise PdfTextEditError("signature_state_unknown") from exc


def document_has_signature_fields(document: pymupdf.Document) -> bool | None:
    """Return True for signed PDFs, False for verified unsigned PDFs, or None if unknown."""
    try:
        flags = _document_signature_flags(document)
        if flags == 3:
            return True
        if flags not in {-1, 0, 1}:
            return None
        return _has_embedded_pdf_signatures(document)
    except Exception:
        return None


def _normalized_font_name(name: str) -> str:
    return _SUBSET_PREFIX.sub("", name).casefold().replace(" ", "")


def _styleless_font_name(name: str) -> str:
    normalized = _normalized_font_name(name)
    while match := _FONT_STYLE_SUFFIX.search(normalized):
        normalized = normalized[: match.start()]
    return normalized


def _font_spec(
    document: pymupdf.Document,
    page: pymupdf.Page,
    span: dict[str, Any],
    cache: dict[tuple[int, str], _FontSpec | None],
) -> _FontSpec | None:
    span_name = str(span.get("font", ""))
    normalized_name = _normalized_font_name(span_name)
    matching_fonts = []
    for font_info in page.get_fonts(full=True):
        if len(font_info) < 4:
            continue
        basefont = str(font_info[3])
        resource_name = str(font_info[4]) if len(font_info) > 4 else ""
        normalized_basefont = _normalized_font_name(basefont)
        normalized_resource = _normalized_font_name(resource_name)
        if normalized_name in {normalized_basefont, normalized_resource}:
            matching_fonts.append((0, font_info))
        elif _styleless_font_name(normalized_name) == _styleless_font_name(normalized_basefont):
            matching_fonts.append((1, font_info))
    if not matching_fonts:
        return None
    best_score = min(score for score, _ in matching_fonts)
    best_matches = [font_info for score, font_info in matching_fonts if score == best_score]
    if len({int(font_info[0]) for font_info in best_matches}) != 1:
        return None

    matching_font = best_matches[0]
    xref = int(matching_font[0])
    basefont = str(matching_font[3])
    base14_font = next(
        (
            (alias, canonical)
            for alias, canonical in pymupdf.Base14_fontdict.items()
            if canonical.casefold() == basefont.casefold()
        ),
        None,
    )
    base14_name = None
    if base14_font is not None:
        base14_name = next(
            (
                alias
                for alias, canonical in pymupdf.Base14_fontdict.items()
                if canonical == base14_font[1] and len(alias) <= 4
            ),
            base14_font[0],
        )
    key = (xref, base14_name or "")
    if key in cache:
        return cache[key]
    if base14_name:
        try:
            result = _FontSpec(pymupdf.Font(base14_name), xref, None, None, base14_name)
        except RuntimeError, ValueError:
            result = None
        cache[key] = result
        return result

    if xref <= 0:
        cache[key] = None
        return None
    try:
        _, extension, _, font_data = document.extract_font(xref)
        extension = str(extension).casefold().lstrip(".")
        if not font_data or extension not in {"ttf", "otf"}:
            cache[key] = None
            return None
        font = pymupdf.Font(fontbuffer=font_data)
    except RuntimeError, ValueError, TypeError:
        cache[key] = None
        return None
    result = _FontSpec(font, xref, font_data, extension, None)
    cache[key] = result
    return result


def _iter_text_runs(page: pymupdf.Page) -> list[_TextRun]:
    output: list[_TextRun] = []
    raw = page.get_text("rawdict")
    traces_by_text: dict[str, list[dict[str, Any]]] = {}
    for trace in page.get_texttrace():
        trace_text = "".join(chr(int(character[0])) for character in trace.get("chars", ()))
        traces_by_text.setdefault(trace_text, []).append(trace)
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            direction = tuple(float(value) for value in line.get("dir", (1, 0)))
            writing_mode = int(line.get("wmode", 0))
            for span in line.get("spans", []):
                characters = span.get("chars", [])
                text = "".join(str(character.get("c", "")) for character in characters)
                if not text:
                    continue
                rectangle = pymupdf.Rect(span.get("bbox", (0, 0, 0, 0)))
                char_rectangles = tuple(
                    pymupdf.Rect(character.get("bbox", (0, 0, 0, 0)))
                    for character in characters
                    if character.get("c")
                )
                matching_traces = [
                    trace
                    for trace in traces_by_text.get(text, [])
                    if _intersects(rectangle, pymupdf.Rect(trace.get("bbox", (0, 0, 0, 0))))
                ]
                render_type = int(matching_traces[0]["type"]) if len(matching_traces) == 1 else None
                output.append(
                    _TextRun(
                        len(output),
                        text,
                        rectangle,
                        char_rectangles,
                        span,
                        (float(direction[0]), float(direction[1])),
                        writing_mode,
                        render_type,
                    )
                )
    return output


def _intersects(first: pymupdf.Rect, second: pymupdf.Rect) -> bool:
    return not first.is_empty and not second.is_empty and first.intersects(second)


def _page_obstacles(
    page: pymupdf.Page,
) -> tuple[tuple[str, tuple[pymupdf.Rect, ...]], ...] | None:
    try:
        return (
            (
                "overlapping_image",
                tuple(pymupdf.Rect(image["bbox"]) for image in page.get_image_info(xrefs=True)),
            ),
            (
                "overlapping_drawing",
                tuple(
                    pymupdf.Rect(drawing.get("rect", pymupdf.Rect()))
                    for drawing in page.get_drawings()
                ),
            ),
            (
                "overlapping_annotation",
                tuple(pymupdf.Rect(annotation.rect) for annotation in page.annots() or ()),
            ),
            (
                "overlapping_form_field",
                tuple(pymupdf.Rect(widget.rect) for widget in page.widgets() or ()),
            ),
            (
                "overlapping_link",
                tuple(pymupdf.Rect(link.get("from", (0, 0, 0, 0))) for link in page.get_links()),
            ),
        )
    except RuntimeError, ValueError, TypeError:
        return None


def _text_run_block_reason(
    run: _TextRun,
    runs: list[_TextRun],
    selected_indices: set[int],
    obstacles: tuple[tuple[str, tuple[pymupdf.Rect, ...]], ...] | None,
) -> str | None:
    if (
        run.writing_mode != 0
        or len(run.direction) != 2
        or not math.isclose(run.direction[0], 1.0, abs_tol=0.01)
        or not math.isclose(run.direction[1], 0.0, abs_tol=0.01)
    ):
        return "unsupported_text_direction"
    if len(run.text) > MAX_PDF_TEXT_RUN_CHARACTERS:
        return "text_run_too_long"
    if run.rectangle.is_empty or not run.rectangle.is_valid:
        return "unsupported_text_geometry"
    if run.render_type != 0:
        return "unsupported_text_rendering"

    for other in runs:
        if other.index in selected_indices or not _intersects(run.rectangle, other.rectangle):
            continue
        if any(_intersects(run.rectangle, char_rect) for char_rect in other.characters):
            return "overlapping_text"

    if obstacles is None:
        return "unsupported_page_structure"
    for reason, rectangles in obstacles:
        if any(_intersects(run.rectangle, rectangle) for rectangle in rectangles):
            return reason
    return None


def _visible_rectangle(page: pymupdf.Page, rectangle: pymupdf.Rect) -> list[float] | None:
    visible = rectangle * page.rotation_matrix
    visible &= page.rect
    width, height = page.rect.width, page.rect.height
    if visible.is_empty or width <= 0 or height <= 0:
        return None
    return [visible.x0 / width, visible.y0 / height, visible.x1 / width, visible.y1 / height]


def inspect_pdf_text_page(document: pymupdf.Document, page_number: int) -> dict[str, Any]:
    """List text runs on a one-based page with conservative editability flags."""
    if not 1 <= page_number <= document.page_count:
        raise PdfTextEditError("invalid_page")
    page = document[page_number - 1]
    runs = _iter_text_runs(page)
    if len(runs) > MAX_PDF_TEXT_RUNS_PER_PAGE:
        return {"status": "too_many_runs", "reason": "too_many_text_runs", "runs": []}
    if not runs:
        return {"status": "no_text", "reason": "no_selectable_text", "runs": []}

    signature_document = document_has_signature_fields(document)
    if signature_document is not False:
        reason = "signed_document" if signature_document else "signature_state_unknown"
        return {
            "status": "unsupported",
            "reason": reason,
            "runs": [
                {
                    "index": run.index,
                    "text": run.text[:MAX_PDF_TEXT_RUN_CHARACTERS],
                    "rectangle": _visible_rectangle(page, run.rectangle),
                    "can_delete": False,
                    "can_replace": False,
                    "reason": reason,
                }
                for run in runs
            ],
        }

    tagged_document = document_has_accessibility_text(document)
    document_reason = "tagged_document" if tagged_document else None
    font_cache: dict[tuple[int, str], _FontSpec | None] = {}
    obstacles = _page_obstacles(page)
    result = []
    for run in runs:
        reason = None
        if tagged_document:
            reason = "tagged_document"
        else:
            reason = _text_run_block_reason(run, runs, {run.index}, obstacles)
        rectangle = _visible_rectangle(page, run.rectangle)
        if rectangle is None:
            reason = reason or "unsupported_text_geometry"
        font = _font_spec(document, page, run.span, font_cache) if reason is None else None
        result.append(
            {
                "index": run.index,
                "text": run.text[:MAX_PDF_TEXT_RUN_CHARACTERS],
                "rectangle": rectangle,
                "can_delete": reason is None,
                "can_replace": reason is None and font is not None,
                "reason": reason or ("unsupported_font" if font is None else None),
            }
        )

    status = "editable" if any(item["can_delete"] for item in result) else "unsupported"
    return {"status": status, "reason": document_reason, "runs": result}


def validate_pdf_text_edit_options(
    options: dict[str, Any], page_count: int | None
) -> list[dict[str, Any]]:
    changes = options.get("changes")
    language = options.get("language", "en")
    if set(options) - {"changes", "language"} or language not in {"pt-BR", "en"}:
        raise PdfTextEditError("invalid_options")
    if not isinstance(changes, list):
        raise PdfTextEditError("invalid_options")
    if not 1 <= len(changes) <= MAX_PDF_TEXT_EDIT_CHANGES:
        raise PdfTextEditError("invalid_options")
    normalized = []
    seen: set[tuple[int, int]] = set()
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"page", "run_index", "text"}:
            raise PdfTextEditError("invalid_options")
        page = change["page"]
        run_index = change["run_index"]
        text = change["text"]
        if (
            type(page) is not int
            or page < 1
            or (page_count is not None and page > page_count)
            or type(run_index) is not int
            or not 0 <= run_index < MAX_PDF_TEXT_RUNS_PER_PAGE
            or not isinstance(text, str)
            or len(text) > MAX_PDF_REPLACEMENT_CHARACTERS
            or "\n" in text
            or "\r" in text
            or "\x00" in text
            or (text and not text.strip())
            or any(unicodedata.bidirectional(char) in {"R", "AL", "AN"} for char in text)
        ):
            raise PdfTextEditError("invalid_options")
        key = (page, run_index)
        if key in seen:
            raise PdfTextEditError("invalid_options")
        seen.add(key)
        normalized.append({"page": page, "run_index": run_index, "text": text})
    return normalized


def _span_font_matches_glyphs(font: pymupdf.Font, text: str) -> bool:
    try:
        return all(font.has_glyph(ord(char)) for char in text)
    except RuntimeError, ValueError, TypeError:
        return False


def _change_font_size(run: _TextRun) -> float:
    size = float(run.span.get("size", 0))
    if not math.isfinite(size) or not 0.5 <= size <= 200:
        raise PdfTextEditError("unsupported_text_geometry")
    return size


def apply_pdf_text_edits(
    document: pymupdf.Document,
    changes: list[dict[str, Any]],
    output_path: Path,
    output_dir: Path,
) -> None:
    """Apply validated text-run changes and verify the old selectable text is gone."""
    changes = validate_pdf_text_edit_options({"changes": changes}, document.page_count)
    signature_document = document_has_signature_fields(document)
    if signature_document is None:
        raise PdfTextEditError("signature_state_unknown")
    if signature_document:
        raise PdfTextEditError("signed_document")
    if document_has_accessibility_text(document):
        raise PdfTextEditError("tagged_document")

    changes_by_page: dict[int, list[dict[str, Any]]] = {}
    for change in changes:
        changes_by_page.setdefault(change["page"], []).append(change)
    verification: list[tuple[int, pymupdf.Rect, str]] = []
    font_files: dict[int, Path] = {}

    for page_number, page_changes in changes_by_page.items():
        page = document[page_number - 1]
        runs = _iter_text_runs(page)
        if len(runs) > MAX_PDF_TEXT_RUNS_PER_PAGE:
            raise PdfTextEditError("too_many_text_runs")
        selected_indices = {change["run_index"] for change in page_changes}
        if len(selected_indices) != len(page_changes) or any(
            index >= len(runs) for index in selected_indices
        ):
            raise PdfTextEditError("stale_selection")
        selected_rectangles = [runs[index].rectangle for index in selected_indices]
        if any(
            _intersects(first, second)
            for index, first in enumerate(selected_rectangles)
            for second in selected_rectangles[index + 1 :]
        ):
            raise PdfTextEditError("unsafe_selection")

        prepared = []
        font_cache: dict[tuple[int, str], _FontSpec | None] = {}
        obstacles = _page_obstacles(page)
        for change in page_changes:
            run = runs[change["run_index"]]
            reason = _text_run_block_reason(run, runs, selected_indices, obstacles)
            if reason:
                raise PdfTextEditError("unsafe_selection")
            replacement = change["text"]
            if replacement == run.text:
                raise PdfTextEditError("no_change")
            if replacement:
                font = _font_spec(document, page, run.span, font_cache)
                if font is None or not _span_font_matches_glyphs(font.font, replacement):
                    raise PdfTextEditError("unsupported_font")
                size = _change_font_size(run)
                try:
                    new_width = font.font.text_length(replacement, size)
                except (RuntimeError, ValueError, TypeError) as exc:
                    raise PdfTextEditError("unsupported_font") from exc
                if not math.isfinite(new_width) or new_width > run.rectangle.width + 0.25:
                    raise PdfTextEditError("replacement_too_wide")
                color_value = int(run.span.get("color", 0))
                color = (
                    ((color_value >> 16) & 255) / 255,
                    ((color_value >> 8) & 255) / 255,
                    (color_value & 255) / 255,
                )
                alpha = run.span.get("alpha", 255)
                if type(alpha) is not int or not 0 <= alpha <= 255:
                    raise PdfTextEditError("unsupported_text_rendering")
                font_name = font.base14_name or f"OCText{font.source_id}"
                font_path = None
                if font.fontfile_data is not None:
                    font_path = font_files.get(font.source_id)
                    if font_path is None:
                        font_path = (
                            output_dir
                            / f"text-edit-font-{font.source_id}.{font.extension or 'ttf'}"
                        )
                        font_path.write_bytes(font.fontfile_data)
                        font_files[font.source_id] = font_path
                prepared.append(
                    (run, replacement, font_name, font_path, font, size, color, alpha / 255)
                )
            else:
                prepared.append((run, replacement, None, None, None, None, None, None))

        for run, _, _, _, _, _, _, _ in prepared:
            # PyMuPDF accepts False to disable the redaction fill.
            page.add_redact_annot(run.rectangle, fill=False, cross_out=False)  # ty: ignore[invalid-argument-type]
            verification.append((page_number, run.rectangle, run.text))

        page.apply_redactions(images=0, graphics=0, text=0)

        for run, replacement, font_name, font_path, _, size, color, opacity in prepared:
            if not replacement or not font_name or size is None or opacity is None:
                continue
            origin = run.span["origin"]
            page.insert_text(
                (float(origin[0]), float(origin[1])),
                replacement,
                fontsize=size,
                fontname=font_name,
                fontfile=str(font_path) if font_path else None,
                color=color,
                fill_opacity=opacity,
                overlay=True,
            )

    try:
        document.save(output_path, garbage=4, deflate=True, use_objstms=True)
    finally:
        for path in font_files.values():
            path.unlink(missing_ok=True)

    with pymupdf.open(output_path) as verified:
        for page_number, rectangle, old_text in verification:
            page = verified[page_number - 1]
            for run in _iter_text_runs(page):
                if _intersects(rectangle, run.rectangle) and old_text == run.text:
                    raise PdfTextEditError("verification_failed")
