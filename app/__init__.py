"""Flask application factory for ResQAI."""

from __future__ import annotations

import hmac
import re
from pathlib import Path
from typing import Type

from flask import Flask, jsonify, request

from app.config import Config
from app.models.database import init_db
from app.routes.api import api_bp
from app.routes.main import main_bp
from app.services.storage import ensure_storage_dirs


_NETLIFY_ORIGIN_RE = re.compile(r"^https://[a-z0-9-]+(?:--[a-z0-9-]+)?\.netlify\.app$", re.IGNORECASE)


def _is_allowed_origin(origin: str, app: Flask) -> bool:
    if not origin:
        return False
    raw = str(app.config.get("ALLOWED_ORIGINS") or "")
    configured = {o.strip().rstrip("/") for o in raw.split(",") if o.strip()}
    norm = origin.rstrip("/")
    if "*" in configured or norm in configured:
        return True
    if app.config.get("ALLOW_NETLIFY_PREVIEWS", True) and _NETLIFY_ORIGIN_RE.match(norm):
        return True
    return False


def create_app(config_class: Type[Config] = Config, overrides: dict | None = None) -> Flask:
    """Create and configure the ResQAI Flask application."""
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config.from_object(config_class)
    if overrides:
        app.config.update(overrides)

    # Ensure Path types for database and upload root
    db_path = Path(app.config["DATABASE_PATH"])
    upload_root = Path(app.config["UPLOAD_ROOT"])
    weights_dir = Path(app.config["WEIGHTS_DIR"])

    app.config["DATABASE_PATH"] = db_path
    app.config["UPLOAD_ROOT"] = upload_root
    app.config["WEIGHTS_DIR"] = weights_dir

    ensure_storage_dirs(upload_root)
    weights_dir.mkdir(parents=True, exist_ok=True)
    init_db(db_path)

    _register_security_hooks(app)
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp, url_prefix="/api")

    _register_error_handlers(app)
    return app


def _register_security_hooks(app: Flask) -> None:
    """Enforce optional proxy-secret authentication and Netlify CORS headers."""

    @app.before_request
    def verify_proxy_secret():
        if request.method == "OPTIONS":
            return None
        if not request.path.startswith("/api/"):
            return None
        # Platform liveness probes call /api/health without custom proxy headers
        if request.path == "/api/health":
            return None

        expected_secret = str(app.config.get("PROXY_SECRET") or "").strip()
        if not expected_secret:
            return None

        header_name = str(app.config.get("PROXY_SECRET_HEADER") or "X-ResQAI-Proxy-Secret")
        provided = request.headers.get(header_name, "")
        if not provided or not hmac.compare_digest(provided, expected_secret):
            return (
                jsonify(
                    {
                        "error": "Unauthorized API request: invalid or missing proxy secret.",
                        "code": "UNAUTHORIZED_PROXY",
                    }
                ),
                401,
            )
        return None

    @app.after_request
    def apply_cors_headers(response):
        origin = request.headers.get("Origin", "")
        if _is_allowed_origin(origin, app):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = (
                "Content-Type, Accept, X-ResQAI-Proxy-Secret"
            )
        return response


def _register_error_handlers(app: Flask) -> None:
    """Return user-friendly JSON errors for API requests and clean errors otherwise."""

    @app.errorhandler(413)
    def handle_file_too_large(_err):
        max_mb = app.config["MAX_IMAGE_SIZE_BYTES"] // (1024 * 1024)
        message = f"Uploaded file exceeds the {max_mb} MB maximum size limit."
        if request.path.startswith("/api/"):
            return jsonify({"error": message, "code": "FILE_TOO_LARGE"}), 413
        return message, 413

    @app.errorhandler(404)
    def handle_not_found(_err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Requested resource was not found.", "code": "NOT_FOUND"}), 404
        return "Resource not found.", 404

    @app.errorhandler(405)
    def handle_method_not_allowed(_err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "HTTP method not allowed for this endpoint.", "code": "METHOD_NOT_ALLOWED"}), 405
        return "Method not allowed.", 405

    @app.errorhandler(500)
    def handle_internal_error(_err):
        if request.path.startswith("/api/"):
            return jsonify(
                {
                    "error": "An unexpected server error occurred. Please try again.",
                    "code": "INTERNAL_ERROR",
                }
            ), 500
        return "An unexpected server error occurred.", 500
