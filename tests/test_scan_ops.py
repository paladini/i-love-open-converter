from io import BytesIO

import numpy as np
import pytest
from PIL import Image, ImageDraw

from i_love_open_converter.scan_ops import (
    MAX_SCAN_PIXELS,
    InvalidScanImageError,
    InvalidScanOptionsError,
    apply_perspective,
    apply_scan_preset,
    detect_document_corners,
    inspect_scan_dimensions,
    open_scan_image,
    validate_corners_for_image,
    validate_normalized_corners,
)


def _skewed_page() -> Image.Image:
    image = Image.new("RGB", (800, 1000), (45, 48, 50))
    draw = ImageDraw.Draw(image)
    draw.polygon([(85, 75), (715, 120), (660, 915), (135, 865)], fill="white")
    for y in range(230, 740, 65):
        draw.line((190, y, 550, y), fill=(65, 65, 65), width=4)
    return image


def test_detection_finds_perspective_page_and_warp_is_bounded():
    image = _skewed_page()
    corners, confidence = detect_document_corners(image)

    assert confidence == "high"
    assert corners[0][0] == pytest.approx(0.1, abs=0.05), corners
    assert corners[0][1] == pytest.approx(0.08, abs=0.05)
    corrected = apply_perspective(image, corners)
    assert corrected.width > 400
    assert corrected.height > corrected.width
    assert corrected.width * corrected.height <= image.width * image.height


def test_ambiguous_page_falls_back_to_full_original_frame():
    image = Image.new("RGB", (400, 300), "white")

    corners, confidence = detect_document_corners(image)

    assert confidence == "low"
    assert corners == ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))


def test_crop_validation_rejects_crossing_small_or_off_canvas_corners():
    with pytest.raises(InvalidScanOptionsError):
        validate_normalized_corners([[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.9]])
    with pytest.raises(InvalidScanOptionsError):
        validate_normalized_corners([[0, 0], [0.05, 0], [0.05, 0.05], [0, 0.05]])
    with pytest.raises(InvalidScanOptionsError):
        validate_normalized_corners([[-0.1, 0], [0.9, 0], [0.9, 1], [0, 1]])

    corners = validate_normalized_corners([[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]])
    with pytest.raises(InvalidScanOptionsError):
        validate_corners_for_image(corners, 10, 10)


@pytest.mark.parametrize("preset", ["color", "grayscale", "black_white"])
def test_scan_presets_are_deterministic_and_color_modes_are_expected(preset):
    image = _skewed_page().crop((120, 140, 680, 850))

    output = apply_scan_preset(image, preset)
    pixels = np.asarray(output)

    assert output.size == image.size
    if preset == "color":
        assert np.array_equal(pixels, np.asarray(image))
    elif preset == "grayscale":
        assert np.array_equal(pixels[:, :, 0], pixels[:, :, 1])
        assert np.array_equal(pixels[:, :, 1], pixels[:, :, 2])
    else:
        assert set(np.unique(pixels)).issubset({0, 255})


def test_scan_input_limits_are_checked_from_image_header_before_pixel_decode(monkeypatch):
    class HeaderOnlyImage:
        format = "JPEG"
        n_frames = 1
        size = (MAX_SCAN_PIXELS // 2 + 1, 2)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def fail_if_decoded(*_args, **_kwargs):
        pytest.fail("oversized scan must be rejected before decoding")

    monkeypatch.setattr("i_love_open_converter.scan_ops.Image.open", lambda *_: HeaderOnlyImage())
    monkeypatch.setattr("i_love_open_converter.scan_ops.ImageOps.exif_transpose", fail_if_decoded)

    with pytest.raises(InvalidScanImageError):
        open_scan_image(BytesIO(b"header"))


def test_scan_dimensions_check_exif_orientation_without_decoding_pixels(monkeypatch):
    class HeaderOnlyImage:
        format = "JPEG"
        n_frames = 1
        size = (120, 240)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def getexif(self):
            return {274: 6}

    def fail_if_decoded(*_args, **_kwargs):
        pytest.fail("scan preflight must not decode the image")

    monkeypatch.setattr("i_love_open_converter.scan_ops.Image.open", lambda *_: HeaderOnlyImage())
    monkeypatch.setattr("i_love_open_converter.scan_ops.ImageOps.exif_transpose", fail_if_decoded)

    assert inspect_scan_dimensions(BytesIO(b"header")) == (240, 120)


def test_crop_validation_rejects_integers_that_cannot_be_converted_to_float():
    huge = 10**400

    with pytest.raises(InvalidScanOptionsError):
        validate_normalized_corners([[huge, 0], [1, 0], [1, 1], [0, 1]])


def test_exif_orientation_is_normalized_before_detection_and_crop_coordinates():
    image = Image.new("RGB", (120, 240), "white")
    exif = Image.Exif()
    exif[274] = 6
    encoded = BytesIO()
    image.save(encoded, format="JPEG", exif=exif)

    opened = open_scan_image(encoded.getvalue())

    assert opened.size == (240, 120)
