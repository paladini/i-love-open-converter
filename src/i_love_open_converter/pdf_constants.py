"""PyMuPDF constants exported at runtime but missing from its type stubs."""

# ruff: noqa: B009

import pymupdf

PDF_ANNOT_REDACT: int = getattr(pymupdf, "PDF_ANNOT_REDACT")
PDF_ENCRYPT_AES_256: int = getattr(pymupdf, "PDF_ENCRYPT_AES_256")
PDF_ENCRYPT_NONE: int = getattr(pymupdf, "PDF_ENCRYPT_NONE")
PDF_FIELD_IS_READ_ONLY: int = getattr(pymupdf, "PDF_FIELD_IS_READ_ONLY")
PDF_REDACT_IMAGE_PIXELS: int = getattr(pymupdf, "PDF_REDACT_IMAGE_PIXELS")
PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED: int = getattr(
    pymupdf, "PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED"
)
PDF_REDACT_TEXT_REMOVE: int = getattr(pymupdf, "PDF_REDACT_TEXT_REMOVE")
PDF_TX_FIELD_IS_MULTILINE: int = getattr(pymupdf, "PDF_TX_FIELD_IS_MULTILINE")
PDF_WIDGET_TYPE_CHECKBOX: int = getattr(pymupdf, "PDF_WIDGET_TYPE_CHECKBOX")
PDF_WIDGET_TYPE_COMBOBOX: int = getattr(pymupdf, "PDF_WIDGET_TYPE_COMBOBOX")
PDF_WIDGET_TYPE_LISTBOX: int = getattr(pymupdf, "PDF_WIDGET_TYPE_LISTBOX")
PDF_WIDGET_TYPE_RADIOBUTTON: int = getattr(pymupdf, "PDF_WIDGET_TYPE_RADIOBUTTON")
PDF_WIDGET_TYPE_SIGNATURE: int = getattr(pymupdf, "PDF_WIDGET_TYPE_SIGNATURE")
PDF_WIDGET_TYPE_TEXT: int = getattr(pymupdf, "PDF_WIDGET_TYPE_TEXT")
