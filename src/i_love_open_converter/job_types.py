from typing import Literal, TypedDict


class SelectionRegion(TypedDict, total=False):
    page: int
    rectangle: list[float]
    x: float
    y: float
    width: float
    height: float


class ConversionOptions(TypedDict, total=False):
    """Validated options shared by jobs and converters; keys depend on the operation."""

    bottom_text: str
    changes: list[dict[str, object]]
    color: str | None
    create: list[dict[str, object]]
    degrees: int
    filter: str
    font: str | None
    font_size: int | None
    format: str
    frame: str
    frame_color: str
    frame_width: int
    height: int
    keep_aspect: bool
    kind: str
    language: str
    left: int
    ocr: bool
    opacity: int
    page: int
    page_selection: str
    page_size: str
    orientation: str
    margin: str
    range_end: int
    range_start: int
    skip_first: int
    scan_pages: list[dict[str, object]]
    pages: list[list[int]]
    percent: int
    position: str
    profile: str
    quality: int
    ranges: str
    rectangle: list[float]
    regions: list[SelectionRegion]
    rotations: dict[str, int] | list[int]
    scale: float
    shape: str | None
    source_count: int
    source_language: str
    split_mode: str
    start: int
    sticker: str
    sticker_color: str
    sticker_position: str
    sticker_size: str
    target_language: str
    text: str | None
    text_color: str
    text_position: str
    text_size: str
    top: int
    top_text: str
    updates: list[dict[str, object]]
    width: int
    x: float
    y: float
    _pdf_input_passwords_submitted: bool


class ArtifactRecord(TypedDict):
    name: str
    relative_path: str
    content_type: str
    size_bytes: int


class StoredArtifact(ArtifactRecord):
    id: int
    job_id: str
    role: Literal["input", "output"]


class JobRecord(TypedDict):
    id: str
    operation: str
    state: Literal["queued", "processing", "succeeded", "failed"]
    options: ConversionOptions
    created_at: str
    updated_at: str
    expires_at: str
    error_code: str | None
    error_message: str | None
    artifacts: list[StoredArtifact]
