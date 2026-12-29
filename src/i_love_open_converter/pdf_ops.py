from __future__ import annotations

import base64
import functools
import hashlib
import html
import math
import os
import re
import socket
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any
from xml.etree import ElementTree

import pymupdf
from PIL import Image, ImageChops, ImageDraw, ImageOps

from . import pdf_constants
from .feature_runtime import (
    install_feature_exception_fallbacks,
    lazy_feature_attribute,
    load_feature_symbols,
)
from .pdf_image_order import image_order

if TYPE_CHECKING:
    from .html_ops import HtmlConversionError, convert_html, convert_html_to_images
    from .ocr_ops import MAX_OCR_PAGES, NoOcrTextError, OcrProcessingError, make_searchable_pdf
    from .pdf_archive import convert_pdfa
    from .pdf_signatures import PdfSignatureError, sign_pdf_with_certificate, verify_pdf_signatures
    from .pdf_text_edit import (
        PdfTextEditError,
        apply_pdf_text_edits,
        validate_pdf_text_edit_options,
    )
    from .pdf_translation import InvalidTranslatedPdfError, translate_pdf

install_feature_exception_fallbacks(globals())


class InvalidPdfError(Exception):
    """The input is not a readable PDF."""


class PdfPasswordError(InvalidPdfError):
    """A source PDF needs a password or the supplied password was rejected."""

    code = "pdf_password_required"

    def __init__(self, file_index: int | None = None, filename: str | None = None) -> None:
        super().__init__(self.code)
        self.file_index = file_index
        self.filename = filename


class PdfPasswordRequiredError(PdfPasswordError):
    code = "pdf_password_required"


class PdfPasswordInvalidError(PdfPasswordError):
    code = "pdf_password_invalid"


class NoEmbeddedImagesError(Exception):
    """The PDF has no extractable embedded images."""


class MarkdownConversionError(Exception):
    """Markdown processing failed or exceeded a resource limit."""


class WordConversionError(Exception):
    """DOCX processing failed or exceeded a resource limit."""


class WordUnavailableError(WordConversionError):
    """The required Linux network isolation is unavailable."""


class PowerPointConversionError(Exception):
    """PPTX processing failed or exceeded a resource limit."""


class PowerPointUnavailableError(PowerPointConversionError):
    """The required Linux network isolation is unavailable."""


class ExcelConversionError(Exception):
    """XLSX processing failed or exceeded a resource limit."""


class ExcelUnavailableError(ExcelConversionError):
    """The required Linux network isolation is unavailable."""


class NoSpreadsheetDataError(ExcelConversionError):
    """The PDF contains no detected table cells or selectable text."""


class NoSummaryTextError(Exception):
    """The PDF has no selectable text to summarize."""


class SummaryLimitError(Exception):
    """The PDF contains more text than the local summarizer accepts."""


MAX_SUMMARY_SENTENCES = 2_000
MAX_SUMMARY_OUTPUT_SENTENCES = 12
MAX_SUMMARY_CHARACTERS = 100_000
MAX_SUMMARY_CHUNK_TOKENS = 440
MAX_SPLIT_PAGE_OUTPUTS = 1_000


@functools.lru_cache(maxsize=1)
def _load_summary_model(model_path: str):
    import ctranslate2
    import sentencepiece

    path = Path(model_path)
    tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(path / "spiece.model"))
    translator = ctranslate2.Translator(str(path), device="cpu", inter_threads=1, intra_threads=1)
    return tokenizer, translator


def _summary_chunks(sentences: list[str], tokenizer) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    current_length = 0
    for sentence in sentences:
        tokens = tokenizer.encode(sentence, out_type=str)
        while len(tokens) > MAX_SUMMARY_CHUNK_TOKENS:
            if current:
                chunks.append(tokenizer.decode(current))
                current, current_length = [], 0
            chunks.append(tokenizer.decode(tokens[:MAX_SUMMARY_CHUNK_TOKENS]))
            tokens = tokens[MAX_SUMMARY_CHUNK_TOKENS:]
        if current and current_length + len(tokens) > MAX_SUMMARY_CHUNK_TOKENS:
            chunks.append(tokenizer.decode(current))
            current, current_length = [], 0
        current.extend(tokens)
        current_length += len(tokens)
    if current:
        chunks.append(tokenizer.decode(current))
    return chunks


def _generate_summary(text: str, tokenizer, translator) -> str:
    prompt = (
        "Summarize the following text in the same language as the source, "
        f"in no more than {MAX_SUMMARY_OUTPUT_SENTENCES} concise sentences. "
        "Keep only information supported by the source:\n{text}"
    )
    tokens = tokenizer.encode(prompt, out_type=str)
    result = translator.translate_batch(
        [tokens], beam_size=2, num_hypotheses=1, max_decoding_length=128
    )[0]
    return tokenizer.decode(result.hypotheses[0]).strip()


def _abstractive_summary(sentences: list[str]) -> str | None:
    model_path = os.getenv("LOCAL_SUMMARY_MODEL_DIR")
    if not model_path or not (Path(model_path) / "spiece.model").is_file():
        return None
    try:
        tokenizer, translator = _load_summary_model(model_path)
        pending = _summary_chunks(sentences, tokenizer)
        for _ in range(8):
            reduced = [_generate_summary(chunk, tokenizer, translator) for chunk in pending]
            reduced = [summary for summary in reduced if summary]
            if not reduced:
                return None
            if len(reduced) == 1:
                return reduced[0]
            pending = _summary_chunks(reduced, tokenizer)
        if len(pending) != 1:
            return None
        return _generate_summary(pending[0], tokenizer, translator)
    except ImportError, OSError, RuntimeError, ValueError:
        return None


def _rank_summary_sentences(sentences: list[str]) -> list[int]:
    if len(sentences) <= MAX_SUMMARY_OUTPUT_SENTENCES:
        return list(range(len(sentences)))

    tokenized = [
        re.findall(r"\b[\wÀ-ÖØ-öø-ÿ]{2,}\b", sentence.casefold()) for sentence in sentences
    ]
    document_frequency = Counter(token for terms in tokenized for token in set(terms))
    vectors: list[dict[str, float]] = []
    norms: list[float] = []
    for terms in tokenized:
        frequencies = Counter(terms)
        vector = {
            token: frequency
            * (math.log((1 + len(sentences)) / (1 + document_frequency[token])) + 1)
            for token, frequency in frequencies.items()
        }
        vectors.append(vector)
        norms.append(math.sqrt(sum(value * value for value in vector.values())))

    graph: list[dict[int, float]] = [dict() for _ in sentences]
    for left in range(len(sentences)):
        left_vector = vectors[left]
        for right in range(left + 1, len(sentences)):
            right_vector = vectors[right]
            if len(left_vector) < len(right_vector):
                smaller, larger = left_vector, right_vector
            else:
                smaller, larger = right_vector, left_vector
            dot = sum(value * larger.get(token, 0.0) for token, value in smaller.items())
            denominator = norms[left] * norms[right]
            similarity = dot / denominator if denominator else 0.0
            if similarity > 0:
                graph[left][right] = similarity
                graph[right][left] = similarity

    damping = 0.85
    ranks = [1 / len(sentences)] * len(sentences)
    weights = [sum(edges.values()) for edges in graph]
    for _ in range(30):
        updated = [(1 - damping) / len(sentences)] * len(sentences)
        for source, edges in enumerate(graph):
            if not weights[source]:
                continue
            share = damping * ranks[source] / weights[source]
            for target, weight in edges.items():
                updated[target] += share * weight
        ranks = updated

    selected = sorted(range(len(sentences)), key=lambda index: ranks[index], reverse=True)
    return sorted(selected[:MAX_SUMMARY_OUTPUT_SENTENCES])


def summarize_pdf(source: Path, destination: Path) -> None:
    sentences: list[str] = []
    text_characters = 0
    try:
        with pymupdf.open(source) as document:
            if not document.is_pdf or document.needs_pass or document.page_count < 1:
                raise InvalidPdfError
            if document.page_count > 100:
                raise SummaryLimitError
            for page in document:
                page_text = page.get_text("text")
                text_characters += len(page_text)
                if text_characters > MAX_SUMMARY_CHARACTERS:
                    raise SummaryLimitError
                sentences.extend(
                    sentence.strip()
                    for sentence in re.split(r"(?<=[.!?])\s+|\n+", page_text)
                    if sentence.strip()
                )
                if len(sentences) > MAX_SUMMARY_SENTENCES:
                    raise SummaryLimitError
    except pymupdf.FileDataError as exc:
        raise InvalidPdfError from exc
    if not sentences:
        raise NoSummaryTextError

    generated = _abstractive_summary(sentences)
    if generated:
        generated_sentences = [
            sentence.strip()
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", generated)
            if sentence.strip()
        ]
        generated = " ".join(generated_sentences[:MAX_SUMMARY_OUTPUT_SENTENCES])
        summary = (
            "Resumo gerado por IA local / Local AI summary. "
            "Verifique os detalhes no original / Verify details against the source.\n\n" + generated
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(summary + "\n", encoding="utf-8")
        return

    selected = _rank_summary_sentences(sentences)
    summary = "Resumo extraído / Extractive summary\n\n" + "\n\n".join(
        sentences[index] for index in selected
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(summary + "\n", encoding="utf-8")


def word_isolated() -> bool:
    if sys.platform != "linux" or os.environ.get("OFFICE_NETWORK_ISOLATED") != "1":
        return False
    try:
        return {name for _, name in socket.if_nameindex()} == {"lo"}
    except OSError:
        return False


EDIT_FONTS = {"helv": "DejaVuSans.ttf", "tiro": "DejaVuSerif.ttf", "cour": "DejaVuSansMono.ttf"}
FONT_DIR = Path(__file__).resolve().parent / "static" / "fonts"


def compare_pdfs(sources: list[tuple[Path, str]], output_dir: Path, language: str) -> Path:
    if len(sources) != 2:
        raise InvalidPdfError
    labels = {
        "pt-BR": {
            "title": "Comparação de PDFs",
            "same": "Sem alteração",
            "changed": "Alterada",
            "added": "Adicionada",
            "removed": "Removida",
            "page": "Página",
            "empty": "Sem página correspondente",
            "scope": (
                "Comparação visual com até 1000 pixels por lado; metadados, campos e conteúdo "
                "não visível não são comparados. Detalhes pequenos podem passar despercebidos."
            ),
        },
        "en": {
            "title": "PDF comparison",
            "same": "Unchanged",
            "changed": "Changed",
            "added": "Added",
            "removed": "Removed",
            "page": "Page",
            "empty": "No corresponding page",
            "scope": (
                "Visual comparison at up to 1000 pixels per side; metadata, fields and invisible "
                "content are not compared. Small details may be missed."
            ),
        },
    }[language]
    try:
        with tempfile.TemporaryDirectory(dir=output_dir) as directory:
            rendered: list[list[tuple[str, Path]]] = [[], []]
            for side, (source, _) in enumerate(sources):
                with _open_pdf(source) as document:
                    for number, page in enumerate(document):
                        scale = min(1.0, 1000 / max(page.rect.width, page.rect.height))
                        pixmap = page.get_pixmap(
                            matrix=pymupdf.Matrix(scale, scale),
                            colorspace=pymupdf.csRGB,
                            alpha=False,
                        )
                        pixels = pixmap.tobytes("png")
                        path = Path(directory) / f"{side}-{number}.png"
                        path.write_bytes(pixels)
                        rendered[side].append((hashlib.sha256(pixels).hexdigest(), path))
            left, right = rendered
            matcher = SequenceMatcher(
                None, [x[0] for x in left], [x[0] for x in right], autojunk=False
            )
            rows: list[tuple[str, int | None, int | None]] = []
            for tag, a0, a1, b0, b1 in matcher.get_opcodes():
                if tag == "equal":
                    rows.extend(
                        ("same", a, b) for a, b in zip(range(a0, a1), range(b0, b1), strict=True)
                    )
                elif tag == "replace":
                    paired = min(a1 - a0, b1 - b0)
                    rows.extend(("changed", a0 + i, b0 + i) for i in range(paired))
                    rows.extend(("removed", a, None) for a in range(a0 + paired, a1))
                    rows.extend(("added", None, b) for b in range(b0 + paired, b1))
                elif tag == "delete":
                    rows.extend(("removed", a, None) for a in range(a0, a1))
                else:
                    rows.extend(("added", None, b) for b in range(b0, b1))
            counts = {
                key: sum(1 for kind, _, _ in rows if kind == key)
                for key in ("same", "changed", "added", "removed")
            }
            destination = output_dir / "comparison.html"
            with destination.open("w", encoding="utf-8") as report:
                report.write(
                    '<!doctype html><html lang="'
                    + html.escape(language)
                    + '"><meta charset="utf-8"><meta name="viewport" '
                    + 'content="width=device-width,initial-scale=1">'
                    + '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
                    + "img-src data:; style-src 'unsafe-inline'\"><title>"
                    + labels["title"]
                    + "</title><style>body{font:16px sans-serif;max-width:1200px;"
                    + "margin:auto;padding:1rem}"
                    + "section{border-top:1px solid #ccc;padding:1rem 0}.pair{display:grid;"
                    + "grid-template-columns:1fr 1fr;gap:1rem}"
                    + "img{max-width:100%;border:1px solid #ddd}"
                    + "@media(max-width:600px){.pair{grid-template-columns:1fr}}</style><h1>"
                    + labels["title"]
                    + "</h1>"
                )
                report.write(
                    '<p id="summary">'
                    + " · ".join(f"{labels[key]}: {value}" for key, value in counts.items())
                    + "</p>"
                )
                report.write("<p>" + labels["scope"] + "</p>")
                report.write(
                    "<p>" + html.escape(sources[0][1]) + " → " + html.escape(sources[1][1]) + "</p>"
                )
                for kind, first, second in rows:
                    report.write("<section><h2>" + labels[kind] + '</h2><div class="pair">')
                    difference = None
                    if kind == "changed" and first is not None and second is not None:
                        with (
                            Image.open(left[first][1]) as before,
                            Image.open(right[second][1]) as after,
                        ):
                            if before.size == after.size:
                                difference = ImageChops.difference(before, after).getbbox()
                    for side, index in enumerate((first, second)):
                        if index is None:
                            report.write("<div>" + labels["empty"] + "</div>")
                        else:
                            path = rendered[side][index][1]
                            if difference:
                                with Image.open(path) as original:
                                    marked = original.copy()
                                    ImageDraw.Draw(marked).rectangle(
                                        difference, outline="red", width=2
                                    )
                                    buffer = BytesIO()
                                    marked.save(buffer, format="PNG")
                                    image_bytes = buffer.getvalue()
                            else:
                                image_bytes = path.read_bytes()
                            image = base64.b64encode(image_bytes).decode("ascii")
                            report.write(
                                f"<div><p>{labels['page']} {index + 1}</p>"
                                f'<img alt="{labels["page"]} {index + 1}" '
                                f'src="data:image/png;base64,{image}"></div>'
                            )
                    report.write("</div></section>")
                report.write("</html>")
        return destination
    except InvalidPdfError:
        raise
    except Exception as exc:
        raise InvalidPdfError from exc


def validate_crop_options(options: dict[str, Any], page_count: int) -> list[int]:
    rectangle = options.get("rectangle")
    if (
        not isinstance(rectangle, list)
        or len(rectangle) != 4
        or any(type(value) not in (int, float) or not 0 <= value <= 1 for value in rectangle)
    ):
        raise InvalidPdfError
    x0, y0, x1, y1 = rectangle
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise InvalidPdfError
    ranges = options.get("ranges")
    if not isinstance(ranges, str):
        raise InvalidPdfError
    return [
        page
        for first, last in validate_page_ranges(ranges, page_count)
        for page in range(first, last + 1)
    ]


def crop_page(page: pymupdf.Page, rectangle: list[float]) -> None:
    visible = page.rect
    x0, y0, x1, y1 = rectangle
    selected = pymupdf.Rect(
        x0 * visible.width, y0 * visible.height, x1 * visible.width, y1 * visible.height
    )
    unrotated = selected * page.derotation_matrix
    origin = page.cropbox_position
    unrotated += (origin.x, origin.y, origin.x, origin.y)
    page.set_cropbox(unrotated)


def validate_redactions(options: dict[str, Any], page_count: int) -> None:
    regions = options.get("regions")
    if not isinstance(regions, list) or not 1 <= len(regions) <= 100:
        raise InvalidPdfError
    for region in regions:
        if not isinstance(region, dict) or type(region.get("page")) is not int:
            raise InvalidPdfError
        page = region["page"]
        if not 1 <= page <= page_count:
            raise InvalidPdfError
        validate_crop_options(
            {"rectangle": region.get("rectangle"), "ranges": str(page)}, page_count
        )


def _document_has_accessibility_text(document) -> bool:
    forbidden = re.compile(rb"/(?:ActualText|Alt|StructTreeRoot)\b")

    def contains_forbidden(data: bytes) -> bool:
        decoded = re.sub(rb"#([0-9a-fA-F]{2})", lambda match: bytes([int(match[1], 16)]), data)
        return bool(forbidden.search(decoded))

    for xref in range(1, document.xref_length()):
        if contains_forbidden(document.xref_object(xref).encode("utf-8")):
            return True
        if not document.xref_is_stream(xref):
            continue
        if document.xref_get_key(xref, "Subtype") == ("name", "/Image"):
            continue
        stream = document.xref_stream(xref) or b""
        if contains_forbidden(stream) or re.search(
            rb"(?<![A-Za-z])(?:BDC|BMC)(?![A-Za-z])", stream
        ):
            return True
    return False


def _reject_accessibility_text(document) -> None:
    """Fail closed when PDF accessibility structures could retain redacted content."""
    if _document_has_accessibility_text(document):
        raise InvalidPdfError("Accessibility content requires a different redaction method")


def redact_pages(document, options: dict[str, Any]) -> None:
    validate_redactions(options, document.page_count)
    _reject_accessibility_text(document)
    areas: dict[int, list[pymupdf.Rect]] = {}
    for region in options["regions"]:
        number = region["page"] - 1
        page = document[number]
        x0, y0, x1, y1 = region["rectangle"]
        rectangle = (
            pymupdf.Rect(
                x0 * page.rect.width,
                y0 * page.rect.height,
                x1 * page.rect.width,
                y1 * page.rect.height,
            )
            * page.derotation_matrix
        )
        areas.setdefault(number, []).append(rectangle)
    for number, rectangles in areas.items():
        page = document[number]
        annotations = list(page.annots() or [])
        if any(annotation.type[0] == pdf_constants.PDF_ANNOT_REDACT for annotation in annotations):
            raise InvalidPdfError("PDF contains pending redactions")
        for annotation in annotations:
            if any(annotation.rect.intersects(rectangle) for rectangle in rectangles):
                page.delete_annot(annotation)
        for widget in list(page.widgets() or []):
            if any(widget.rect.intersects(rectangle) for rectangle in rectangles):
                page.delete_widget(widget)
        for rectangle in rectangles:
            page.add_redact_annot(rectangle, fill=(0, 0, 0), cross_out=False)
        page.apply_redactions(
            images=pdf_constants.PDF_REDACT_IMAGE_PIXELS,
            graphics=pdf_constants.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
            text=pdf_constants.PDF_REDACT_TEXT_REMOVE,
        )


def list_form_fields(document) -> list[dict[str, Any]]:
    fields = []
    pages = [list(page.widgets() or []) for page in document]
    radio_groups: dict[str, list[str]] = {}
    for page_widgets in pages:
        for widget in page_widgets:
            if widget.field_type == pdf_constants.PDF_WIDGET_TYPE_RADIOBUTTON:
                radio_groups.setdefault(widget.field_name or "", []).append(widget.on_state())
    seen_radio_groups: set[str] = set()
    for page_number, page_widgets in enumerate(pages):
        for widget in page_widgets:
            group_name = widget.field_name or ""
            if widget.field_type == pdf_constants.PDF_WIDGET_TYPE_RADIOBUTTON:
                if group_name in seen_radio_groups:
                    continue
                seen_radio_groups.add(group_name)
            field_type = {
                pdf_constants.PDF_WIDGET_TYPE_TEXT: "text",
                pdf_constants.PDF_WIDGET_TYPE_CHECKBOX: "checkbox",
                pdf_constants.PDF_WIDGET_TYPE_RADIOBUTTON: "radio",
                pdf_constants.PDF_WIDGET_TYPE_COMBOBOX: "combo",
                pdf_constants.PDF_WIDGET_TYPE_LISTBOX: "list",
            }.get(widget.field_type, "unsupported")
            if widget.field_flags & pdf_constants.PDF_FIELD_IS_READ_ONLY:
                field_type = "unsupported"
            value = widget.field_value
            if field_type == "checkbox":
                value = value not in (None, "", "Off", False, 0)
            elif field_type in {"text", "radio", "combo", "list"}:
                value = str(value or "")
            else:
                value = None
            fields.append(
                {
                    "page": page_number + 1,
                    "id": widget.xref,
                    "name": widget.field_label or widget.field_name or f"Field {widget.xref}",
                    "type": field_type,
                    "value": value,
                    "multiline": bool(
                        field_type == "text"
                        and widget.field_flags & pdf_constants.PDF_TX_FIELD_IS_MULTILINE
                    ),
                    "max_length": widget.text_maxlen if field_type == "text" else 0,
                    "choices": (
                        radio_groups.get(group_name, [])
                        if field_type == "radio"
                        else list(widget.choice_values or [])
                        if field_type in {"combo", "list"}
                        else []
                    ),
                }
            )
    return fields


def validate_form_updates(document, updates: Any) -> None:
    if not isinstance(updates, list) or len(updates) > 500:
        raise InvalidPdfError
    fields = {field["id"]: field for field in list_form_fields(document)}
    seen = set()
    for update in updates:
        if not isinstance(update, dict) or type(update.get("id")) is not int:
            raise InvalidPdfError
        identifier = update["id"]
        field = fields.get(identifier)
        if not field or identifier in seen or field["type"] == "unsupported":
            raise InvalidPdfError
        seen.add(identifier)
        value = update.get("value")
        if field["type"] == "checkbox":
            if type(value) is not bool:
                raise InvalidPdfError
        elif (
            not isinstance(value, str)
            or len(value) > 5000
            or (field["max_length"] and len(value) > field["max_length"])
            or (field.get("choices") and value not in field["choices"])
        ):
            raise InvalidPdfError


def fill_form(document, updates: list[dict[str, Any]]) -> None:
    validate_form_updates(document, updates)
    changes = {update["id"]: update["value"] for update in updates}
    for page in document:
        for widget in page.widgets() or []:
            if widget.xref in changes:
                value = changes[widget.xref]
                widget.field_value = (
                    widget.on_state()
                    if widget.field_type == pdf_constants.PDF_WIDGET_TYPE_CHECKBOX and value
                    else (
                        "Off"
                        if widget.field_type == pdf_constants.PDF_WIDGET_TYPE_CHECKBOX
                        else value
                    )
                )
                widget.update()


def validate_form_fields(document, fields: Any) -> None:
    if not isinstance(fields, list) or len(fields) > 200:
        raise InvalidPdfError
    existing = {
        (widget.field_name or "").casefold()
        for page in document
        for widget in (page.widgets() or [])
    }
    names: set[str] = set()
    supported = {"text", "checkbox", "radio", "combo", "list"}
    for item in fields:
        if not isinstance(item, dict) or item.get("type") not in supported:
            raise InvalidPdfError
        name = item.get("name")
        page_number = item.get("page")
        rect = item.get("rect")
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 100
            or re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", name) is None
            or name.casefold() in existing
            or name.casefold() in names
            or type(page_number) is not int
            or not 1 <= page_number <= document.page_count
            or not isinstance(rect, list)
            or len(rect) != 4
            or any(type(value) not in (int, float) for value in rect)
        ):
            raise InvalidPdfError
        page = document[page_number - 1]
        box = pymupdf.Rect(*rect)
        bounds = page.rect
        if (
            not all(math.isfinite(value) for value in rect)
            or box.is_empty
            or box.width < 12
            or box.height < 10
            or box.x0 < bounds.x0
            or box.y0 < bounds.y0
            or box.x1 > bounds.x1
            or box.y1 > bounds.y1
        ):
            raise InvalidPdfError
        choices = item.get("choices", [])
        label = item.get("label", name)
        if not isinstance(label, str) or not label.strip() or len(label) > 150:
            raise InvalidPdfError
        if item["type"] in {"combo", "list", "radio"}:
            if (
                not isinstance(choices, list)
                or not 2 <= len(choices) <= 50
                or any(
                    not isinstance(choice, str) or not choice.strip() or len(choice) > 100
                    for choice in choices
                )
                or len({choice.casefold() for choice in choices}) != len(choices)
            ):
                raise InvalidPdfError
        elif choices not in (None, []):
            raise InvalidPdfError
        if item["type"] == "radio" and box.height < 12 * len(choices):
            raise InvalidPdfError
        names.add(name.casefold())


def create_form_fields(document, fields: list[dict[str, Any]]) -> None:
    validate_form_fields(document, fields)
    types = {
        "text": pdf_constants.PDF_WIDGET_TYPE_TEXT,
        "checkbox": pdf_constants.PDF_WIDGET_TYPE_CHECKBOX,
        "radio": pdf_constants.PDF_WIDGET_TYPE_RADIOBUTTON,
        "combo": pdf_constants.PDF_WIDGET_TYPE_COMBOBOX,
        "list": pdf_constants.PDF_WIDGET_TYPE_LISTBOX,
    }
    for item in fields:
        page = document[item["page"] - 1]
        display_rect = pymupdf.Rect(*item["rect"])
        rect = display_rect * page.derotation_matrix
        if item["type"] == "radio":
            row_height = display_rect.height / len(item["choices"])
            for index, choice in enumerate(item["choices"]):
                widget = pymupdf.Widget()
                widget.field_name = item["name"]
                widget.field_label = item.get("label", item["name"])
                widget.field_type = types["radio"]
                widget.field_value = choice
                widget.button_caption = choice
                button_rect = pymupdf.Rect(
                    display_rect.x0,
                    display_rect.y0 + index * row_height,
                    display_rect.x1,
                    display_rect.y0 + (index + 1) * row_height,
                )
                widget.rect = button_rect * page.derotation_matrix
                page.add_widget(widget)
            continue
        widget = pymupdf.Widget()
        widget.field_name = item["name"]
        widget.field_label = item.get("label", item["name"])
        widget.field_type = types[item["type"]]
        widget.rect = rect
        if item["type"] in {"combo", "list"}:
            widget.choice_values = item["choices"]
            widget.field_value = item["choices"][0]
        elif item["type"] == "checkbox":
            widget.field_value = "Off"
        else:
            widget.field_value = ""
        page.add_widget(widget)


def validate_edit_options(options: dict[str, Any], page_count: int) -> None:
    page = options.get("page")
    kind = options.get("kind")
    if type(page) is not int or not 1 <= page <= page_count:
        raise InvalidPdfError
    validate_crop_options({"rectangle": options.get("rectangle"), "ranges": str(page)}, page_count)
    if kind not in ("text", "image", "shape", "note"):
        raise InvalidPdfError
    color = options.get("color")
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise InvalidPdfError
    if kind in ("text", "note"):
        value = options.get("text")
        if not isinstance(value, str) or not value.strip() or len(value) > 500:
            raise InvalidPdfError
    if kind == "text":
        size = options.get("font_size")
        if (
            type(size) is not int
            or not 8 <= size <= 72
            or options.get("font") not in ("helv", "tiro", "cour")
        ):
            raise InvalidPdfError
        font = pymupdf.Font(fontfile=str(FONT_DIR / EDIT_FONTS[options["font"]]))
        if any(char not in "\n\r\t" and not font.has_glyph(ord(char)) for char in value):
            raise InvalidPdfError
    if kind == "note" and any(ord(char) > 255 for char in value):
        raise InvalidPdfError
    if kind == "shape" and options.get("shape") not in ("rectangle", "ellipse"):
        raise InvalidPdfError


def edit_page(page: pymupdf.Page, options: dict[str, Any], image_path: Path | None) -> None:
    x0, y0, x1, y1 = options["rectangle"]
    rect = (
        pymupdf.Rect(
            x0 * page.rect.width, y0 * page.rect.height, x1 * page.rect.width, y1 * page.rect.height
        )
        * page.derotation_matrix
    )
    color = _rgb_color(options["color"])
    kind = options["kind"]
    if kind == "text":
        if (
            page.insert_textbox(
                rect,
                options["text"],
                fontsize=options["font_size"],
                fontname="OpenConverterFont",
                fontfile=str(FONT_DIR / EDIT_FONTS[options["font"]]),
                color=color,
                rotate=page.rotation,
            )
            < 0
        ):
            raise InvalidPdfError("Text does not fit in the selected area")
    elif kind == "image":
        if image_path is None:
            raise InvalidPdfError
        with Image.open(image_path) as source_image:
            prepared = ImageOps.exif_transpose(source_image).convert("RGBA")
            output = BytesIO()
            prepared.save(output, format="PNG")
        page.insert_image(
            rect, stream=output.getvalue(), keep_proportion=True, rotate=page.rotation
        )
    elif kind == "shape":
        if options["shape"] == "ellipse":
            page.draw_oval(rect, color=color, width=2)
        else:
            page.draw_rect(rect, color=color, width=2)
    else:
        annotation = page.add_freetext_annot(rect, options["text"], text_color=color, fontsize=12)
        annotation.update()


def _authenticate_pdf(document: pymupdf.Document, password: str | None) -> None:
    if document.needs_pass and not document.authenticate(password or ""):
        if not password:
            raise PdfPasswordRequiredError
        raise PdfPasswordInvalidError


def inspect_pdf(path: Path, password: str | None = None) -> int:
    try:
        with pymupdf.open(path) as document:
            if not document.is_pdf:
                raise InvalidPdfError
            _authenticate_pdf(document, password)
            if document.is_repaired or document.page_count < 1:
                raise InvalidPdfError
            return document.page_count
    except InvalidPdfError:
        raise
    except Exception as exc:
        raise InvalidPdfError from exc


def inspect_pdf_text(path: Path) -> tuple[int, bool | None]:
    """Inspect at most the OCR page limit without returning or retaining document text."""
    load_feature_symbols({"ocr"}, globals(), package="i_love_open_converter")
    try:
        with pymupdf.open(path) as document:
            if (
                not document.is_pdf
                or document.needs_pass
                or document.is_repaired
                or document.page_count < 1
            ):
                raise InvalidPdfError
            page_count = document.page_count
            for page_index in range(min(page_count, MAX_OCR_PAGES)):
                page = document.load_page(page_index)
                page_text = page.get_text("text")
                if any(
                    character.isprintable() and not character.isspace() for character in page_text
                ):
                    return page_count, True
            return page_count, False if page_count <= MAX_OCR_PAGES else None
    except InvalidPdfError:
        raise
    except Exception as exc:
        raise InvalidPdfError from exc


def inspect_protected_pdf(path: Path, password: str) -> int:
    try:
        with pymupdf.open(path) as document:
            if (
                not document.is_pdf
                or document.xref_get_key(-1, "Encrypt")[0] == "null"
                or not document.authenticate(password)
                or document.is_repaired
                or document.page_count < 1
            ):
                raise InvalidPdfError
            return document.page_count
    except InvalidPdfError:
        raise
    except Exception as exc:
        raise InvalidPdfError from exc


def _open_pdf(path: Path, password: str | None = None):
    document = pymupdf.open(path)
    try:
        if not document.is_pdf:
            raise InvalidPdfError
        _authenticate_pdf(document, password)
        if document.is_repaired or document.page_count < 1:
            raise InvalidPdfError
    except Exception:
        document.close()
        raise
    return document


def _open_pdf_source(
    source: Path,
    filename: str,
    file_index: int,
    passwords: list[str] | None,
):
    password = passwords[file_index] if passwords and file_index < len(passwords) else None
    try:
        return _open_pdf(source, password)
    except PdfPasswordError as exc:
        exc.file_index = file_index
        exc.filename = filename
        raise


def validate_page_ranges(value: str, page_count: int) -> list[tuple[int, int]]:
    if not value.strip():
        raise InvalidPdfError
    ranges: list[tuple[int, int]] = []
    for part in value.split(","):
        match = re.fullmatch(r"\s*(\d+)(?:\s*-\s*(\d+))?\s*", part)
        if not match:
            raise InvalidPdfError
        first = int(match.group(1))
        last = int(match.group(2) or first)
        if first < 1 or last < first or last > page_count:
            raise InvalidPdfError
        ranges.append((first - 1, last - 1))
    ordered_ranges = sorted(ranges)
    if any(
        current[0] <= previous[1]
        for previous, current in zip(ordered_ranges, ordered_ranges[1:], strict=False)
    ):
        raise InvalidPdfError
    return ranges


def _rgb_color(value: str) -> tuple[float, float, float]:
    normalized = value.lstrip("#")
    red, green, blue = (int(normalized[index : index + 2], 16) / 255 for index in (0, 2, 4))
    return red, green, blue


def _anchor_rect(
    page: pymupdf.Page,
    position: str,
    width: float,
    height: float,
    margin: float,
) -> tuple[pymupdf.Rect, int]:
    rect = page.rect
    horizontal, vertical = {
        "top_left": ("left", "top"),
        "top_center": ("center", "top"),
        "top_right": ("right", "top"),
        "center_left": ("left", "center"),
        "center": ("center", "center"),
        "center_right": ("right", "center"),
        "bottom_left": ("left", "bottom"),
        "bottom_center": ("center", "bottom"),
        "bottom_right": ("right", "bottom"),
    }[position]
    x0 = (
        rect.x0 + margin
        if horizontal == "left"
        else rect.x1 - margin - width
        if horizontal == "right"
        else rect.x0 + (rect.width - width) / 2
    )
    y0 = (
        rect.y0 + margin
        if vertical == "top"
        else rect.y1 - margin - height
        if vertical == "bottom"
        else rect.y0 + (rect.height - height) / 2
    )
    return pymupdf.Rect(x0, y0, x0 + width, y0 + height), {"left": 0, "center": 1, "right": 2}[
        horizontal
    ]


def _coords_rect(
    page: pymupdf.Page, nx: float, ny: float, width: float, height: float
) -> pymupdf.Rect:
    rect = page.rect
    cx = rect.x0 + nx * rect.width
    cy = rect.y0 + ny * rect.height
    x0 = max(rect.x0, min(rect.x1 - width, cx - width / 2))
    y0 = max(rect.y0, min(rect.y1 - height, cy - height / 2))
    return pymupdf.Rect(x0, y0, x0 + width, y0 + height)


def _apply_text_watermark(document, options: dict[str, Any]) -> None:
    color = _rgb_color(str(options["color"]))
    mark_scale = float(options.get("scale", 1.0))
    font_size = max(6, round(int(options["font_size"]) * mark_scale))
    has_coords = "x" in options and "y" in options
    for page in document:
        if has_coords:
            box_width = min(
                page.rect.width * 0.9, max(120.0, len(str(options["text"])) * font_size * 0.9)
            )
            box_height = min(page.rect.height * 0.7, max(40.0, font_size * 3.0))
            box = _coords_rect(
                page, float(options["x"]), float(options["y"]), box_width, box_height
            )
            alignment = pymupdf.TEXT_ALIGN_CENTER
        else:
            box_width = page.rect.width * 0.9
            box_height = page.rect.height * 0.7
            box, alignment = _anchor_rect(
                page, str(options["position"]), box_width, box_height, margin=24
            )
        written = page.insert_textbox(
            box,
            str(options["text"]),
            fontname=str(options["font"]),
            fontsize=font_size,
            color=color,
            fill_opacity=float(options["opacity"]),
            align=alignment,
            overlay=True,
        )
        if written < 0:
            raise InvalidPdfError("Watermark text does not fit on the page")


def _prepare_watermark_image(
    source: Path, destination: Path, max_size: tuple[int, int], opacity: float
) -> tuple[int, int]:
    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGBA")
        image.thumbnail(max_size, Image.Resampling.LANCZOS)
        alpha = image.getchannel("A").point(lambda value: round(value * opacity))
        image.putalpha(alpha)
        image.save(destination, format="PNG", optimize=True)
        return image.size


def _apply_image_watermark(
    document,
    image_source: Path,
    output_dir: Path,
    options: dict[str, Any],
) -> None:
    first_page = document[0]
    mark_scale = float(options.get("scale", 1.0))
    max_size = (
        max(1, round(first_page.rect.width * 0.24 * mark_scale)),
        max(1, round(first_page.rect.height * 0.2 * mark_scale)),
    )
    image_path = output_dir / "watermark.png"
    image_size = _prepare_watermark_image(
        image_source, image_path, max_size, float(options["opacity"])
    )
    has_coords = "x" in options and "y" in options
    for page in document:
        if has_coords:
            box = _coords_rect(page, float(options["x"]), float(options["y"]), *image_size)
        else:
            box, _ = _anchor_rect(page, str(options["position"]), *image_size, margin=24)
        page.insert_image(box, filename=str(image_path), keep_proportion=True, overlay=True)


def _page_number_text(number: int, total: int, format_name: str, language: str) -> str:
    if format_name == "number":
        return str(number)
    if format_name == "number_total":
        return f"{number} / {total}"
    label = "Página" if language == "pt-BR" else "Page"
    connector = "de" if language == "pt-BR" else "of"
    return f"{label} {number} {connector} {total}"


def _apply_page_numbers(document, options: dict[str, Any]) -> None:
    position = str(options["position"])
    font_size = int(options["font_size"])
    color = _rgb_color(str(options["color"]))
    total = document.page_count
    start = int(options["start"])
    selection = str(options.get("page_selection", "all"))
    if selection == "range":
        selected_start = int(options["range_start"]) - 1
        selected_end = int(options["range_end"])
    elif selection == "skip_first":
        selected_start = int(options["skip_first"])
        selected_end = total
    else:
        selected_start = 0
        selected_end = total

    facing_pages = options.get("facing_pages", False)
    vertical = position.split("_", 1)[0]
    for index, page in enumerate(document):
        if index < selected_start:
            continue
        if index >= selected_end:
            break
        horizontal = position.rsplit("_", 1)[1]
        if facing_pages:
            horizontal = "right" if index % 2 == 0 else "left"
        alignment = {"left": 0, "center": 1, "right": 2}[horizontal]
        text = _page_number_text(
            index - selected_start + start,
            total,
            str(options["format"]),
            str(options["language"]),
        )
        page_position = f"{vertical}_{horizontal}"
        box, _ = _anchor_rect(
            page, page_position, page.rect.width * 0.9, font_size * 1.8, margin=18
        )
        page.insert_textbox(
            box,
            text,
            fontname=str(options["font"]),
            fontsize=font_size,
            color=color,
            align=alignment,
            overlay=True,
        )


def apply_pdf_compression_profile(document: Any, profile: str) -> None:
    """Apply the selected image-recompression profile to an open PDF."""
    if profile == "recommended":
        document.rewrite_images(dpi_threshold=200, dpi_target=150, quality=75)
    elif profile == "extreme":
        document.rewrite_images(dpi_threshold=150, dpi_target=96, quality=45)


def _prepare_pdf_photo(source: Path) -> tuple[bytes | None, bool]:
    """Keep native image streams unless MuPDF needs a raster fallback."""
    # A file handle keeps Pillow from memory-mapping raw CMYK TIFFs, which
    # would bypass the orientation transform when reading the pixels.
    with source.open("rb") as stream, Image.open(stream) as photo:
        # Avoid decoding a whole PNG just to look for optional EXIF metadata.
        orientation = (
            photo.getexif().get(274, 1) if "exif" in photo.info or photo.format == "TIFF" else 1
        )
        oriented = orientation in range(2, 9)
        if photo.format == "JPEG":
            return None, oriented
        if photo.format != "WEBP" and not oriented:
            return None, False
        # MuPDF cannot open WebP and ignores orientation in PNG and TIFF.
        ImageOps.exif_transpose(photo, in_place=True)
        buffer = BytesIO()
        if photo.mode in {"1", "L", "LA", "P", "RGB", "RGBA", "I;16", "I;16B"}:
            photo.save(buffer, "PNG")
        else:
            # PNG cannot encode floating-point gray or CMYK TIFF pixels.
            target = "L" if photo.mode in {"F", "I"} else "RGB"
            with photo.convert(target) as converted:
                converted.info.pop("icc_profile", None)
                converted.save(buffer, "PNG")
        return buffer.getvalue(), False


def _image_to_pdf_page_size(
    width: float, height: float, rotation: int, page_size: str, orientation: str
) -> tuple[float, float]:
    """Return a safe page size for one image, using its post-rotation dimensions."""
    if (
        not math.isfinite(width)
        or not math.isfinite(height)
        or width <= 0
        or height <= 0
        or type(rotation) is not int
        or rotation not in {0, 90, 180, 270}
        or type(page_size) is not str
        or page_size not in {"a4", "letter", "image"}
        or type(orientation) is not str
        or orientation not in {"auto", "portrait", "landscape"}
    ):
        raise InvalidPdfError

    if rotation in {90, 270}:
        width, height = height, width
    landscape = orientation == "landscape" or (orientation == "auto" and width > height)

    if page_size == "image":
        page_width, page_height = width, height
        if orientation != "auto" and landscape != (page_width > page_height):
            page_width, page_height = page_height, page_width
        scale = min(1.0, 14_400.0 / max(page_width, page_height))
        return max(3.0, page_width * scale), max(3.0, page_height * scale)

    if orientation == "auto":
        landscape = width > height
    if page_size == "letter":
        return (792.0, 612.0) if landscape else (612.0, 792.0)
    return (842.0, 595.0) if landscape else (595.0, 842.0)


def _image_to_pdf_margin(
    page_width: float, page_height: float, page_size: str, margin: str
) -> float:
    """Return the standard margin, shrinking it on very small image-sized pages."""
    if type(margin) is not str:
        raise InvalidPdfError
    if margin == "none":
        return 0.0
    if margin != "standard":
        raise InvalidPdfError
    standard = 28.35
    if page_size == "image":
        return min(standard, min(page_width, page_height) / 4)
    return standard


def process_pdf(
    operation: str,
    sources: list[tuple[Path, str]],
    options: dict[str, Any],
    output_dir: Path,
    secret: str | None = None,
    pdf_passwords: list[str] | None = None,
) -> tuple[list[Path], str]:
    """Run one document conversion; returned paths are ready-to-download artifacts."""
    if operation == "html.to_pdf":
        load_feature_symbols({"html"}, globals(), package="i_love_open_converter")
        if len(sources) != 1:
            raise HtmlConversionError
        source, _ = sources[0]
        return [convert_html(source, output_dir)], "application/pdf"
    if operation == "html.to_image":
        load_feature_symbols({"html"}, globals(), package="i_love_open_converter")
        if len(sources) != 1:
            raise HtmlConversionError
        source, _ = sources[0]
        return [convert_html_to_images(source, output_dir, str(options.get("format", "jpg")))], (
            "application/zip"
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    if operation == "pdf.sign_certificate":
        load_feature_symbols({"signatures"}, globals(), package="i_love_open_converter")
        if len(sources) != 2:
            raise PdfSignatureError("invalid_signature_inputs")
        try:
            inspect_pdf(sources[0][0])
        except InvalidPdfError:
            raise PdfSignatureError("signature_pdf_invalid") from None
        destination = output_dir / "signed.pdf"
        report = output_dir / "signature-report.json"
        sign_pdf_with_certificate(
            sources[0][0],
            sources[1][0],
            destination,
            report,
            secret,
            str(options.get("language", "en")),
        )
        return [destination], "application/pdf"
    if operation == "pdf.verify_signature":
        load_feature_symbols({"signatures"}, globals(), package="i_love_open_converter")
        if len(sources) != 1:
            raise PdfSignatureError("invalid_signature_inputs")
        try:
            inspect_pdf(sources[0][0])
        except InvalidPdfError:
            raise PdfSignatureError("signature_pdf_invalid") from None
        report = output_dir / "signature-report.json"
        verify_pdf_signatures(sources[0][0], report, str(options.get("language", "en")))
        return [report], "application/json"
    if operation == "pdf.summary":
        if len(sources) != 1:
            raise InvalidPdfError
        source = sources[0][0]
        ocr_source = None
        if options.get("ocr"):
            load_feature_symbols({"ocr"}, globals(), package="i_love_open_converter")
            ocr_source = output_dir / "ocr-input.pdf"
            make_searchable_pdf(source, ocr_source, options["language"])
            source = ocr_source
        destination = output_dir / "summary.txt"
        try:
            summarize_pdf(source, destination)
        finally:
            if ocr_source is not None:
                ocr_source.unlink(missing_ok=True)
        return [destination], "text/plain; charset=utf-8"
    if operation == "pdf.translate":
        load_feature_symbols({"translation"}, globals(), package="i_love_open_converter")
        if len(sources) != 1:
            raise InvalidPdfError
        source = sources[0][0]
        ocr_source = None
        if options.get("ocr"):
            load_feature_symbols({"ocr"}, globals(), package="i_love_open_converter")
            ocr_source = output_dir / "ocr-input.pdf"
            make_searchable_pdf(source, ocr_source, options["language"])
            source = ocr_source
        destination = output_dir / "translated.pdf"
        source_code = "pb" if options["source_language"] == "pt-BR" else "en"
        target_code = "pb" if options["target_language"] == "pt-BR" else "en"
        try:
            translate_pdf(source, destination, source_code, target_code)
        except InvalidTranslatedPdfError as exc:
            raise InvalidPdfError from exc
        finally:
            if ocr_source is not None:
                ocr_source.unlink(missing_ok=True)
        return [destination], "application/pdf"
    if operation == "pdf.pdfa":
        load_feature_symbols({"archive"}, globals(), package="i_love_open_converter")
        if len(sources) != 1:
            raise InvalidPdfError
        destination = output_dir / "archival.pdf"
        convert_pdfa(sources[0][0], destination)
        return [destination], "application/pdf"
    if operation == "pdf.compare":
        return [compare_pdfs(sources, output_dir, options["language"])], "text/html; charset=utf-8"
    if operation == "pdf.repair":
        if len(sources) != 1:
            raise InvalidPdfError
        try:
            with pymupdf.open(sources[0][0]) as document:
                if not document.is_pdf or document.needs_pass or document.page_count < 1:
                    raise InvalidPdfError
                destination = output_dir / "repaired.pdf"
                document.save(destination, garbage=4, deflate=True)
            inspect_pdf(destination)
        except InvalidPdfError:
            raise
        except Exception as exc:
            raise InvalidPdfError from exc
        return [destination], "application/pdf"
    if operation in {"pdf.protect", "pdf.unlock"}:
        if len(sources) != 1 or not secret:
            raise InvalidPdfError
        if operation == "pdf.unlock":
            inspect_protected_pdf(sources[0][0], secret)
            document = pymupdf.open(sources[0][0])
            document.authenticate(secret)
        else:
            document = _open_pdf(sources[0][0])
        try:
            destination = output_dir / (
                "protected.pdf" if operation == "pdf.protect" else "unlocked.pdf"
            )
            if operation == "pdf.protect":
                document.save(
                    destination,
                    encryption=pdf_constants.PDF_ENCRYPT_AES_256,
                    owner_pw=secret,
                    user_pw=secret,
                    garbage=3,
                    deflate=True,
                )
            else:
                document.save(
                    destination, encryption=pdf_constants.PDF_ENCRYPT_NONE, garbage=3, deflate=True
                )
        finally:
            document.close()
        return [destination], "application/pdf"
    if operation in {"pdf.edit", "pdf.sign"}:
        document = _open_pdf(sources[0][0])
        try:
            validate_edit_options(options, document.page_count)
            edit_page(
                document[options["page"] - 1], options, sources[1][0] if len(sources) > 1 else None
            )
            destination = output_dir / "edited.pdf"
            document.save(destination, garbage=3, deflate=True, use_objstms=True)
        finally:
            document.close()
        return [destination], "application/pdf"
    if operation == "pdf.edit_text":
        load_feature_symbols({"text_edit"}, globals(), package="i_love_open_converter")
        if len(sources) != 1:
            raise PdfTextEditError("invalid_options")
        source, _ = sources[0]
        document = _open_pdf(source)
        try:
            changes = validate_pdf_text_edit_options(options, document.page_count)
            destination = output_dir / "edited-text.pdf"
            apply_pdf_text_edits(document, changes, destination, output_dir)
        finally:
            document.close()
        return [destination], "application/pdf"
    if operation == "pdf.organize":
        documents = []
        output = pymupdf.open()
        try:
            for file_index, (source, filename) in enumerate(sources):
                documents.append(_open_pdf_source(source, filename, file_index, pdf_passwords))
            pages = options["pages"]
            last_source_use = {file_number: index for index, (file_number, _) in enumerate(pages)}
            for index, (file_number, page_number) in enumerate(pages):
                output.insert_pdf(
                    documents[file_number - 1],
                    from_page=page_number - 1,
                    to_page=page_number - 1,
                    final=int(last_source_use[file_number] == index),
                )
            destination = output_dir / "organized.pdf"
            output.save(destination, garbage=3, deflate=True, use_objstms=True)
        finally:
            output.close()
            for document in documents:
                document.close()
        return [destination], "application/pdf"
    if operation == "pdf.merge":
        merged = pymupdf.open()
        try:
            for file_index, (source, filename) in enumerate(sources):
                document = _open_pdf_source(source, filename, file_index, pdf_passwords)
                try:
                    merged.insert_pdf(document)
                finally:
                    document.close()
            destination = output_dir / "merged.pdf"
            merged.save(destination, garbage=3, deflate=True, use_objstms=True)
        finally:
            merged.close()
        return [destination], "application/pdf"

    if operation == "image.to_pdf":
        output = pymupdf.open()
        try:
            rotations = options.get("rotations", [0] * len(sources))
            scan_pages = options.get("scan_pages")
            page_size = options.get("page_size", "a4")
            orientation = options.get("orientation", "auto")
            margin_option = options.get("margin", "standard")
            if len(rotations) != len(sources):
                raise InvalidPdfError
            for index, (source, _) in enumerate(sources):
                rotation = rotations[index]
                if type(rotation) is not int or rotation not in {0, 90, 180, 270}:
                    raise InvalidPdfError
                image_bytes = None
                oriented_jpeg = False
                if scan_pages is None:
                    image_bytes, oriented_jpeg = _prepare_pdf_photo(source)
                    if image_bytes is not None:
                        with pymupdf.open(stream=image_bytes, filetype="png") as prepared:
                            width, height = prepared[0].rect.width, prepared[0].rect.height
                else:
                    if not isinstance(scan_pages, list) or len(scan_pages) != len(sources):
                        raise InvalidPdfError
                    try:
                        from .scan_ops import (
                            InvalidScanImageError,
                            InvalidScanOptionsError,
                            inspect_scan_dimensions,
                            prepare_scan_for_pdf,
                        )

                        scan_config = scan_pages[index]
                        if scan_config["cleanup"] or scan_config["preset"] != "color":
                            image_bytes, (processed_width, processed_height) = prepare_scan_for_pdf(
                                os.fspath(source),
                                cleanup=scan_config["cleanup"],
                                corners=scan_config["corners"],
                                preset=scan_config["preset"],
                            )
                            source_pixel_width, source_pixel_height = inspect_scan_dimensions(
                                source
                            )
                            with pymupdf.open(source) as original_image:
                                source_rect = original_image[0].rect
                                width = source_rect.width * processed_width / source_pixel_width
                                height = source_rect.height * processed_height / source_pixel_height
                        else:
                            width = height = 0
                    except InvalidScanImageError, InvalidScanOptionsError, KeyError, TypeError:
                        raise InvalidPdfError from None
                if image_bytes is None:
                    image = pymupdf.open(source)
                    try:
                        width, height = image[0].rect.width, image[0].rect.height
                    finally:
                        image.close()
                page_width, page_height = _image_to_pdf_page_size(
                    width, height, rotation, page_size, orientation
                )
                page = output.new_page(width=page_width, height=page_height)
                margin = _image_to_pdf_margin(page_width, page_height, page_size, margin_option)
                image_rect = pymupdf.Rect(margin, margin, page_width - margin, page_height - margin)
                if oriented_jpeg:
                    # insert_image ignores EXIF. MuPDF carries the JPEG transform
                    # into a one-page PDF without re-encoding the pixels.
                    with pymupdf.open(source) as original:
                        pdf_bytes = original.convert_to_pdf()
                    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as oriented_page:
                        page.show_pdf_page(image_rect, oriented_page, rotate=rotation)
                    continue
                if image_bytes is None:
                    page.insert_image(
                        image_rect,
                        filename=str(source),
                        keep_proportion=True,
                        rotate=rotation,
                    )
                else:
                    page.insert_image(
                        image_rect,
                        stream=image_bytes,
                        keep_proportion=True,
                        rotate=rotation,
                    )
            destination = output_dir / "images.pdf"
            output.save(destination, garbage=3, deflate=True, use_objstms=True)
        finally:
            output.close()
        return [destination], "application/pdf"

    if operation == "pdf.watermark":
        pdf_sources = [(path, name) for path, name in sources if path.suffix.lower() == ".pdf"]
        image_sources = [(path, name) for path, name in sources if path.suffix.lower() != ".pdf"]
        if len(pdf_sources) != 1 or (options["kind"] == "image" and len(image_sources) != 1):
            raise InvalidPdfError
        if options["kind"] == "text" and image_sources:
            raise InvalidPdfError
        source, _ = pdf_sources[0]
        document = _open_pdf(source)
        try:
            if options["kind"] == "text":
                _apply_text_watermark(document, options)
            else:
                _apply_image_watermark(document, image_sources[0][0], output_dir, options)
            destination = output_dir / "watermarked.pdf"
            document.save(destination, garbage=3, deflate=True, use_objstms=True)
        finally:
            document.close()
        return [destination], "application/pdf"

    if operation == "pdf.page_numbers":
        if len(sources) != 1:
            raise InvalidPdfError
        source, _ = sources[0]
        document = _open_pdf(source)
        try:
            _apply_page_numbers(document, options)
            destination = output_dir / "numbered.pdf"
            document.save(destination, garbage=3, deflate=True, use_objstms=True)
        finally:
            document.close()
        return [destination], "application/pdf"

    if operation == "pdf.compress" and len(sources) > 1:
        outputs: list[Path] = []
        used_names: set[str] = set()
        profile = options.get("profile", "lossless")
        for source, original_name in sources:
            stem = Path(original_name).stem or "document"
            base_name = f"{stem}-compressed"
            candidate = f"{base_name}.pdf"
            suffix = 2
            while candidate.casefold() in used_names:
                candidate = f"{base_name}-{suffix}.pdf"
                suffix += 1
            used_names.add(candidate.casefold())
            document = _open_pdf(source)
            try:
                apply_pdf_compression_profile(document, profile)
                destination = output_dir / candidate
                document.save(destination, garbage=3, deflate=True, use_objstms=True)
                outputs.append(destination)
            finally:
                document.close()
        return outputs, "application/pdf"

    if operation == "pdf.rotate" and len(sources) > 1:
        outputs: list[Path] = []
        used_names: set[str] = set()
        degrees = int(options["degrees"])
        for source, original_name in sources:
            stem = Path(original_name).stem or "document"
            base_name = f"{stem}-rotated"
            candidate = f"{base_name}.pdf"
            suffix = 2
            while candidate.casefold() in used_names:
                candidate = f"{base_name}-{suffix}.pdf"
                suffix += 1
            used_names.add(candidate.casefold())
            document = _open_pdf(source)
            try:
                for page in document:
                    page.set_rotation((page.rotation + degrees) % 360)
                destination = output_dir / candidate
                document.save(destination, garbage=3, deflate=True, use_objstms=True)
                outputs.append(destination)
            finally:
                document.close()
        return outputs, "application/pdf"

    if len(sources) != 1:
        raise InvalidPdfError
    source, original_name = sources[0]
    if operation in {"pdf.to_word", "pdf.to_powerpoint", "pdf.to_excel"}:
        if not word_isolated():
            unavailable_errors = {
                "pdf.to_word": WordUnavailableError,
                "pdf.to_powerpoint": PowerPointUnavailableError,
                "pdf.to_excel": ExcelUnavailableError,
            }
            raise unavailable_errors[operation]
    ocr_source = None
    if operation in {"pdf.to_word", "pdf.to_excel", "pdf.to_markdown"} and options.get("ocr"):
        ocr_source = output_dir / "ocr-input.pdf"
        make_searchable_pdf(source, ocr_source, options["language"])
        source = ocr_source
    if operation == "pdf.split":
        try:
            document = _open_pdf_source(source, original_name, 0, pdf_passwords)
        except PdfPasswordError:
            raise
    else:
        document = _open_pdf(source)
    try:
        if operation == "pdf.to_word":
            destination = output_dir / "converted.docx"
            try:
                completed = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "i_love_open_converter.word_worker",
                        str(source.resolve()),
                        str(destination.resolve()),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=180,
                    check=False,
                )
                if completed.returncode != 0 or not destination.is_file():
                    raise WordConversionError
                with zipfile.ZipFile(destination) as archive:
                    if not {"[Content_Types].xml", "word/document.xml"} <= set(archive.namelist()):
                        raise WordConversionError
                    if archive.getinfo("word/document.xml").file_size > 64 * 1024 * 1024:
                        raise WordConversionError
                    ElementTree.fromstring(archive.read("word/document.xml"))
            except (
                OSError,
                subprocess.TimeoutExpired,
                zipfile.BadZipFile,
                ElementTree.ParseError,
            ) as exc:
                raise WordConversionError from exc
            content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            return [destination], content_type

        if operation == "pdf.to_powerpoint":
            destination = output_dir / "presentation.pptx"
            try:
                completed = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "i_love_open_converter.powerpoint_worker",
                        str(source.resolve()),
                        str(destination.resolve()),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=180,
                    check=False,
                )
                if completed.returncode != 0 or not destination.is_file():
                    raise PowerPointConversionError
                if destination.stat().st_size > 256 * 1024**2:
                    raise PowerPointConversionError
                with zipfile.ZipFile(destination) as archive:
                    names = set(archive.namelist())
                    slide_names = {
                        name for name in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
                    }
                    if (
                        not {"[Content_Types].xml", "ppt/presentation.xml", "ppt/slides/slide1.xml"}
                        <= names
                    ):
                        raise PowerPointConversionError
                    if len(slide_names) != document.page_count or len(names) > 10_000:
                        raise PowerPointConversionError
                    if sum(item.file_size for item in archive.infolist()) > 512 * 1024**2:
                        raise PowerPointConversionError
                    for name in ("ppt/presentation.xml", "ppt/slides/slide1.xml"):
                        if archive.getinfo(name).file_size > 64 * 1024**2:
                            raise PowerPointConversionError
                        ElementTree.fromstring(archive.read(name))
            except (
                OSError,
                subprocess.TimeoutExpired,
                zipfile.BadZipFile,
                ElementTree.ParseError,
                RuntimeError,
            ) as exc:
                raise PowerPointConversionError from exc
            content_type = (
                "application/vnd.openxmlformats-officedocument.presentationml.presentation"
            )
            return [destination], content_type

        if operation == "pdf.to_excel":
            destination = output_dir / "extracted-data.xlsx"
            try:
                completed = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "i_love_open_converter.excel_worker",
                        str(source.resolve()),
                        str(destination.resolve()),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=180,
                    check=False,
                )
                if completed.returncode == 3:
                    raise NoSpreadsheetDataError
                if completed.returncode != 0 or not destination.is_file():
                    raise ExcelConversionError
                if destination.stat().st_size > 256 * 1024**2:
                    raise ExcelConversionError
                with zipfile.ZipFile(destination) as archive:
                    names = set(archive.namelist())
                    worksheet_names = {
                        name for name in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)
                    }
                    if not {"[Content_Types].xml", "xl/workbook.xml"} <= names:
                        raise ExcelConversionError
                    if not worksheet_names or len(worksheet_names) > 2 or len(names) > 1000:
                        raise ExcelConversionError
                    if sum(item.file_size for item in archive.infolist()) > 512 * 1024**2:
                        raise ExcelConversionError
                    for name in names:
                        if name.endswith(".xml"):
                            if archive.getinfo(name).file_size > 64 * 1024**2:
                                raise ExcelConversionError
                            ElementTree.fromstring(archive.read(name))
            except (
                OSError,
                subprocess.TimeoutExpired,
                zipfile.BadZipFile,
                ElementTree.ParseError,
                RuntimeError,
            ) as exc:
                raise ExcelConversionError from exc
            content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            return [destination], content_type

        if operation == "pdf.to_markdown":
            try:
                completed = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "i_love_open_converter.markdown_worker",
                        str(source.resolve()),
                        str(output_dir.resolve()),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=180,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise MarkdownConversionError from exc
            destination = output_dir / "document.md"
            if completed.returncode != 0 or not destination.is_file():
                raise MarkdownConversionError
            assets = sorted(output_dir.glob("image-*.png"))
            return [destination, *assets], "text/markdown"

        if operation == "pdf.ocr":
            load_feature_symbols({"ocr"}, globals(), package="i_love_open_converter")
            destination = output_dir / "searchable.pdf"
            make_searchable_pdf(source, destination, options["language"])
            return [destination], "application/pdf"

        if operation == "pdf.extract_images":
            seen: set[int] = set()
            paths: list[Path] = []
            ordered = image_order(source)
            if len(ordered) != document.page_count:
                raise InvalidPdfError
            for page, references in zip(document, ordered, strict=True):
                blocks = [block for block in page.get_text("dict")["blocks"] if block["type"] == 1]
                if len(references) != len(blocks):
                    raise InvalidPdfError
                for xref, block in zip(references, blocks, strict=True):
                    if xref and xref in seen:
                        continue
                    if xref:
                        seen.add(xref)
                    base = pymupdf.Pixmap(block["image"])
                    mask = block.get("mask")
                    if mask:
                        base = pymupdf.Pixmap(base, pymupdf.Pixmap(mask))
                    if base.colorspace is None:
                        continue
                    if base.colorspace.n not in (1, 3):
                        base = pymupdf.Pixmap(pymupdf.csRGB, base)
                    destination = output_dir / f"image-{len(paths) + 1:03d}.png"
                    base.save(destination)
                    paths.append(destination)
            if not paths:
                raise NoEmbeddedImagesError
            return paths, "image/png"

        if operation == "pdf.forms":
            create_form_fields(document, options.get("create", []))
            fill_form(document, options["updates"])
            destination = output_dir / "filled.pdf"
            document.save(destination, garbage=3, deflate=True)
            return [destination], "application/pdf"
        if operation == "pdf.redact":
            redact_pages(document, options)
            destination = output_dir / "redacted.pdf"
            document.save(destination, garbage=4, deflate=True)
            return [destination], "application/pdf"

        if operation == "pdf.crop":
            for page_number in validate_crop_options(options, document.page_count):
                crop_page(document[page_number], options["rectangle"])
            destination = output_dir / "cropped.pdf"
            document.save(destination, garbage=3, deflate=True, use_objstms=True)
            return [destination], "application/pdf"

        if operation == "pdf.rotate":
            rotations = options.get("rotations")
            if rotations:
                for page_key, angle in rotations.items():
                    page_idx = int(page_key) - 1
                    if 0 <= page_idx < len(document):
                        page = document[page_idx]
                        page.set_rotation((page.rotation + int(angle)) % 360)
            else:
                degrees = int(options["degrees"])
                for page in document:
                    page.set_rotation((page.rotation + degrees) % 360)
            destination = output_dir / "rotated.pdf"
            document.save(destination, garbage=3, deflate=True, use_objstms=True)
            return [destination], "application/pdf"

        if operation == "pdf.compress":
            profile = options.get("profile", "lossless")
            apply_pdf_compression_profile(document, profile)
            destination = output_dir / "compressed.pdf"
            document.save(destination, garbage=3, deflate=True, use_objstms=True)
            return [destination], "application/pdf"

        if operation == "pdf.split":
            split_mode = options.get("split_mode", "ranges")
            if not isinstance(split_mode, str) or split_mode not in {
                "ranges",
                "extract",
                "pages",
            }:
                raise InvalidPdfError
            ranges = validate_page_ranges(str(options.get("ranges", "")), document.page_count)
            outputs: list[Path] = []

            if split_mode == "ranges":
                page_ranges = ranges
            else:
                page_ranges = sorted(ranges)

            if split_mode == "extract":
                piece = pymupdf.open()
                try:
                    for index, (first, last) in enumerate(page_ranges):
                        piece.insert_pdf(
                            document,
                            from_page=first,
                            to_page=last,
                            final=int(index == len(page_ranges) - 1),
                        )
                    destination = output_dir / f"{Path(original_name).stem}-extracted.pdf"
                    piece.save(destination, garbage=3, deflate=True, use_objstms=True)
                    outputs.append(destination)
                finally:
                    piece.close()
            elif split_mode == "pages":
                stem = Path(original_name).stem
                for first, last in page_ranges:
                    for page_index in range(first, last + 1):
                        piece = pymupdf.open()
                        try:
                            piece.insert_pdf(document, from_page=page_index, to_page=page_index)
                            destination = output_dir / f"{stem}-page-{page_index + 1}.pdf"
                            piece.save(destination, garbage=3, deflate=True, use_objstms=True)
                            outputs.append(destination)
                        finally:
                            piece.close()
            else:
                for index, (first, last) in enumerate(page_ranges, start=1):
                    piece = pymupdf.open()
                    try:
                        piece.insert_pdf(document, from_page=first, to_page=last)
                        destination = output_dir / f"{Path(original_name).stem}-part-{index}.pdf"
                        piece.save(destination, garbage=3, deflate=True, use_objstms=True)
                        outputs.append(destination)
                    finally:
                        piece.close()
            return outputs, "application/pdf"

        if operation == "pdf.to_image":
            outputs = []
            stem = Path(original_name).stem
            for index, page in enumerate(document, start=1):
                pixmap = page.get_pixmap(dpi=150, colorspace=pymupdf.csRGB, alpha=False)
                destination = output_dir / f"{stem}-page-{index}.jpg"
                image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                image.save(destination, format="JPEG", quality=85, optimize=True)
                outputs.append(destination)
            return outputs, "image/jpeg"

    except (
        InvalidPdfError,
        NoOcrTextError,
        OcrProcessingError,
        MarkdownConversionError,
        NoEmbeddedImagesError,
        WordConversionError,
        PowerPointConversionError,
        ExcelConversionError,
    ):
        raise
    except Exception as exc:
        raise InvalidPdfError from exc
    finally:
        document.close()
        if ocr_source is not None:
            ocr_source.unlink(missing_ok=True)
    raise InvalidPdfError


def __getattr__(name: str) -> object:
    return lazy_feature_attribute(name, package="i_love_open_converter")
