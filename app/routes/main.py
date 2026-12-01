"""Web UI routes for ResQAI."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, render_template

from app.config import Config
from app.models.database import get_dashboard_stats
from app.services.ai_detector import AIDetectionPipeline
from app.services.embedding_service import ImageEmbeddingService

main_bp = Blueprint("main", __name__)


@main_bp.get("/")
def index():
    """Render the ResQAI landing page and disaster-intelligence dashboard."""
    db_path = current_app.config["DATABASE_PATH"]
    stats = get_dashboard_stats(db_path)
    system_status = AIDetectionPipeline.get_system_readiness()
    system_status["embedding"] = ImageEmbeddingService.get_status()
    today = datetime.now(timezone.utc).date()
    satellite_defaults = {
        "pilot_location": Config.SATELLITE_PILOT_LOCATION,
        "collection": Config.COPERNICUS_COLLECTION,
        "bbox": list(Config.SATELLITE_DEFAULT_BBOX),
        "start_date": (today - timedelta(days=30)).isoformat(),
        "end_date": today.isoformat(),
        "max_cloud_cover": int(Config.SATELLITE_DEFAULT_CLOUD_COVER),
        "limit": Config.SATELLITE_DEFAULT_LIMIT,
    }
    return render_template(
        "index.html",
        initial_stats=stats,
        system_status=system_status,
        satellite_defaults=satellite_defaults,
        max_upload_mb=current_app.config["MAX_IMAGE_SIZE_BYTES"] // (1024 * 1024),
    )
