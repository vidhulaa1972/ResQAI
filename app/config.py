"""Centralized configuration for ResQAI."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class ModelConfig:
    """Configuration for source-specific AI detection models (Phase 2)."""

    source_type: str
    display_name: str
    weights_path: Path
    architecture: str
    target_classes: tuple[str, ...]
    input_size: int
    confidence_threshold: float
    notes: str

    def is_configured(self) -> bool:
        """Return True only when real trained weights exist on disk."""
        return self.weights_path.is_file() and self.weights_path.stat().st_size > 0

    def to_dict(self) -> dict:
        try:
            weights_display = str(self.weights_path.relative_to(BASE_DIR))
        except ValueError:
            weights_display = str(self.weights_path)
        return {
            "source_type": self.source_type,
            "display_name": self.display_name,
            "weights_path": weights_display,
            "weights_available": self.is_configured(),
            "architecture": self.architecture,
            "target_classes": list(self.target_classes),
            "input_size": self.input_size,
            "confidence_threshold": self.confidence_threshold,
            "notes": self.notes,
        }


def _resolve_storage_dir(env_key: str, default_subpath: str) -> Path:
    """Resolve storage path from explicit env var, RESQAI_DATA_DIR, or repo default."""
    explicit = os.environ.get(env_key)
    if explicit:
        return Path(explicit)
    data_dir = os.environ.get("RESQAI_DATA_DIR")
    if data_dir:
        return Path(data_dir) / default_subpath
    return BASE_DIR / default_subpath


class Config:
    """Base Flask & application configuration."""

    SECRET_KEY = os.environ.get("RESQAI_SECRET_KEY", "resqai-dev-secret-change-in-prod")
    PROXY_SECRET = os.environ.get("RESQAI_PROXY_SECRET", "")
    PROXY_SECRET_HEADER = os.environ.get("RESQAI_PROXY_SECRET_HEADER", "X-ResQAI-Proxy-Secret")
    ALLOWED_ORIGINS = os.environ.get("RESQAI_ALLOWED_ORIGINS", "")
    ALLOW_NETLIFY_PREVIEWS = os.environ.get("RESQAI_ALLOW_NETLIFY_PREVIEWS", "1") == "1"

    DATA_DIR = Path(os.environ.get("RESQAI_DATA_DIR", str(BASE_DIR)))
    DATABASE_PATH = _resolve_storage_dir("RESQAI_DB_PATH", "instance/resqai.db")
    UPLOAD_ROOT = _resolve_storage_dir("RESQAI_UPLOAD_ROOT", "uploads")
    WEIGHTS_DIR = _resolve_storage_dir("RESQAI_WEIGHTS_DIR", "models_weights")

    # Validation limits
    MAX_CONTENT_LENGTH = 25 * 1024 * 1024  # 25 MB hard Flask request limit
    MAX_IMAGE_SIZE_BYTES = 25 * 1024 * 1024
    MIN_IMAGE_WIDTH = 64
    MIN_IMAGE_HEIGHT = 64
    MAX_IMAGE_WIDTH = 20000
    MAX_IMAGE_HEIGHT = 20000

    ALLOWED_SOURCES = ("drone", "satellite")
    ALLOWED_EXTENSIONS = ("jpg", "jpeg", "png", "webp", "tif", "tiff")
    ALLOWED_PIL_FORMATS = ("JPEG", "PNG", "WEBP", "TIFF")

    # Copernicus Data Space Ecosystem STAC configuration (Step 1: Sentinel-2 Discovery)
    COPERNICUS_STAC_URL = os.environ.get(
        "COPERNICUS_STAC_URL", "https://stac.dataspace.copernicus.eu/v1"
    ).rstrip("/")
    COPERNICUS_COLLECTION = os.environ.get("COPERNICUS_COLLECTION", "sentinel-2-l2a")
    COPERNICUS_TIMEOUT_SECONDS = int(os.environ.get("COPERNICUS_TIMEOUT_SECONDS", "60"))
    SATELLITE_PILOT_LOCATION = os.environ.get(
        "RESQAI_PILOT_LOCATION", "Chennai, Tamil Nadu, India"
    )
    SATELLITE_DEFAULT_BBOX = tuple(
        float(x.strip())
        for x in os.environ.get(
            "RESQAI_DEFAULT_BBOX", "80.05,12.85,80.35,13.25"
        ).split(",")
    )
    SATELLITE_DEFAULT_CLOUD_COVER = float(
        os.environ.get("RESQAI_DEFAULT_MAX_CLOUD", "30")
    )
    SATELLITE_DEFAULT_LIMIT = int(os.environ.get("RESQAI_SATELLITE_LIMIT", "10"))

    # Separate model configurations for Drone vs Satellite imagery (Phase 2)
    DRONE_MODEL_CONFIG = ModelConfig(
        source_type="drone",
        display_name="Drone UAV Close-Range Detector",
        weights_path=WEIGHTS_DIR / "drone_obstruction_yolo.pt",
        architecture="Ultralytics YOLO (oblique/nadir UAV view) + OpenCV flood/road mask",
        target_classes=(
            "fallen_tree",
            "debris_pile",
            "stranded_vehicle",
            "floodwater",
            "road_crack_collapse",
            "landslide",
        ),
        input_size=1280,
        confidence_threshold=0.35,
        notes=(
            "Tuned for high-resolution oblique and low-altitude UAV imagery where "
            "individual obstructions and lane-level blockages are visible."
        ),
    )

    SATELLITE_MODEL_CONFIG = ModelConfig(
        source_type="satellite",
        display_name="Satellite Overhead Corridor Detector",
        weights_path=WEIGHTS_DIR / "satellite_corridor_yolo.pt",
        architecture="Ultralytics YOLO (tiled nadir orthophoto) + OpenCV surface segmentation",
        target_classes=(
            "road_washout",
            "wide_floodwater",
            "bridge_collapse",
            "large_debris_field",
            "landslide_scarp",
            "blocked_intersection",
        ),
        input_size=1024,
        confidence_threshold=0.30,
        notes=(
            "Designed for wide-area nadir satellite tiles with lower ground-sampling "
            "distance; cannot share weights directly with low-altitude drone models."
        ),
    )

    @classmethod
    def get_model_config(cls, source_type: str, weights_dir: Path | None = None) -> ModelConfig:
        base_cfg: ModelConfig
        if source_type == "drone":
            base_cfg = cls.DRONE_MODEL_CONFIG
        elif source_type == "satellite":
            base_cfg = cls.SATELLITE_MODEL_CONFIG
        else:
            raise ValueError(f"Unsupported imagery source: {source_type}")

        if weights_dir is None:
            return base_cfg
        return ModelConfig(
            source_type=base_cfg.source_type,
            display_name=base_cfg.display_name,
            weights_path=Path(weights_dir) / base_cfg.weights_path.name,
            architecture=base_cfg.architecture,
            target_classes=base_cfg.target_classes,
            input_size=base_cfg.input_size,
            confidence_threshold=base_cfg.confidence_threshold,
            notes=base_cfg.notes,
        )


class TestConfig(Config):
    """Test-specific configuration."""

    TESTING = True
