"""SQLite database initialization and data access helpers for ResQAI."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type TEXT NOT NULL CHECK (source_type IN ('drone', 'satellite')),
    image_title TEXT,
    disaster_type TEXT,
    observed_at TEXT,
    original_filename TEXT NOT NULL,
    stored_filename TEXT NOT NULL UNIQUE,
    stored_rel_path TEXT NOT NULL,
    preview_rel_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    image_format TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    exif_metadata_json TEXT,
    latitude REAL,
    longitude REAL,
    coord_source TEXT CHECK (coord_source IN ('exif', 'user') OR coord_source IS NULL),
    location_label TEXT,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS road_assessments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    upload_id INTEGER NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (
        status IN ('PASSABLE', 'PARTIALLY BLOCKED', 'BLOCKED', 'NEEDS VERIFICATION')
    ),
    confidence REAL,
    image_source TEXT NOT NULL CHECK (image_source IN ('drone', 'satellite')),
    ai_configured INTEGER NOT NULL DEFAULT 0,
    obstruction_category TEXT,
    assessment_details TEXT NOT NULL,
    requires_human_review INTEGER NOT NULL DEFAULT 1,
    human_verified INTEGER NOT NULL DEFAULT 0,
    verified_by TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (upload_id) REFERENCES uploads(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    upload_id INTEGER NOT NULL,
    label TEXT NOT NULL,
    confidence REAL NOT NULL,
    bbox_json TEXT NOT NULL,
    obstruction_category TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (upload_id) REFERENCES uploads(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS road_segments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    segment_name TEXT NOT NULL,
    start_lat REAL NOT NULL,
    start_lng REAL NOT NULL,
    end_lat REAL NOT NULL,
    end_lng REAL NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('PASSABLE', 'PARTIALLY BLOCKED', 'BLOCKED', 'NEEDS VERIFICATION')
    ),
    source_upload_id INTEGER,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (source_upload_id) REFERENCES uploads(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS satellite_products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stac_item_id TEXT NOT NULL UNIQUE,
    product_name TEXT NOT NULL,
    platform TEXT,
    acquisition_date TEXT,
    cloud_cover REAL,
    collection TEXT NOT NULL,
    geometry_json TEXT,
    bbox_json TEXT,
    assets_json TEXT,
    thumbnail_url TEXT,
    metadata_url TEXT,
    raw_properties_json TEXT,
    retrieved_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_uploads_source_created
    ON uploads (source_type, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_assessments_status
    ON road_assessments (status);

CREATE INDEX IF NOT EXISTS idx_satellite_acquisition
    ON satellite_products (acquisition_date DESC);
"""


def get_db_connection(db_path: Path) -> sqlite3.Connection:
    """Open a SQLite connection with Row factory and foreign keys enabled."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db(db_path: Path) -> None:
    """Create database tables, indexes, and lightweight migrations if needed."""
    conn = get_db_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        _ensure_column(conn, "uploads", "image_title", "TEXT")
        _ensure_column(conn, "uploads", "disaster_type", "TEXT")
        _ensure_column(conn, "uploads", "observed_at", "TEXT")
        _ensure_column(conn, "road_assessments", "obstruction_category", "TEXT")
        _ensure_column(conn, "road_assessments", "human_verified", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "road_assessments", "verified_by", "TEXT")
        conn.commit()
    finally:
        conn.close()


def _row_to_upload_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    raw_exif = data.pop("exif_metadata_json", None)
    data["exif_metadata"] = json.loads(raw_exif) if raw_exif else {}
    data["has_coordinates"] = (
        data.get("latitude") is not None and data.get("longitude") is not None
    )
    data["ai_configured"] = bool(data.get("ai_configured", 0))
    data["requires_human_review"] = bool(data.get("requires_human_review", 1))
    data["human_verified"] = bool(data.get("human_verified", 0))
    return data


def create_upload_record(db_path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Insert an upload record and its initial Phase 3 assessment record."""
    conn = get_db_connection(db_path)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO uploads (
                source_type,
                image_title,
                disaster_type,
                observed_at,
                original_filename,
                stored_filename,
                stored_rel_path,
                preview_rel_path,
                mime_type,
                image_format,
                file_size_bytes,
                width,
                height,
                sha256,
                exif_metadata_json,
                latitude,
                longitude,
                coord_source,
                location_label,
                notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload["source_type"],
                payload.get("image_title"),
                payload.get("disaster_type"),
                payload.get("observed_at"),
                payload["original_filename"],
                payload["stored_filename"],
                payload["stored_rel_path"],
                payload["preview_rel_path"],
                payload["mime_type"],
                payload["image_format"],
                payload["file_size_bytes"],
                payload["width"],
                payload["height"],
                payload["sha256"],
                json.dumps(payload.get("exif_metadata") or {}),
                payload.get("latitude"),
                payload.get("longitude"),
                payload.get("coord_source"),
                payload.get("location_label"),
                payload.get("notes"),
            ),
        )
        upload_id = cur.lastrowid

        cur.execute(
            """
            INSERT INTO road_assessments (
                upload_id,
                status,
                confidence,
                image_source,
                ai_configured,
                obstruction_category,
                assessment_details,
                requires_human_review,
                human_verified
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                upload_id,
                payload.get("assessment_status", "NEEDS VERIFICATION"),
                payload.get("assessment_confidence"),
                payload["source_type"],
                1 if payload.get("ai_configured") else 0,
                payload.get("obstruction_category"),
                payload.get(
                    "assessment_details",
                    "Image ingested and validated. AI road blockage detection is not yet configured.",
                ),
                1,
                0,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    record = get_upload_by_id(db_path, upload_id)
    assert record is not None
    return record


def get_upload_by_id(db_path: Path, upload_id: int) -> dict[str, Any] | None:
    """Fetch a single upload record joined with its road assessment."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT
                u.*,
                ra.status AS assessment_status,
                ra.confidence AS assessment_confidence,
                ra.ai_configured AS ai_configured,
                ra.obstruction_category AS obstruction_category,
                ra.assessment_details AS assessment_details,
                ra.requires_human_review AS requires_human_review,
                ra.human_verified AS human_verified,
                ra.verified_by AS verified_by,
                ra.updated_at AS assessment_updated_at
            FROM uploads u
            LEFT JOIN road_assessments ra ON ra.upload_id = u.id
            WHERE u.id = ?
            """,
            (upload_id,),
        ).fetchone()
        return _row_to_upload_dict(row) if row else None
    finally:
        conn.close()


def list_uploads(
    db_path: Path,
    source_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """List upload history ordered newest first, optionally filtered by source."""
    conn = get_db_connection(db_path)
    try:
        query = """
            SELECT
                u.*,
                ra.status AS assessment_status,
                ra.confidence AS assessment_confidence,
                ra.ai_configured AS ai_configured,
                ra.obstruction_category AS obstruction_category,
                ra.assessment_details AS assessment_details,
                ra.requires_human_review AS requires_human_review,
                ra.human_verified AS human_verified,
                ra.verified_by AS verified_by,
                ra.updated_at AS assessment_updated_at
            FROM uploads u
            LEFT JOIN road_assessments ra ON ra.upload_id = u.id
        """
        params: list[Any] = []
        if source_type in ("drone", "satellite"):
            query += " WHERE u.source_type = ?"
            params.append(source_type)

        query += " ORDER BY u.id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        rows = conn.execute(query, params).fetchall()
        return [_row_to_upload_dict(r) for r in rows]
    finally:
        conn.close()


def list_georeferenced_uploads(db_path: Path) -> list[dict[str, Any]]:
    """Return uploads that have verified EXIF or user-provided coordinates."""
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                u.*,
                ra.status AS assessment_status,
                ra.confidence AS assessment_confidence,
                ra.ai_configured AS ai_configured,
                ra.obstruction_category AS obstruction_category,
                ra.assessment_details AS assessment_details,
                ra.requires_human_review AS requires_human_review,
                ra.human_verified AS human_verified,
                ra.verified_by AS verified_by
            FROM uploads u
            LEFT JOIN road_assessments ra ON ra.upload_id = u.id
            WHERE u.latitude IS NOT NULL AND u.longitude IS NOT NULL
            ORDER BY u.id DESC
            """
        ).fetchall()
        return [_row_to_upload_dict(r) for r in rows]
    finally:
        conn.close()


def update_upload_georeference(
    db_path: Path,
    upload_id: int,
    latitude: float,
    longitude: float,
    location_label: str | None = None,
) -> dict[str, Any] | None:
    """Attach user-supplied georeference coordinates to an upload."""
    conn = get_db_connection(db_path)
    try:
        cur = conn.execute(
            """
            UPDATE uploads
            SET latitude = ?,
                longitude = ?,
                coord_source = 'user',
                location_label = COALESCE(?, location_label)
            WHERE id = ?
            """,
            (latitude, longitude, location_label, upload_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
    finally:
        conn.close()
    return get_upload_by_id(db_path, upload_id)


def update_human_assessment(
    db_path: Path,
    upload_id: int,
    status: str,
    obstruction_category: str | None,
    assessment_details: str,
    verified_by: str | None = None,
) -> dict[str, Any] | None:
    """Record a human-verified road assessment cleanly separated from AI detections."""
    conn = get_db_connection(db_path)
    try:
        cur = conn.execute(
            """
            UPDATE road_assessments
            SET status = ?,
                obstruction_category = ?,
                assessment_details = ?,
                human_verified = 1,
                requires_human_review = CASE WHEN ? = 'NEEDS VERIFICATION' THEN 1 ELSE 0 END,
                verified_by = ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
            WHERE upload_id = ?
            """,
            (
                status,
                obstruction_category,
                assessment_details,
                status,
                verified_by or "Field Operator",
                upload_id,
            ),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
    finally:
        conn.close()
    return get_upload_by_id(db_path, upload_id)


def delete_upload_record(db_path: Path, upload_id: int) -> dict[str, Any] | None:
    """Delete an upload record and return its previous metadata for file cleanup."""
    existing = get_upload_by_id(db_path, upload_id)
    if not existing:
        return None
    conn = get_db_connection(db_path)
    try:
        conn.execute("DELETE FROM uploads WHERE id = ?", (upload_id,))
        conn.commit()
    finally:
        conn.close()
    return existing


def get_dashboard_stats(db_path: Path) -> dict[str, Any]:
    """Return live aggregate counts from SQLite (never fabricated)."""
    conn = get_db_connection(db_path)
    try:
        counts = conn.execute(
            """
            SELECT
                COUNT(*) AS total_uploads,
                COALESCE(SUM(CASE WHEN source_type = 'drone' THEN 1 ELSE 0 END), 0) AS drone_uploads,
                COALESCE(SUM(CASE WHEN source_type = 'satellite' THEN 1 ELSE 0 END), 0) AS satellite_uploads,
                COALESCE(SUM(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL THEN 1 ELSE 0 END), 0) AS georeferenced_uploads,
                COALESCE(SUM(file_size_bytes), 0) AS total_bytes
            FROM uploads
            """
        ).fetchone()

        status_rows = conn.execute(
            """
            SELECT status, COUNT(*) AS cnt
            FROM road_assessments
            GROUP BY status
            """
        ).fetchall()

        status_counts = {
            "PASSABLE": 0,
            "PARTIALLY BLOCKED": 0,
            "BLOCKED": 0,
            "NEEDS VERIFICATION": 0,
        }
        for row in status_rows:
            status_counts[row["status"]] = row["cnt"]

        roads_assessed = (
            status_counts["PASSABLE"]
            + status_counts["PARTIALLY BLOCKED"]
            + status_counts["BLOCKED"]
        )
        verified_blockages = status_counts["BLOCKED"]

        return {
            "total_uploads": counts["total_uploads"],
            "drone_uploads": counts["drone_uploads"],
            "satellite_uploads": counts["satellite_uploads"],
            "georeferenced_uploads": counts["georeferenced_uploads"],
            "roads_assessed": roads_assessed,
            "verified_blockages": verified_blockages,
            "total_bytes": counts["total_bytes"],
            "status_counts": status_counts,
        }
    finally:
        conn.close()


def _row_to_satellite_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["geometry"] = json.loads(data.pop("geometry_json") or "null")
    data["bbox"] = json.loads(data.pop("bbox_json") or "[]")
    data["assets"] = json.loads(data.pop("assets_json") or "{}")
    data["properties"] = json.loads(data.pop("raw_properties_json") or "{}")
    data["item_id"] = data["stac_item_id"]
    data["product_title"] = data["product_name"]
    data["acquisition_datetime"] = data["acquisition_date"]
    data["asset_count"] = len(data["assets"])
    data["preview_assets"] = [
        k
        for k, v in data["assets"].items()
        if any(r in ("thumbnail", "overview", "visual") for r in (v.get("roles") or []))
        or k.lower() in ("thumbnail", "overview", "tci_10m", "tci_20m", "tci_60m")
    ]
    data["preview_proxy_url"] = (
        f"/api/satellite/thumbnail/{data['stac_item_id']}"
        if data.get("thumbnail_url")
        else None
    )
    data["is_cached"] = True
    return data


def upsert_satellite_products(db_path: Path, items: list[dict[str, Any]]) -> int:
    """Persist real Copernicus STAC items in SQLite, preserving original acquisition date."""
    if not items:
        return 0
    conn = get_db_connection(db_path)
    try:
        for item in items:
            retrieved_ts = item.get("retrieved_at")
            conn.execute(
                """
                INSERT INTO satellite_products (
                    stac_item_id,
                    product_name,
                    platform,
                    acquisition_date,
                    cloud_cover,
                    collection,
                    geometry_json,
                    bbox_json,
                    assets_json,
                    thumbnail_url,
                    metadata_url,
                    raw_properties_json,
                    retrieved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE(?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now')))
                ON CONFLICT(stac_item_id) DO UPDATE SET
                    product_name = excluded.product_name,
                    platform = excluded.platform,
                    acquisition_date = COALESCE(satellite_products.acquisition_date, excluded.acquisition_date),
                    cloud_cover = excluded.cloud_cover,
                    collection = excluded.collection,
                    geometry_json = excluded.geometry_json,
                    bbox_json = excluded.bbox_json,
                    assets_json = excluded.assets_json,
                    thumbnail_url = excluded.thumbnail_url,
                    metadata_url = excluded.metadata_url,
                    raw_properties_json = excluded.raw_properties_json,
                    retrieved_at = COALESCE(?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                """,
                (
                    item["item_id"],
                    item["product_title"],
                    item.get("platform"),
                    item.get("acquisition_datetime"),
                    item.get("cloud_cover"),
                    item["collection"],
                    json.dumps(item.get("geometry")),
                    json.dumps(item.get("bbox") or []),
                    json.dumps(item.get("assets") or {}),
                    item.get("thumbnail_url"),
                    item.get("metadata_url"),
                    json.dumps(item.get("properties") or {}),
                    retrieved_ts,
                    retrieved_ts,
                ),
            )
        conn.commit()
        return len(items)
    finally:
        conn.close()


def get_satellite_product_by_id(db_path: Path, item_id: str) -> dict[str, Any] | None:
    """Fetch a stored Sentinel-2 product by STAC item ID."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM satellite_products WHERE stac_item_id = ?",
            (item_id,),
        ).fetchone()
        return _row_to_satellite_dict(row) if row else None
    finally:
        conn.close()


def list_satellite_products(db_path: Path, limit: int = 25) -> list[dict[str, Any]]:
    """List stored Sentinel-2 products ordered by most recent acquisition date."""
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM satellite_products ORDER BY acquisition_date DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_row_to_satellite_dict(r) for r in rows]
    finally:
        conn.close()
