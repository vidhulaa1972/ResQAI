"""Flask application factory for ResQAI."""

from __future__ import annotations

from pathlib import Path
from typing import Type

from flask import Flask, jsonify, request

from app.config import Config
from app.models.database import init_db
from app.routes.api import api_bp
from app.routes.main import main_bp
from app.services.storage import ensure_storage_dirs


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

    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp, url_prefix="/api")

    _register_error_handlers(app)
    return app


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
