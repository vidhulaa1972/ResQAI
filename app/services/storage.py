"""Backend image storage and web preview generation for ResQAI."""

from __future__ import annotations

import io
import uuid
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps
from werkzeug.utils import secure_filename


@dataclass(frozen=True)
class StoredFiles:
    """Paths created in backend storage for an uploaded image."""

    stored_filename: str
    stored_rel_path: str
    preview_rel_path: str


def ensure_storage_dirs(upload_root: Path) -> None:
    """Ensure source-partitioned and preview storage directories exist."""
    (upload_root / "drone").mkdir(parents=True, exist_ok=True)
    (upload_root / "satellite").mkdir(parents=True, exist_ok=True)
    (upload_root / "previews").mkdir(parents=True, exist_ok=True)


def save_uploaded_image(
    upload_root: Path,
    source_type: str,
    original_filename: str,
    file_bytes: bytes,
    image_format: str,
) -> StoredFiles:
    """Persist the original image safely and generate a browser-compatible preview."""
    ensure_storage_dirs(upload_root)

    safe_name = secure_filename(original_filename) or f"imagery.{image_format.lower()}"
    unique_prefix = uuid.uuid4().hex[:12]
    stored_filename = f"{unique_prefix}_{safe_name}"

    stored_rel_path = f"{source_type}/{stored_filename}"
    abs_stored_path = upload_root / stored_rel_path
    abs_stored_path.write_bytes(file_bytes)

    # Generate a web-safe PNG preview for TIFF or oversized images so browser preview always works
    preview_rel_path = stored_rel_path
    if image_format == "TIFF":
        preview_filename = f"{unique_prefix}_preview.png"
        preview_rel_path = f"previews/{preview_filename}"
        abs_preview_path = upload_root / preview_rel_path
        with Image.open(io.BytesIO(file_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            img.thumbnail((1600, 1600))
            img.save(abs_preview_path, format="PNG", optimize=True)

    return StoredFiles(
        stored_filename=stored_filename,
        stored_rel_path=stored_rel_path,
        preview_rel_path=preview_rel_path,
    )


def remove_stored_files(
    upload_root: Path,
    stored_rel_path: str,
    preview_rel_path: str | None = None,
) -> None:
    """Safely remove stored image and preview files from disk if they exist."""
    upload_root_resolved = upload_root.resolve()
    for rel_path in {stored_rel_path, preview_rel_path}:
        if not rel_path:
            continue
        candidate = (upload_root / rel_path).resolve()
        if upload_root_resolved in candidate.parents and candidate.is_file():
            candidate.unlink()
