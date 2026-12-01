"""Phase 2 Architecture: AI road blockage detection (YOLO + OpenCV).

Supports separate model configurations for drone vs satellite imagery.
Never produces synthetic or fabricated detections: if Ultralytics, OpenCV, or
trained model weights are unavailable, it explicitly reports that AI detection
is not yet configured.
"""

from __future__ import annotations

import importlib.util
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from app.config import Config, ModelConfig


@dataclass
class DetectionResult:
    """Structured output for a Phase 2 inference run."""

    configured: bool
    status: str
    source_type: str
    model_name: str
    weights_path: str
    message: str
    dependencies: dict[str, bool]
    detections: list[dict[str, Any]] = field(default_factory=list)
    floodwater_coverage_pct: float | None = None
    road_surface_segmented: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AIDetectionPipeline:
    """Source-aware AI detection coordinator for drone and satellite imagery."""

    @staticmethod
    def check_dependencies() -> dict[str, bool]:
        """Inspect whether Phase 2 CV/YOLO Python libraries are installed."""
        return {
            "opencv": importlib.util.find_spec("cv2") is not None,
            "ultralytics": importlib.util.find_spec("ultralytics") is not None,
        }

    @classmethod
    def _resolve_weights_dir(cls, weights_dir: Path | None = None) -> Path:
        if weights_dir is not None:
            return Path(weights_dir)
        try:
            from flask import current_app, has_app_context

            if has_app_context():
                return Path(current_app.config["WEIGHTS_DIR"])
        except Exception:
            pass
        return Config.WEIGHTS_DIR

    @classmethod
    def get_system_readiness(cls, weights_dir: Path | None = None) -> dict[str, Any]:
        """Return honest configuration status for both drone and satellite models."""
        resolved_dir = cls._resolve_weights_dir(weights_dir)
        deps = cls.check_dependencies()
        drone_cfg = Config.get_model_config("drone", weights_dir=resolved_dir)
        sat_cfg = Config.get_model_config("satellite", weights_dir=resolved_dir)

        return {
            "phase": "Phase 1 Active (Phase 2 AI Model Weights Pending)",
            "ai_ready": deps["opencv"]
            and deps["ultralytics"]
            and drone_cfg.is_configured()
            and sat_cfg.is_configured(),
            "weights_dir": str(resolved_dir),
            "dependencies": deps,
            "models": {
                "drone": drone_cfg.to_dict(),
                "satellite": sat_cfg.to_dict(),
            },
        }

    @classmethod
    def analyze(
        cls,
        image_path: Path,
        source_type: str,
        weights_dir: Path | None = None,
    ) -> DetectionResult:
        """Prepare or run road blockage detection for a validated image.

        In Phase 1 (before trained drone/satellite weights are provided), this
        cleanly reports `configured=False` without fabricating detections.
        """
        resolved_dir = cls._resolve_weights_dir(weights_dir)
        model_cfg: ModelConfig = Config.get_model_config(source_type, weights_dir=resolved_dir)
        deps = cls.check_dependencies()

        missing_parts: list[str] = []
        if not deps["ultralytics"]:
            missing_parts.append("ultralytics package")
        if not deps["opencv"]:
            missing_parts.append("opencv-python (cv2) package")
        if not model_cfg.is_configured():
            missing_parts.append(
                f"trained {source_type} model weights at '{model_cfg.weights_path.name}'"
            )

        if missing_parts:
            return DetectionResult(
                configured=False,
                status="not_configured",
                source_type=source_type,
                model_name=model_cfg.display_name,
                weights_path=str(model_cfg.weights_path),
                message=(
                    "AI road blockage detection is not yet configured for "
                    f"{source_type} imagery. Missing: {', '.join(missing_parts)}."
                ),
                dependencies=deps,
            )

        # Phase 2 execution hook: only reached when real weights & packages exist.
        return cls._run_real_inference(image_path, model_cfg, deps)

    @staticmethod
    def _run_real_inference(
        image_path: Path,
        model_cfg: ModelConfig,
        deps: dict[str, bool],
    ) -> DetectionResult:
        """Execute Ultralytics YOLO + OpenCV preprocessing using real weights."""
        import cv2  # type: ignore[import-not-found]
        from ultralytics import YOLO  # type: ignore[import-not-found]

        img = cv2.imread(str(image_path))
        if img is None:
            return DetectionResult(
                configured=False,
                status="read_error",
                source_type=model_cfg.source_type,
                model_name=model_cfg.display_name,
                weights_path=str(model_cfg.weights_path),
                message="OpenCV could not decode the stored image file.",
                dependencies=deps,
            )

        model = YOLO(str(model_cfg.weights_path))
        results = model.predict(
            source=img,
            imgsz=model_cfg.input_size,
            conf=model_cfg.confidence_threshold,
            verbose=False,
        )

        detections: list[dict[str, Any]] = []
        for result in results:
            names = result.names or {}
            if result.boxes is None:
                continue
            for box in result.boxes:
                cls_idx = int(box.cls[0])
                detections.append(
                    {
                        "label": names.get(cls_idx, str(cls_idx)),
                        "confidence": round(float(box.conf[0]), 4),
                        "bbox_xyxy": [round(float(v), 2) for v in box.xyxy[0].tolist()],
                    }
                )

        return DetectionResult(
            configured=True,
            status="completed",
            source_type=model_cfg.source_type,
            model_name=model_cfg.display_name,
            weights_path=str(model_cfg.weights_path),
            message=f"Completed inference with {len(detections)} detection(s).",
            dependencies=deps,
            detections=detections,
        )
