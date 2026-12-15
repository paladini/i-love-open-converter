from __future__ import annotations

import math
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_SCAN_PIXELS = 40_000_000
MAX_SCAN_SIDE = 16_000
MAX_SCAN_PREVIEW_SIDE = 1_600
MIN_CROP_SIDE_PIXELS = 16
MIN_CROP_AREA_RATIO = 0.02
SCAN_PRESETS = {"color", "grayscale", "black_white"}
SUPPORTED_SCAN_FORMATS = {"BMP", "JPEG", "PNG", "TIFF", "WEBP"}

NormalizedPoint = tuple[float, float]
NormalizedCorners = tuple[NormalizedPoint, NormalizedPoint, NormalizedPoint, NormalizedPoint]


class InvalidScanImageError(ValueError):
    """The scan is unsupported or exceeds safe processing limits."""


class InvalidScanOptionsError(ValueError):
    """Scan crop or output options are invalid."""


@dataclass(frozen=True)
class ScanPreview:
    content: bytes
    corners: NormalizedCorners
    confidence: str


def open_scan_image(source: str | BinaryIO | bytes) -> Image.Image:
    """Load a single supported scan with EXIF orientation applied and pixel limits checked."""
    try:
        stream = BytesIO(source) if isinstance(source, bytes) else source
        with Image.open(stream) as opened:
            if (opened.format or "").upper() not in SUPPORTED_SCAN_FORMATS:
                raise InvalidScanImageError
            if getattr(opened, "n_frames", 1) != 1:
                raise InvalidScanImageError
            width, height = opened.size
            _validate_dimensions(width, height)
            oriented = ImageOps.exif_transpose(opened)
            oriented.load()
            return _to_rgb(oriented)
    except InvalidScanImageError:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        UnidentifiedImageError,
        ValueError,
    ) as exc:
        raise InvalidScanImageError from exc


def _to_rgb(image: Image.Image) -> Image.Image:
    if image.mode == "RGB":
        return image.copy()
    if "A" in image.getbands() or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", image.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return image.convert("RGB")


def _validate_dimensions(width: int, height: int) -> None:
    if (
        width < 2
        or height < 2
        or width > MAX_SCAN_SIDE
        or height > MAX_SCAN_SIDE
        or width * height > MAX_SCAN_PIXELS
    ):
        raise InvalidScanImageError


def inspect_scan_dimensions(source: str | Path | BinaryIO) -> tuple[int, int]:
    """Read scan dimensions and EXIF orientation without decoding image pixels."""
    try:
        with Image.open(source) as opened:
            if (opened.format or "").upper() not in SUPPORTED_SCAN_FORMATS:
                raise InvalidScanImageError
            if getattr(opened, "n_frames", 1) != 1:
                raise InvalidScanImageError
            width, height = opened.size
            _validate_dimensions(width, height)
            if opened.getexif().get(274) in {5, 6, 7, 8}:
                width, height = height, width
            return width, height
    except InvalidScanImageError:
        raise
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        OSError,
        UnidentifiedImageError,
        ValueError,
    ) as exc:
        raise InvalidScanImageError from exc


def validate_normalized_corners(value: object) -> NormalizedCorners:
    if not isinstance(value, list) or len(value) != 4:
        raise InvalidScanOptionsError
    points: list[NormalizedPoint] = []
    for point in value:
        if not isinstance(point, list) or len(point) != 2:
            raise InvalidScanOptionsError
        x, y = point
        if (
            isinstance(x, bool)
            or isinstance(y, bool)
            or not isinstance(x, (int, float))
            or not isinstance(y, (int, float))
            or not 0.0 <= x <= 1.0
            or not 0.0 <= y <= 1.0
        ):
            raise InvalidScanOptionsError
        try:
            normalized_x = float(x)
            normalized_y = float(y)
        except OverflowError as exc:
            raise InvalidScanOptionsError from exc
        if not math.isfinite(normalized_x) or not math.isfinite(normalized_y):
            raise InvalidScanOptionsError
        points.append((normalized_x, normalized_y))
    corners = tuple(points)
    if not _is_convex_clockwise(corners):
        raise InvalidScanOptionsError
    area = _polygon_area(corners)
    if area < MIN_CROP_AREA_RATIO:
        raise InvalidScanOptionsError
    return corners  # type: ignore[return-value]


def validate_corners_for_image(corners: NormalizedCorners, width: int, height: int) -> None:
    _validate_dimensions(width, height)
    points = [(x * (width - 1), y * (height - 1)) for x, y in corners]
    if any(
        math.dist(points[index], points[(index + 1) % 4]) < MIN_CROP_SIDE_PIXELS
        for index in range(4)
    ):
        raise InvalidScanOptionsError
    pixel_area = _polygon_area(points)
    if pixel_area < max(MIN_CROP_SIDE_PIXELS**2, width * height * MIN_CROP_AREA_RATIO):
        raise InvalidScanOptionsError


def _polygon_area(points: tuple[NormalizedPoint, ...] | list[tuple[float, float]]) -> float:
    return abs(
        sum(
            points[index][0] * points[(index + 1) % len(points)][1]
            - points[(index + 1) % len(points)][0] * points[index][1]
            for index in range(len(points))
        )
        / 2
    )


def _is_convex_clockwise(points: tuple[NormalizedPoint, ...]) -> bool:
    crosses = []
    for index in range(4):
        current = points[index]
        following = points[(index + 1) % 4]
        after = points[(index + 2) % 4]
        cross = (following[0] - current[0]) * (after[1] - following[1]) - (
            following[1] - current[1]
        ) * (after[0] - following[0])
        crosses.append(cross)
    return all(value > 1e-5 for value in crosses)


def _order_corners(points: np.ndarray) -> NormalizedCorners:
    center = points.mean(axis=0)
    angles = np.arctan2(points[:, 1] - center[1], points[:, 0] - center[0])
    ordered = points[np.argsort(angles)]
    start = int(np.argmin(ordered[:, 0] + ordered[:, 1]))
    ordered = np.roll(ordered, -start, axis=0)
    result = tuple((float(point[0]), float(point[1])) for point in ordered)
    if not _is_convex_clockwise(result):
        raise InvalidScanOptionsError
    return result  # type: ignore[return-value]


def detect_document_corners(image: Image.Image) -> tuple[NormalizedCorners, str]:
    """Return a conservative detected quadrilateral or the full-frame manual fallback."""
    import cv2

    preview = ImageOps.contain(
        image.convert("RGB"),
        (MAX_SCAN_PREVIEW_SIDE, MAX_SCAN_PREVIEW_SIDE),
        method=Image.Resampling.LANCZOS,
    )
    pixels = np.asarray(preview)
    gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 40, 120)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    preview_area = float(preview.width * preview.height)

    candidates: list[tuple[float, NormalizedCorners]] = []
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:80]:
        area = float(cv2.contourArea(contour))
        area_ratio = area / preview_area
        if not 0.12 <= area_ratio <= 0.97:
            continue
        perimeter = cv2.arcLength(contour, True)
        if perimeter <= 0:
            continue
        approximation = cv2.approxPolyDP(contour, 0.018 * perimeter, True)
        if len(approximation) != 4 or not cv2.isContourConvex(approximation):
            continue
        points = approximation.reshape(4, 2).astype(np.float64)
        try:
            normalized_points = points / np.array(
                [max(1, preview.width - 1), max(1, preview.height - 1)], dtype=np.float64
            )
            corners = _order_corners(normalized_points)
            validate_corners_for_image(corners, preview.width, preview.height)
        except InvalidScanOptionsError:
            continue
        side_a = max(math.dist(points[0], points[1]), math.dist(points[2], points[3]))
        side_b = max(math.dist(points[1], points[2]), math.dist(points[3], points[0]))
        aspect = max(side_a, side_b) / max(1.0, min(side_a, side_b))
        if not 0.35 <= aspect <= 2.85:
            continue
        if min(points[:, 0]) < preview.width * 0.005 or max(points[:, 0]) > preview.width * 0.995:
            continue
        if min(points[:, 1]) < preview.height * 0.005 or max(points[:, 1]) > preview.height * 0.995:
            continue
        candidates.append((area_ratio, corners))

    if not candidates:
        return ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)), "low"

    _, normalized = max(candidates, key=lambda item: item[0])
    return normalized, "high"


def apply_perspective(image: Image.Image, corners: NormalizedCorners) -> Image.Image:
    import cv2

    validate_corners_for_image(corners, image.width, image.height)
    source = np.asarray(corners, dtype=np.float32)
    source[:, 0] *= image.width - 1
    source[:, 1] *= image.height - 1
    top_width = math.dist(source[0], source[1])
    bottom_width = math.dist(source[3], source[2])
    left_height = math.dist(source[0], source[3])
    right_height = math.dist(source[1], source[2])
    target_width = max(2, math.ceil(max(top_width, bottom_width)))
    target_height = max(2, math.ceil(max(left_height, right_height)))

    pixel_limit = min(MAX_SCAN_PIXELS, image.width * image.height)
    scale = min(
        1.0,
        MAX_SCAN_SIDE / max(target_width, target_height),
        math.sqrt(pixel_limit / (target_width * target_height)),
    )
    target_width = max(2, math.floor(target_width * scale))
    target_height = max(2, math.floor(target_height * scale))
    if target_width * target_height > pixel_limit:
        target_height = max(2, pixel_limit // target_width)

    destination = np.array(
        [
            [0, 0],
            [target_width - 1, 0],
            [target_width - 1, target_height - 1],
            [0, target_height - 1],
        ],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(source, destination)
    warped = cv2.warpPerspective(
        np.asarray(image.convert("RGB")),
        matrix,
        (target_width, target_height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return Image.fromarray(warped, mode="RGB")


def apply_scan_preset(image: Image.Image, preset: str) -> Image.Image:
    if preset not in SCAN_PRESETS:
        raise InvalidScanOptionsError
    rgb = image.convert("RGB")
    if preset == "color":
        return rgb

    import cv2

    gray = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2GRAY)
    if preset == "grayscale":
        return Image.fromarray(gray).convert("RGB")

    minimum_side = min(rgb.size)
    block_size = min(41, minimum_side if minimum_side % 2 else minimum_side - 1)
    if block_size < 3:
        raise InvalidScanImageError
    cleaned = cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        block_size,
        11,
    )
    return Image.fromarray(cleaned).convert("RGB")


def encode_scan_image(image: Image.Image, preset: str = "color") -> bytes:
    output = BytesIO()
    if preset == "black_white":
        image.convert("1").save(output, format="PNG", optimize=False)
    else:
        image.convert("RGB").save(output, format="JPEG", quality=94, optimize=False)
    return output.getvalue()


def _preview_bytes(image: Image.Image, preset: str) -> bytes:
    preview = ImageOps.contain(
        image.convert("RGB"),
        (MAX_SCAN_PREVIEW_SIDE, MAX_SCAN_PREVIEW_SIDE),
        method=Image.Resampling.LANCZOS,
    )
    if preset == "black_white":
        return encode_scan_image(preview, preset)
    output = BytesIO()
    preview.save(output, format="JPEG", quality=82, optimize=False)
    return output.getvalue()


def make_scan_preview(
    source: bytes | BinaryIO,
    *,
    corners: NormalizedCorners | None = None,
    preset: str = "color",
    cleanup: bool | None = None,
) -> ScanPreview:
    image = open_scan_image(source)
    if preset not in SCAN_PRESETS:
        raise InvalidScanOptionsError
    if corners is None:
        detected, confidence = detect_document_corners(image)
        apply_crop = confidence == "high" if cleanup is None else cleanup and confidence == "high"
    else:
        detected = validate_normalized_corners([[x, y] for x, y in corners])
        validate_corners_for_image(detected, image.width, image.height)
        confidence = "manual"
        apply_crop = cleanup is not False

    processed = apply_perspective(image, detected) if apply_crop else image.copy()
    processed = apply_scan_preset(processed, preset)
    return ScanPreview(_preview_bytes(processed, preset), detected, confidence)


def prepare_scan_for_pdf(
    source: str,
    *,
    cleanup: bool,
    corners: NormalizedCorners | None,
    preset: str,
) -> tuple[bytes, tuple[int, int]]:
    image = open_scan_image(source)
    processed = image
    if cleanup:
        if corners is None:
            corners, confidence = detect_document_corners(image)
            if confidence != "high":
                raise InvalidScanOptionsError
        validate_corners_for_image(corners, image.width, image.height)
        processed = apply_perspective(image, corners)
    if preset != "color" or cleanup:
        processed = apply_scan_preset(processed, preset)
    return encode_scan_image(processed, preset), processed.size
