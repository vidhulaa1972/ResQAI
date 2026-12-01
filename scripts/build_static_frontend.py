"""Build the standalone static frontend export in dist/ for Netlify."""

from __future__ import annotations

import re
import shutil
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = BASE_DIR / "app" / "templates" / "index.html"
STATIC_SRC = BASE_DIR / "app" / "static"
DIST_DIR = BASE_DIR / "dist"


STATIC_REPLACEMENTS: list[tuple[str, str]] = [
    ("{{ url_for('static', filename='img/resqai-mark.svg') }}", "/static/img/resqai-mark.svg"),
    ("{{ url_for('static', filename='css/styles.css') }}", "/static/css/styles.css"),
    ("{{ url_for('static', filename='js/map.js') }}", "/static/js/map.js"),
    ("{{ url_for('static', filename='js/app.js') }}", "/static/js/app.js"),
    ("{{ initial_stats.total_uploads }}", "0"),
    ("{{ initial_stats.drone_uploads }}", "0"),
    ("{{ initial_stats.satellite_uploads }}", "0"),
    ("{{ initial_stats.georeferenced_uploads }}", "0"),
    ("{{ initial_stats.roads_assessed }}", "0"),
    ("{{ initial_stats.verified_blockages }}", "0"),
    ('{{ initial_stats.status_counts["PASSABLE"] }}', "0"),
    ('{{ initial_stats.status_counts["PARTIALLY BLOCKED"] }}', "0"),
    ('{{ initial_stats.status_counts["BLOCKED"] }}', "0"),
    ('{{ initial_stats.status_counts["NEEDS VERIFICATION"] }}', "0"),
    ("{{ max_upload_mb }}", "25"),
    ("{{ system_status.embedding.model_name }}", "open-source-clip-vit-b32 (local)"),
    ("{{ satellite_defaults.pilot_location | upper }}", "CHENNAI, TAMIL NADU, INDIA"),
    ("{{ satellite_defaults.collection }}", "sentinel-2-l2a"),
    ("{{ satellite_defaults.bbox | join(', ') }}", "80.05, 12.85, 80.35, 13.25"),
    ("{{ satellite_defaults.start_date }}", ""),
    ("{{ satellite_defaults.end_date }}", ""),
    ("{{ system_status.models.drone.display_name }}", "Drone UAV Close-Range Detector"),
    ("{{ system_status.models.drone.architecture }}", "Loading from backend..."),
    ("{{ system_status.models.drone.input_size }}", "1280"),
    ("{{ system_status.models.drone.target_classes | join(', ') }}", "Loading from backend..."),
    ("{{ system_status.models.drone.weights_path }}", "models_weights/drone_obstruction_yolo.pt"),
    ("{{ system_status.models.satellite.display_name }}", "Satellite Overhead Corridor Detector"),
    ("{{ system_status.models.satellite.architecture }}", "Loading from backend..."),
    ("{{ system_status.models.satellite.input_size }}", "1024"),
    ("{{ system_status.models.satellite.target_classes | join(', ') }}", "Loading from backend..."),
    ("{{ system_status.models.satellite.weights_path }}", "models_weights/satellite_corridor_yolo.pt"),
]


def build_static_frontend(dist_dir: Path = DIST_DIR) -> Path:
    """Export static HTML and assets into dist/ without any Jinja placeholders."""
    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    dist_dir.mkdir(parents=True, exist_ok=True)

    html = TEMPLATE_PATH.read_text(encoding="utf-8")
    for pattern, replacement in STATIC_REPLACEMENTS:
        html = html.replace(pattern, replacement)

    leftover = re.findall(r"\{\{.*?\}\}|\{%.*?%\}", html)
    if leftover:
        raise RuntimeError(f"Unresolved Jinja expressions remain in static export: {leftover}")

    (dist_dir / "index.html").write_text(html, encoding="utf-8")
    shutil.copytree(STATIC_SRC, dist_dir / "static")
    return dist_dir


if __name__ == "__main__":
    out = build_static_frontend()
    print(f"Exported static frontend to {out}")
