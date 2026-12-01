"""Unit tests for image validation and EXIF GPS extraction."""

from __future__ import annotations

import io

import pytest
from PIL import ExifTags, Image
from PIL.TiffImagePlugin import IFDRational

from app.services.image_validator import ImageValidationError, validate_uploaded_image


def _make_image_bytes(fmt: str = "PNG", size: tuple[int, int] = (200, 150), exif_bytes: bytes | None = None) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", size, color=(20, 120, 140))
    save_kwargs = {"format": fmt}
    if exif_bytes is not None:
        save_kwargs["exif"] = exif_bytes
    img.save(buf, **save_kwargs)
    return buf.getvalue()


def test_valid_drone_png_passes():
    raw = _make_image_bytes("PNG", (320, 240))
    res = validate_uploaded_image(raw, "uav_capture.png", "drone")
    assert res.source_type == "drone"
    assert res.image_format == "PNG"
    assert res.width == 320
    assert res.height == 240
    assert res.latitude is None
    assert res.longitude is None
    assert res.coord_source is None


def test_rejects_invalid_source():
    raw = _make_image_bytes("PNG")
    with pytest.raises(ImageValidationError) as exc:
        validate_uploaded_image(raw, "test.png", "helicopter")
    assert exc.value.code == "INVALID_SOURCE_TYPE"


def test_rejects_unsupported_extension():
    with pytest.raises(ImageValidationError) as exc:
        validate_uploaded_image(b"not-an-image", "notes.txt", "drone")
    assert exc.value.code == "UNSUPPORTED_FORMAT"


def test_rejects_corrupted_bytes_with_jpg_extension():
    with pytest.raises(ImageValidationError) as exc:
        validate_uploaded_image(b"corrupt-jpeg-payload", "fake.jpg", "satellite")
    assert exc.value.code == "CORRUPTED_IMAGE"


def test_rejects_too_small_image():
    raw = _make_image_bytes("PNG", (32, 32))
    with pytest.raises(ImageValidationError) as exc:
        validate_uploaded_image(raw, "tiny.png", "drone")
    assert exc.value.code == "IMAGE_TOO_SMALL"


def test_rejects_partial_manual_coordinates():
    raw = _make_image_bytes("JPEG")
    with pytest.raises(ImageValidationError) as exc:
        validate_uploaded_image(raw, "road.jpg", "satellite", manual_lat="37.77", manual_lng="")
    assert exc.value.code == "INCOMPLETE_COORDINATES"


def test_extracts_real_exif_gps_coordinates():
    exif = Image.Exif()
    exif[ExifTags.Base.Make] = "DJI"
    exif[ExifTags.IFD.GPSInfo] = {
        1: "N",
        2: (IFDRational(37, 1), IFDRational(46, 1), IFDRational(30, 1)),
        3: "W",
        4: (IFDRational(122, 1), IFDRational(25, 1), IFDRational(10, 1)),
    }
    raw = _make_image_bytes("JPEG", (256, 256), exif_bytes=exif.tobytes())
    res = validate_uploaded_image(raw, "gps_drone.jpg", "drone")
    assert res.coord_source == "exif"
    assert res.latitude == pytest.approx(37.775, abs=0.001)
    assert res.longitude == pytest.approx(-122.4194, abs=0.001)
    assert res.exif_metadata.get("Make") == "DJI"
