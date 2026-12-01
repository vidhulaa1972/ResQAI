"""Image validation and EXIF metadata extraction using Pillow."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from typing import Any

from PIL import ExifTags, Image, ImageOps, UnidentifiedImageError

from app.config import Config


class ImageValidationError(ValueError):
    """Raised when an uploaded image fails validation."""

    def __init__(self, message: str, status_code: int = 400, code: str = "VALIDATION_ERROR"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


@dataclass
class ValidatedImage:
    """Result of validating an uploaded image."""

    original_filename: str
    source_type: str
    image_format: str
    mime_type: str
    file_size_bytes: int
    width: int
    height: int
    sha256: str
    exif_metadata: dict[str, Any]
    latitude: float | None
    longitude: float | None
    coord_source: str | None


FORMAT_TO_MIME = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "TIFF": "image/tiff",
}


def _rational_to_float(val: Any) -> float:
    """Convert Pillow IFDRational or (num, den) tuple into float."""
    if isinstance(val, tuple) and len(val) == 2:
        num, den = val
        if den == 0:
            raise ValueError("Zero denominator in GPS rational")
        return float(num) / float(den)
    return float(val)


def _dms_to_decimal(dms: Any, ref: str) -> float | None:
    """Convert EXIF DMS coordinates + hemisphere ref into decimal degrees."""
    try:
        if not isinstance(dms, (list, tuple)) or len(dms) != 3:
            return None
        degrees = _rational_to_float(dms[0])
        minutes = _rational_to_float(dms[1])
        seconds = _rational_to_float(dms[2])
        decimal = degrees + (minutes / 60.0) + (seconds / 3600.0)
        ref_str = str(ref).strip().upper()
        if ref_str in ("S", "W"):
            decimal = -abs(decimal)
        elif ref_str in ("N", "E"):
            decimal = abs(decimal)
        else:
            return None
        return round(decimal, 6)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _extract_exif_and_gps(img: Image.Image) -> tuple[dict[str, Any], float | None, float | None]:
    """Extract safe summary EXIF tags and real GPS coordinates if present."""
    metadata: dict[str, Any] = {}
    latitude: float | None = None
    longitude: float | None = None

    try:
        exif = img.getexif()
    except Exception:
        return metadata, None, None

    if not exif:
        return metadata, None, None

    tag_map = ExifTags.TAGS
    for tag_id, value in exif.items():
        tag_name = tag_map.get(tag_id, str(tag_id))
        if tag_name in ("Make", "Model", "DateTime", "DateTimeOriginal", "Software"):
            metadata[tag_name] = str(value)[:120]

    # GPSInfo is typically stored in IFD 0x8825
    try:
        gps_ifd = exif.get_ifd(ExifTags.IFD.GPSInfo)
    except Exception:
        gps_ifd = None

    if gps_ifd:
        gps_tags = ExifTags.GPSTAGS
        gps_named = {gps_tags.get(k, k): v for k, v in gps_ifd.items()}
        lat_dms = gps_named.get("GPSLatitude")
        lat_ref = gps_named.get("GPSLatitudeRef")
        lng_dms = gps_named.get("GPSLongitude")
        lng_ref = gps_named.get("GPSLongitudeRef")

        if lat_dms and lat_ref and lng_dms and lng_ref:
            parsed_lat = _dms_to_decimal(lat_dms, lat_ref)
            parsed_lng = _dms_to_decimal(lng_dms, lng_ref)
            if (
                parsed_lat is not None
                and parsed_lng is not None
                and -90.0 <= parsed_lat <= 90.0
                and -180.0 <= parsed_lng <= 180.0
            ):
                latitude = parsed_lat
                longitude = parsed_lng
                metadata["gps_detected"] = True

    return metadata, latitude, longitude


def parse_manual_coordinates(
    lat_raw: str | float | None,
    lng_raw: str | float | None,
) -> tuple[float | None, float | None]:
    """Validate optional user-supplied latitude/longitude pair."""
    lat_empty = lat_raw is None or str(lat_raw).strip() == ""
    lng_empty = lng_raw is None or str(lng_raw).strip() == ""

    if lat_empty and lng_empty:
        return None, None
    if lat_empty != lng_empty:
        raise ImageValidationError(
            "Both latitude and longitude are required when providing manual coordinates.",
            status_code=400,
            code="INCOMPLETE_COORDINATES",
        )

    try:
        lat = float(lat_raw)  # type: ignore[arg-type]
        lng = float(lng_raw)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ImageValidationError(
            "Latitude and longitude must be valid decimal numbers.",
            status_code=400,
            code="INVALID_COORDINATES",
        ) from exc

    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lng <= 180.0):
        raise ImageValidationError(
            "Coordinates out of range: latitude must be [-90, 90] and longitude [-180, 180].",
            status_code=400,
            code="COORDINATES_OUT_OF_RANGE",
        )

    return round(lat, 6), round(lng, 6)


def validate_uploaded_image(
    file_bytes: bytes,
    filename: str,
    source_type: str,
    manual_lat: str | float | None = None,
    manual_lng: str | float | None = None,
) -> ValidatedImage:
    """Validate image source, extension, file size, format integrity, and EXIF."""
    normalized_source = (source_type or "").strip().lower()
    if normalized_source not in Config.ALLOWED_SOURCES:
        raise ImageValidationError(
            "Invalid imagery source. Select either 'drone' or 'satellite'.",
            status_code=400,
            code="INVALID_SOURCE_TYPE",
        )

    clean_filename = (filename or "").strip()
    if not clean_filename or "." not in clean_filename:
        raise ImageValidationError(
            "Uploaded file must have a valid filename and extension (JPG, PNG, WEBP, or TIFF).",
            status_code=400,
            code="MISSING_EXTENSION",
        )

    ext = clean_filename.rsplit(".", 1)[-1].lower()
    if ext not in Config.ALLOWED_EXTENSIONS:
        raise ImageValidationError(
            f"Unsupported file extension '.{ext}'. Allowed formats: JPG, JPEG, PNG, WEBP, TIFF.",
            status_code=415,
            code="UNSUPPORTED_FORMAT",
        )

    file_size = len(file_bytes)
    if file_size == 0:
        raise ImageValidationError(
            "Uploaded file is empty (0 bytes). Please choose a valid image.",
            status_code=400,
            code="EMPTY_FILE",
        )

    if file_size > Config.MAX_IMAGE_SIZE_BYTES:
        max_mb = Config.MAX_IMAGE_SIZE_BYTES // (1024 * 1024)
        raise ImageValidationError(
            f"File exceeds the {max_mb} MB maximum size limit.",
            status_code=413,
            code="FILE_TOO_LARGE",
        )

    # Guard against decompression bombs and verify actual image structure
    previous_max_pixels = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = Config.MAX_IMAGE_WIDTH * Config.MAX_IMAGE_HEIGHT

    try:
        with Image.open(io.BytesIO(file_bytes)) as img_verify:
            detected_format = (img_verify.format or "").upper()
            img_verify.verify()

        with Image.open(io.BytesIO(file_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            width, height = img.size
            exif_metadata, exif_lat, exif_lng = _extract_exif_and_gps(img)
    except Image.DecompressionBombError as exc:
        raise ImageValidationError(
            "Image resolution exceeds safe processing limits.",
            status_code=400,
            code="IMAGE_TOO_LARGE",
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ImageValidationError(
            "The uploaded file is corrupted or not a valid image.",
            status_code=400,
            code="CORRUPTED_IMAGE",
        ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_max_pixels

    if detected_format not in Config.ALLOWED_PIL_FORMATS:
        raise ImageValidationError(
            f"Unsupported image encoding '{detected_format or 'unknown'}'. Allowed: JPEG, PNG, WEBP, TIFF.",
            status_code=415,
            code="UNSUPPORTED_ENCODING",
        )

    if width < Config.MIN_IMAGE_WIDTH or height < Config.MIN_IMAGE_HEIGHT:
        raise ImageValidationError(
            f"Image dimensions ({width}x{height}) are too small. Minimum required is "
            f"{Config.MIN_IMAGE_WIDTH}x{Config.MIN_IMAGE_HEIGHT} px.",
            status_code=400,
            code="IMAGE_TOO_SMALL",
        )

    if width > Config.MAX_IMAGE_WIDTH or height > Config.MAX_IMAGE_HEIGHT:
        raise ImageValidationError(
            f"Image dimensions ({width}x{height}) exceed maximum allowed "
            f"{Config.MAX_IMAGE_WIDTH}x{Config.MAX_IMAGE_HEIGHT} px.",
            status_code=400,
            code="DIMENSIONS_TOO_LARGE",
        )

    user_lat, user_lng = parse_manual_coordinates(manual_lat, manual_lng)

    # Prefer user-supplied coordinates if explicitly entered; otherwise use real EXIF GPS if found
    final_lat: float | None = None
    final_lng: float | None = None
    coord_source: str | None = None
    if user_lat is not None and user_lng is not None:
        final_lat, final_lng = user_lat, user_lng
        coord_source = "user"
    elif exif_lat is not None and exif_lng is not None:
        final_lat, final_lng = exif_lat, exif_lng
        coord_source = "exif"

    sha256 = hashlib.sha256(file_bytes).hexdigest()

    return ValidatedImage(
        original_filename=clean_filename,
        source_type=normalized_source,
        image_format=detected_format,
        mime_type=FORMAT_TO_MIME[detected_format],
        file_size_bytes=file_size,
        width=width,
        height=height,
        sha256=sha256,
        exif_metadata=exif_metadata,
        latitude=final_lat,
        longitude=final_lng,
        coord_source=coord_source,
    )
