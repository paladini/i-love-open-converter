"""Source-controlled lazy module registry for first-party feature code."""

from __future__ import annotations

from collections.abc import MutableMapping
from importlib import import_module
from types import ModuleType

MODULE_PATHS = {
    "archive": ".pdf_archive",
    "heic": ".heic_ops",
    "html": ".html_ops",
    "image": ".image_ops",
    "ocr": ".ocr_ops",
    "office": ".office_ops",
    "pdf": ".pdf_ops",
    "psd": ".psd_ops",
    "raw": ".raw_ops",
    "scan": ".scan_ops",
    "secret": ".secret_broker",
    "signatures": ".pdf_signatures",
    "svg": ".svg_ops",
    "text_edit": ".pdf_text_edit",
    "translation": ".pdf_translation",
    "urls": ".url_snapshot",
    "pymupdf": "pymupdf",
}

# Only names listed here are exposed to the app/worker namespaces. The JSON
# manifest selects a registered key and can never supply an import path.
MODULE_EXPORTS = {
    "archive": ("pdfa_available", "convert_pdfa"),
    "heic": (
        "MAX_HEIC_INPUT_BYTES",
        "HeicConversionError",
        "HeicImageTooLargeError",
        "HeicUnavailableError",
        "InvalidHeicError",
        "convert_heic_to_image",
        "inspect_heic_header",
    ),
    "html": (
        "MAX_HTML_BYTES",
        "HtmlConversionError",
        "HtmlExternalResourceError",
        "HtmlUnavailableError",
        "convert_html",
        "convert_html_to_images",
    ),
    "image": (
        "EDITOR_COLORS",
        "EDITOR_FILTERS",
        "EDITOR_FRAMES",
        "EDITOR_POSITIONS",
        "EDITOR_SIZES",
        "EDITOR_STICKERS",
        "INPUT_FORMATS",
        "MAX_BACKGROUND_REMOVAL_PIXELS",
        "MAX_FACE_BLUR_PIXELS",
        "MAX_PRIVACY_BLUR_PIXELS",
        "MAX_UPSCALE_PIXELS",
        "InvalidImageError",
        "InvalidImageOptionsError",
        "NoFacesDetectedError",
        "NoPlatesDetectedError",
        "UnsupportedImageError",
        "create_animated_gif",
        "inspect_image",
        "inspect_image_dimensions",
        "process_image",
        "validate_image_blur_regions",
        "validate_image_crop_options",
    ),
    "ocr": ("MAX_OCR_PAGES", "NoOcrTextError", "OcrProcessingError", "make_searchable_pdf"),
    "office": (
        "FAMILIES",
        "OfficeConversionError",
        "OfficeUnavailableError",
        "convert_office",
    ),
    "pdf": (
        "MAX_SPLIT_PAGE_OUTPUTS",
        "ExcelConversionError",
        "ExcelUnavailableError",
        "InvalidPdfError",
        "MarkdownConversionError",
        "NoEmbeddedImagesError",
        "NoSpreadsheetDataError",
        "NoSummaryTextError",
        "PdfPasswordError",
        "PdfPasswordInvalidError",
        "PdfSignatureError",
        "PowerPointConversionError",
        "PowerPointUnavailableError",
        "SummaryLimitError",
        "WordConversionError",
        "WordUnavailableError",
        "_open_pdf",
        "inspect_pdf",
        "inspect_pdf_text",
        "inspect_protected_pdf",
        "list_form_fields",
        "process_pdf",
        "validate_crop_options",
        "validate_edit_options",
        "validate_form_fields",
        "validate_form_updates",
        "validate_page_ranges",
        "validate_redactions",
    ),
    "psd": (
        "InvalidPsdError",
        "PsdConversionError",
        "PsdUnavailableError",
        "convert_psd_to_image",
        "inspect_psd",
    ),
    "raw": (
        "MAX_RAW_INPUT_BYTES",
        "RAW_EXTENSIONS",
        "InvalidRawError",
        "RawConversionError",
        "RawImageTooLargeError",
        "RawUnavailableError",
        "convert_raw_to_jpeg",
    ),
    "scan": (
        "MAX_SCAN_PIXELS",
        "MAX_SCAN_SIDE",
        "SCAN_PRESETS",
        "InvalidScanImageError",
        "InvalidScanOptionsError",
        "inspect_scan_dimensions",
        "make_scan_preview",
        "validate_corners_for_image",
        "validate_normalized_corners",
    ),
    "secret": (
        "CredentialBroker",
        "CredentialBrokerError",
        "CredentialCapacityError",
        "credential_socket_path",
        "remove_legacy_password_sidecars",
        "request_credentials",
    ),
    "signatures": (
        "MAX_PKCS12_BYTES",
        "PdfSignatureError",
        "sign_pdf_with_certificate",
        "verify_pdf_signatures",
    ),
    "svg": (
        "MAX_SVG_BYTES",
        "InvalidSvgError",
        "SvgConversionError",
        "SvgUnavailableError",
        "convert_svg_to_image",
        "inspect_svg",
    ),
    "text_edit": (
        "PdfTextEditError",
        "apply_pdf_text_edits",
        "inspect_pdf_text_page",
        "validate_pdf_text_edit_options",
    ),
    "translation": (
        "InvalidTranslatedPdfError",
        "NoTranslationTextError",
        "TranslationLimitError",
        "TranslationPageOverflowError",
        "TranslationUnavailableError",
        "translate_pdf",
    ),
    "urls": (
        "MAX_URL_TOTAL_BYTES",
        "UrlSnapshotError",
        "UrlSnapshotTooLargeError",
        "UrlSnapshotUnsupportedError",
        "fetch_public_html",
    ),
    "pymupdf": (),
}

FEATURE_EXCEPTION_NAMES = frozenset(
    {
        "HeicConversionError",
        "HeicImageTooLargeError",
        "HeicUnavailableError",
        "HtmlConversionError",
        "HtmlExternalResourceError",
        "HtmlUnavailableError",
        "InvalidHeicError",
        "InvalidImageError",
        "InvalidImageOptionsError",
        "InvalidPdfError",
        "InvalidPsdError",
        "InvalidRawError",
        "InvalidScanImageError",
        "InvalidScanOptionsError",
        "InvalidSvgError",
        "InvalidTranslatedPdfError",
        "MarkdownConversionError",
        "NoEmbeddedImagesError",
        "NoFacesDetectedError",
        "NoOcrTextError",
        "NoPlatesDetectedError",
        "NoSpreadsheetDataError",
        "NoSummaryTextError",
        "NoTranslationTextError",
        "OfficeConversionError",
        "OfficeUnavailableError",
        "PdfPasswordError",
        "PdfPasswordInvalidError",
        "PdfSignatureError",
        "PdfTextEditError",
        "PowerPointConversionError",
        "PowerPointUnavailableError",
        "PsdConversionError",
        "PsdUnavailableError",
        "RawConversionError",
        "RawImageTooLargeError",
        "RawUnavailableError",
        "SummaryLimitError",
        "SvgConversionError",
        "SvgUnavailableError",
        "TranslationLimitError",
        "TranslationPageOverflowError",
        "TranslationUnavailableError",
        "UnsupportedImageError",
        "UrlSnapshotError",
        "UrlSnapshotTooLargeError",
        "UrlSnapshotUnsupportedError",
        "WordConversionError",
        "WordUnavailableError",
        "ExcelConversionError",
        "ExcelUnavailableError",
        "OcrProcessingError",
    }
)


class _FeatureExceptionFallback(Exception):
    """Base marker for exception names whose feature module is not selected."""


def install_feature_exception_fallbacks(namespace: MutableMapping[str, object]) -> None:
    """Keep exception handlers safe when a profile omits their feature module."""
    for name in FEATURE_EXCEPTION_NAMES:
        if name not in namespace:
            fallback = type(
                name,
                (_FeatureExceptionFallback,),
                {
                    "__module__": str(namespace.get("__name__", __name__)),
                    "__feature_exception_fallback__": True,
                },
            )
            namespace[name] = fallback


def registered_module_ids() -> frozenset[str]:
    return frozenset(MODULE_PATHS)


def load_feature_symbols(
    module_ids: frozenset[str] | set[str] | tuple[str, ...],
    namespace: MutableMapping[str, object],
    *,
    package: str,
) -> None:
    """Import only selected registered modules and bind their approved symbols."""
    unknown = set(module_ids) - MODULE_PATHS.keys()
    if unknown:
        raise RuntimeError(f"Unknown registered feature module ids: {', '.join(sorted(unknown))}.")
    for module_id in sorted(module_ids):
        module_path = MODULE_PATHS[module_id]
        module: ModuleType = (
            import_module(module_path, package=package)
            if module_path.startswith(".")
            else import_module(module_path)
        )
        namespace.setdefault(module_id, module)
        for name in MODULE_EXPORTS[module_id]:
            current = namespace.get(name)
            if current is None or getattr(current, "__feature_exception_fallback__", False):
                namespace[name] = getattr(module, name)


def lazy_feature_attribute(name: str, *, package: str) -> object:
    """Resolve a legacy module attribute on demand for explicit tests/tools."""
    for module_id, exports in MODULE_EXPORTS.items():
        if name in exports:
            module_path = MODULE_PATHS[module_id]
            module = (
                import_module(module_path, package=package)
                if module_path.startswith(".")
                else import_module(module_path)
            )
            return getattr(module, name)
    raise AttributeError(name)
