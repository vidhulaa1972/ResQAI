"""Phase 2+ Auxiliary Service: Locally hosted open-source image embedding similarity.

Provides visual similarity search against reference disaster scenes without
confusing visual similarity with confirmed YOLO road obstruction detection.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from app.config import BASE_DIR, Config


EMBEDDING_MODEL_NAME = "open-source-clip-vit-b32 (local)"
EMBEDDING_WEIGHTS_FILENAME = "image_embedding_model.onnx"


def _resolve_embedding_weights_path(weights_dir: Path | None = None) -> Path:
    if weights_dir is not None:
        return Path(weights_dir) / EMBEDDING_WEIGHTS_FILENAME
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            return Path(current_app.config["WEIGHTS_DIR"]) / EMBEDDING_WEIGHTS_FILENAME
    except Exception:
        pass
    return Config.WEIGHTS_DIR / EMBEDDING_WEIGHTS_FILENAME


class ImageEmbeddingService:
    """Interface for locally hosted visual similarity embeddings."""

    @staticmethod
    def get_status(weights_dir: Path | None = None) -> dict[str, Any]:
        weights_path = _resolve_embedding_weights_path(weights_dir)
        weights_available = weights_path.is_file() and weights_path.stat().st_size > 0
        onnx_available = importlib.util.find_spec("onnxruntime") is not None
        torch_available = importlib.util.find_spec("torch") is not None
        try:
            weights_display = str(weights_path.relative_to(BASE_DIR))
        except ValueError:
            weights_display = str(weights_path)
        return {
            "configured": weights_available and (onnx_available or torch_available),
            "model_name": EMBEDDING_MODEL_NAME,
            "weights_path": weights_display,
            "weights_available": weights_available,
            "runtime_available": onnx_available or torch_available,
            "status": "ready" if (weights_available and (onnx_available or torch_available)) else "not_configured",
            "note": (
                "Visual similarity measures scene resemblance only and does not confirm "
                "specific road obstructions."
            ),
        }

    @classmethod
    def query_similar(cls, image_path: Path) -> dict[str, Any]:
        """Return nearest reference incident match, or unconfigured status."""
        status = cls.get_status()
        if not status["configured"]:
            return {
                "configured": False,
                "status": "not_configured",
                "model_name": EMBEDDING_MODEL_NAME,
                "reference_image": None,
                "similarity_score": None,
                "incident_category": None,
                "message": (
                    "Local open-source image embedding model is not yet configured. "
                    f"Place local embedding weights at '{status['weights_path']}'."
                ),
                "disclaimer": status["note"],
            }
        # Hook for future local embedding inference
        return {
            "configured": True,
            "status": "completed",
            "model_name": EMBEDDING_MODEL_NAME,
            "reference_image": None,
            "similarity_score": None,
            "incident_category": None,
            "message": f"Embedding index empty for {image_path.name}.",
            "disclaimer": status["note"],
        }
