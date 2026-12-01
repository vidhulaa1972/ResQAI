"""REST API endpoints for ResQAI."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from flask import Blueprint, Response, current_app, jsonify, request, send_file

from app.config import Config
from app.models.database import (
    create_upload_record,
    delete_upload_record,
    get_dashboard_stats,
    get_db_connection,
    get_satellite_product_by_id,
    get_upload_by_id,
    list_georeferenced_uploads,
    list_satellite_products,
    list_uploads,
    update_human_assessment,
    update_upload_georeference,
    upsert_satellite_products,
)
from app.services.ai_detector import AIDetectionPipeline
from app.services.embedding_service import ImageEmbeddingService
from app.services.geo_service import uploads_to_geojson
from app.services.image_validator import (
    ImageValidationError,
    parse_manual_coordinates,
    validate_uploaded_image,
)
from app.services.road_assessor import RoadStatus, assess_road_from_detections
from app.services.route_planner import EmergencyRoutePlanner
from app.services.satellite_service import CopernicusSatelliteService, SatelliteServiceError
from app.services.storage import remove_stored_files, save_uploaded_image

api_bp = Blueprint("api", __name__)


def _serialize_upload(record: dict[str, Any]) -> dict[str, Any]:
    """Attach convenience URLs and Phase 2 model config status to an upload record."""
    weights_dir = Path(current_app.config["WEIGHTS_DIR"])
    model_cfg = Config.get_model_config(record["source_type"], weights_dir=weights_dir)
    return {
        **record,
        "preview_url": f"/api/uploads/{record['id']}/preview",
        "file_url": f"/api/uploads/{record['id']}/file",
        "model_config": model_cfg.to_dict(),
    }


@api_bp.get("/health")
def health():
    """Service health endpoint."""
    return jsonify({"status": "ok", "service": "ResQAI"})


@api_bp.get("/connection-status")
def connection_status():
    """Report backend, database, storage, proxy-auth, and optional STAC connectivity."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    upload_root = Path(current_app.config["UPLOAD_ROOT"])
    weights_dir = Path(current_app.config["WEIGHTS_DIR"])

    db_ok = False
    db_error = None
    try:
        conn = get_db_connection(db_path)
        try:
            conn.execute("SELECT 1").fetchone()
            db_ok = True
        finally:
            conn.close()
    except Exception as exc:
        db_error = str(exc)

    proxy_enabled = bool(str(current_app.config.get("PROXY_SECRET") or "").strip())
    stac_status = {
        "endpoint": Config.COPERNICUS_STAC_URL,
        "collection": Config.COPERNICUS_COLLECTION,
        "checked": False,
        "connected": None,
        "message": "Not probed (pass ?check_stac=1 to verify live STAC reachability).",
    }
    if request.args.get("check_stac") == "1":
        stac_status["checked"] = True
        try:
            CopernicusSatelliteService._request_json(
                f"{Config.COPERNICUS_STAC_URL}/collections/{Config.COPERNICUS_COLLECTION}"
            )
            stac_status["connected"] = True
            stac_status["message"] = "Connected to Copernicus Data Space STAC API."
        except SatelliteServiceError as exc:
            stac_status["connected"] = False
            stac_status["message"] = exc.message

    return jsonify(
        {
            "status": "ok" if db_ok else "degraded",
            "service": "ResQAI",
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "database": {
                "connected": db_ok,
                "path": str(db_path),
                "error": db_error,
            },
            "storage": {
                "upload_root": str(upload_root),
                "upload_root_ready": upload_root.is_dir(),
                "weights_dir": str(weights_dir),
                "weights_dir_ready": weights_dir.is_dir(),
            },
            "proxy_auth": {
                "enabled": proxy_enabled,
                "header": str(current_app.config.get("PROXY_SECRET_HEADER") or "X-ResQAI-Proxy-Secret"),
            },
            "copernicus_stac": stac_status,
        }
    )


@api_bp.get("/system/status")
def system_status():
    """Return Phase 1-5 readiness, model config status, and validation limits."""
    weights_dir = Path(current_app.config["WEIGHTS_DIR"])
    readiness = AIDetectionPipeline.get_system_readiness(weights_dir=weights_dir)
    readiness["routing"] = EmergencyRoutePlanner.get_readiness()
    readiness["embedding"] = ImageEmbeddingService.get_status(weights_dir=weights_dir)
    today = datetime.now(timezone.utc).date()
    readiness["satellite_defaults"] = {
        "pilot_location": Config.SATELLITE_PILOT_LOCATION,
        "collection": Config.COPERNICUS_COLLECTION,
        "stac_host": Config.COPERNICUS_STAC_URL,
        "bbox": list(Config.SATELLITE_DEFAULT_BBOX),
        "start_date": (today - timedelta(days=30)).isoformat(),
        "end_date": today.isoformat(),
        "max_cloud_cover": int(Config.SATELLITE_DEFAULT_CLOUD_COVER),
        "limit": Config.SATELLITE_DEFAULT_LIMIT,
    }
    readiness["limits"] = {
        "max_file_size_bytes": current_app.config["MAX_IMAGE_SIZE_BYTES"],
        "max_file_size_mb": current_app.config["MAX_IMAGE_SIZE_BYTES"] // (1024 * 1024),
        "allowed_extensions": list(current_app.config["ALLOWED_EXTENSIONS"]),
        "allowed_sources": list(current_app.config["ALLOWED_SOURCES"]),
        "min_dimensions": [
            current_app.config["MIN_IMAGE_WIDTH"],
            current_app.config["MIN_IMAGE_HEIGHT"],
        ],
        "max_dimensions": [
            current_app.config["MAX_IMAGE_WIDTH"],
            current_app.config["MAX_IMAGE_HEIGHT"],
        ],
    }
    return jsonify(readiness)


@api_bp.get("/stats")
def stats():
    """Return live dashboard counts from SQLite."""
    db_path = current_app.config["DATABASE_PATH"]
    return jsonify(get_dashboard_stats(db_path))


@api_bp.get("/uploads")
def get_uploads():
    """List upload history with optional source filter."""
    source_filter = request.args.get("source")
    if source_filter and source_filter not in Config.ALLOWED_SOURCES:
        return (
            jsonify(
                {
                    "error": "Invalid source filter. Use 'drone' or 'satellite'.",
                    "code": "INVALID_FILTER",
                }
            ),
            400,
        )

    try:
        limit = max(1, min(int(request.args.get("limit", 50)), 200))
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        return jsonify({"error": "Invalid pagination parameters.", "code": "INVALID_PARAMS"}), 400

    db_path = current_app.config["DATABASE_PATH"]
    rows = list_uploads(db_path, source_type=source_filter, limit=limit, offset=offset)
    return jsonify({"items": [_serialize_upload(r) for r in rows], "count": len(rows)})


@api_bp.post("/uploads")
def upload_image():
    """Validate, store, and catalog a drone or satellite image."""
    if "image" not in request.files:
        return (
            jsonify(
                {
                    "error": "No image file provided. Select a file to upload.",
                    "code": "MISSING_FILE",
                }
            ),
            400,
        )

    uploaded_file = request.files["image"]
    if not uploaded_file or not uploaded_file.filename:
        return (
            jsonify(
                {
                    "error": "No image selected. Please choose a JPG, PNG, WEBP, or TIFF file.",
                    "code": "EMPTY_FILENAME",
                }
            ),
            400,
        )

    source_type = (request.form.get("source_type") or "").strip().lower()
    image_title = (request.form.get("image_title") or "").strip()[:140] or None
    disaster_type = (request.form.get("disaster_type") or "").strip()[:80] or None
    observed_at = (request.form.get("observed_at") or "").strip()[:40] or None
    location_label = (request.form.get("location_label") or "").strip()[:120] or None
    notes = (request.form.get("notes") or "").strip()[:500] or None
    manual_lat = request.form.get("latitude")
    manual_lng = request.form.get("longitude")

    file_bytes = uploaded_file.read()

    try:
        validated = validate_uploaded_image(
            file_bytes=file_bytes,
            filename=uploaded_file.filename,
            source_type=source_type,
            manual_lat=manual_lat,
            manual_lng=manual_lng,
        )
    except ImageValidationError as exc:
        return jsonify({"error": exc.message, "code": exc.code}), exc.status_code

    upload_root = Path(current_app.config["UPLOAD_ROOT"])
    stored = save_uploaded_image(
        upload_root=upload_root,
        source_type=validated.source_type,
        original_filename=validated.original_filename,
        file_bytes=file_bytes,
        image_format=validated.image_format,
    )

    # Run Phase 2 readiness check cleanly (returns not_configured when weights missing)
    ai_result = AIDetectionPipeline.analyze(
        upload_root / stored.stored_rel_path,
        validated.source_type,
    )
    assessment = assess_road_from_detections(ai_result)

    db_path = Path(current_app.config["DATABASE_PATH"])
    record = create_upload_record(
        db_path,
        {
            "source_type": validated.source_type,
            "image_title": image_title,
            "disaster_type": disaster_type,
            "observed_at": observed_at,
            "original_filename": validated.original_filename,
            "stored_filename": stored.stored_filename,
            "stored_rel_path": stored.stored_rel_path,
            "preview_rel_path": stored.preview_rel_path,
            "mime_type": validated.mime_type,
            "image_format": validated.image_format,
            "file_size_bytes": validated.file_size_bytes,
            "width": validated.width,
            "height": validated.height,
            "sha256": validated.sha256,
            "exif_metadata": validated.exif_metadata,
            "latitude": validated.latitude,
            "longitude": validated.longitude,
            "coord_source": validated.coord_source,
            "location_label": location_label,
            "notes": notes,
            "assessment_status": assessment.status,
            "assessment_confidence": assessment.confidence,
            "ai_configured": assessment.ai_configured,
            "assessment_details": assessment.assessment_details,
        },
    )

    return (
        jsonify(
            {
                "message": "Image validated and stored successfully.",
                "upload": _serialize_upload(record),
                "ai_analysis": ai_result.to_dict(),
            }
        ),
        201,
    )


@api_bp.get("/uploads/<int:upload_id>")
def get_upload_detail(upload_id: int):
    """Fetch metadata and AI/assessment status for a single upload."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    record = get_upload_by_id(db_path, upload_id)
    if not record:
        return jsonify({"error": "Upload record not found.", "code": "NOT_FOUND"}), 404

    upload_root = Path(current_app.config["UPLOAD_ROOT"])
    ai_result = AIDetectionPipeline.analyze(
        upload_root / record["stored_rel_path"],
        record["source_type"],
    )
    return jsonify(
        {
            "upload": _serialize_upload(record),
            "ai_analysis": ai_result.to_dict(),
        }
    )


@api_bp.post("/uploads/<int:upload_id>/georeference")
def georeference_upload(upload_id: int):
    """Attach user-provided latitude/longitude to an upload lacking GPS EXIF."""
    payload = request.get_json(silent=True) or {}
    try:
        lat, lng = parse_manual_coordinates(
            payload.get("latitude"),
            payload.get("longitude"),
        )
    except ImageValidationError as exc:
        return jsonify({"error": exc.message, "code": exc.code}), exc.status_code

    if lat is None or lng is None:
        return (
            jsonify(
                {
                    "error": "Both latitude and longitude are required.",
                    "code": "MISSING_COORDINATES",
                }
            ),
            400,
        )

    location_label = (payload.get("location_label") or "").strip()[:120] or None
    db_path = Path(current_app.config["DATABASE_PATH"])
    updated = update_upload_georeference(db_path, upload_id, lat, lng, location_label)
    if not updated:
        return jsonify({"error": "Upload record not found.", "code": "NOT_FOUND"}), 404

    return jsonify(
        {
            "message": "Georeference coordinates saved.",
            "upload": _serialize_upload(updated),
        }
    )


@api_bp.post("/uploads/<int:upload_id>/analyze")
def analyze_upload(upload_id: int):
    """Trigger Phase 2 AI road blockage analysis for a stored image."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    record = get_upload_by_id(db_path, upload_id)
    if not record:
        return jsonify({"error": "Upload record not found.", "code": "NOT_FOUND"}), 404

    upload_root = Path(current_app.config["UPLOAD_ROOT"])
    result = AIDetectionPipeline.analyze(
        upload_root / record["stored_rel_path"],
        record["source_type"],
    )
    if not result.configured:
        return jsonify(result.to_dict()), 503
    return jsonify(result.to_dict())


@api_bp.post("/uploads/<int:upload_id>/verify")
def verify_upload_assessment(upload_id: int):
    """Record a human-verified road condition assessment separate from AI detections."""
    payload = request.get_json(silent=True) or {}
    status = (payload.get("status") or "").strip().upper()
    valid_statuses = {s.value for s in RoadStatus}
    if status not in valid_statuses:
        return (
            jsonify(
                {
                    "error": f"Invalid road status. Choose one of: {', '.join(sorted(valid_statuses))}.",
                    "code": "INVALID_STATUS",
                }
            ),
            400,
        )

    obstruction_category = (payload.get("obstruction_category") or "").strip()[:100] or None
    assessment_details = (payload.get("assessment_details") or "").strip()[:500]
    if not assessment_details:
        assessment_details = f"Human-verified road status recorded as {status}."
    verified_by = (payload.get("verified_by") or "").strip()[:80] or "Field Operator"

    db_path = Path(current_app.config["DATABASE_PATH"])
    updated = update_human_assessment(
        db_path,
        upload_id=upload_id,
        status=status,
        obstruction_category=obstruction_category,
        assessment_details=assessment_details,
        verified_by=verified_by,
    )
    if not updated:
        return jsonify({"error": "Upload record not found.", "code": "NOT_FOUND"}), 404

    return jsonify({"message": "Human verification recorded.", "upload": _serialize_upload(updated)})


@api_bp.get("/embeddings/status")
def embeddings_status():
    """Return status of locally hosted open-source image embedding model."""
    return jsonify(ImageEmbeddingService.get_status())


@api_bp.post("/uploads/<int:upload_id>/similarity")
def query_upload_similarity(upload_id: int):
    """Query visual similarity against reference disaster imagery."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    record = get_upload_by_id(db_path, upload_id)
    if not record:
        return jsonify({"error": "Upload record not found.", "code": "NOT_FOUND"}), 404

    upload_root = Path(current_app.config["UPLOAD_ROOT"])
    result = ImageEmbeddingService.query_similar(upload_root / record["stored_rel_path"])
    status_code = 200 if result.get("configured") else 503
    return jsonify(result), status_code


@api_bp.delete("/uploads/<int:upload_id>")
def delete_upload(upload_id: int):
    """Remove an upload record and its stored files."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    deleted = delete_upload_record(db_path, upload_id)
    if not deleted:
        return jsonify({"error": "Upload record not found.", "code": "NOT_FOUND"}), 404

    upload_root = Path(current_app.config["UPLOAD_ROOT"])
    remove_stored_files(
        upload_root,
        deleted["stored_rel_path"],
        deleted.get("preview_rel_path"),
    )
    return jsonify({"message": "Upload deleted.", "deleted_id": upload_id})


def _serve_upload_path(upload_id: int, field_name: str):
    db_path = Path(current_app.config["DATABASE_PATH"])
    record = get_upload_by_id(db_path, upload_id)
    if not record:
        return jsonify({"error": "Upload record not found.", "code": "NOT_FOUND"}), 404

    upload_root = Path(current_app.config["UPLOAD_ROOT"]).resolve()
    target = (upload_root / record[field_name]).resolve()
    if upload_root not in target.parents or not target.is_file():
        return jsonify({"error": "Stored image file is missing on disk.", "code": "FILE_MISSING"}), 404

    mimetype = "image/png" if field_name == "preview_rel_path" and target.suffix.lower() == ".png" else record["mime_type"]
    return send_file(target, mimetype=mimetype)


@api_bp.get("/uploads/<int:upload_id>/preview")
def get_upload_preview(upload_id: int):
    """Serve the browser-compatible preview image."""
    return _serve_upload_path(upload_id, "preview_rel_path")


@api_bp.get("/uploads/<int:upload_id>/file")
def get_upload_file(upload_id: int):
    """Serve the original validated uploaded image."""
    return _serve_upload_path(upload_id, "stored_rel_path")


@api_bp.get("/map/features")
def get_map_features():
    """Phase 4 endpoint: return GeoJSON of uploads with verified/user coordinates."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    records = list_georeferenced_uploads(db_path)
    return jsonify(uploads_to_geojson(records))


@api_bp.get("/routes/status")
def routes_status():
    """Phase 5 endpoint: return NetworkX route planning readiness."""
    return jsonify(EmergencyRoutePlanner.get_readiness())


@api_bp.post("/routes/plan")
def plan_emergency_route():
    """Phase 5 endpoint: plan a route avoiding verified blocked road segments."""
    payload = request.get_json(silent=True) or {}
    origin = payload.get("origin_node")
    destination = payload.get("destination_node")
    segments = payload.get("segments")
    if not origin or not destination:
        return (
            jsonify(
                {
                    "ready": False,
                    "error": "origin_node and destination_node are required.",
                }
            ),
            400,
        )
    result = EmergencyRoutePlanner.plan_route(origin, destination, segments)
    status_code = 200 if result.get("ready") else 503
    return jsonify(result), status_code


@api_bp.route("/satellite/search", methods=["GET", "POST"])
def search_satellite_imagery():
    """Search real Sentinel-2 L2A products via fresh Copernicus Data Space STAC POST."""
    payload = request.get_json(silent=True) or {} if request.method == "POST" else {}
    start_date = payload.get("start_date") if request.method == "POST" else request.args.get("start_date")
    end_date = payload.get("end_date") if request.method == "POST" else request.args.get("end_date")
    max_cloud_cover = payload.get("max_cloud_cover") if request.method == "POST" else request.args.get("max_cloud_cover")
    limit = payload.get("limit") if request.method == "POST" else request.args.get("limit")
    bbox_raw = payload.get("bbox") if request.method == "POST" else request.args.get("bbox")

    try:
        result = CopernicusSatelliteService.search_sentinel2(
            start_date=start_date,
            end_date=end_date,
            max_cloud_cover=max_cloud_cover,
            limit=limit,
            bbox_raw=bbox_raw,
        )
    except SatelliteServiceError as exc:
        resp = jsonify(
            {
                "error": exc.message,
                "code": exc.code,
                "connection_status": "Connection Failed",
                "search_status": "API Error",
                "result_origin": "error",
                "is_cached": False,
            }
        )
        resp.headers["Cache-Control"] = "no-store"
        return resp, exc.status_code

    db_path = Path(current_app.config["DATABASE_PATH"])
    stored_count = upsert_satellite_products(db_path, result["items"])
    result["stored_in_db"] = stored_count
    resp = jsonify(result)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@api_bp.get("/satellite/item/<path:item_id>")
def get_satellite_item(item_id: str):
    """Return live STAC metadata for a selected Sentinel-2 product (no silent cache substitution)."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    try:
        item = CopernicusSatelliteService.get_item_metadata(item_id)
        upsert_satellite_products(db_path, [item])
        resp = jsonify({"item": item, "source": "copernicus_stac", "is_cached": False})
        resp.headers["Cache-Control"] = "no-store"
        return resp
    except SatelliteServiceError as exc:
        return jsonify({"error": exc.message, "code": exc.code, "is_cached": False}), exc.status_code


@api_bp.get("/satellite/saved")
def get_saved_satellite_items():
    """Return previously retrieved Sentinel-2 products persisted in SQLite (clearly labeled cached)."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    items = list_satellite_products(db_path)
    resp = jsonify(
        {
            "items": items,
            "count": len(items),
            "result_origin": "sqlite_cache",
            "is_cached": True,
            "search_status": "Cached Results",
            "source": "SQLite Local Cache (Previously Retrieved from Copernicus STAC)",
            "message": (
                f"Cached Results: Loaded {len(items)} previously retrieved Sentinel-2 product(s) from SQLite."
                if items
                else "Cached Results: No previously retrieved Sentinel-2 products stored in SQLite."
            ),
        }
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


@api_bp.get("/satellite/thumbnail/<path:item_id>")
def get_satellite_thumbnail(item_id: str):
    """Proxy the real STAC thumbnail asset with an explicit image Content-Type."""
    db_path = Path(current_app.config["DATABASE_PATH"])
    record = get_satellite_product_by_id(db_path, item_id)
    thumb_url = record.get("thumbnail_url") if record else None

    if not thumb_url:
        try:
            item = CopernicusSatelliteService.get_item_metadata(item_id)
            upsert_satellite_products(db_path, [item])
            thumb_url = item.get("thumbnail_url")
        except SatelliteServiceError as exc:
            return jsonify({"error": exc.message, "code": exc.code}), exc.status_code

    if not thumb_url:
        return jsonify({"error": "No thumbnail asset available for this product.", "code": "NO_THUMBNAIL"}), 404

    try:
        content, mimetype = CopernicusSatelliteService.fetch_thumbnail_bytes(thumb_url)
    except SatelliteServiceError as exc:
        return jsonify({"error": exc.message, "code": exc.code}), exc.status_code

    return Response(content, mimetype=mimetype, headers={"Cache-Control": "public, max-age=3600"})
