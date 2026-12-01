"""Phase 4 Architecture: Georeferencing and GeoJSON mapping helpers."""

from __future__ import annotations

from typing import Any


def uploads_to_geojson(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Convert georeferenced upload records into a GeoJSON FeatureCollection.

    Strictly skips any record without verified EXIF or user-provided coordinates.
    """
    features: list[dict[str, Any]] = []
    for rec in records:
        lat = rec.get("latitude")
        lng = rec.get("longitude")
        if lat is None or lng is None:
            continue

        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [lng, lat],
                },
                "properties": {
                    "upload_id": rec["id"],
                    "source_type": rec["source_type"],
                    "image_title": rec.get("image_title"),
                    "disaster_type": rec.get("disaster_type"),
                    "observed_at": rec.get("observed_at"),
                    "original_filename": rec["original_filename"],
                    "location_label": rec.get("location_label"),
                    "coord_source": rec.get("coord_source"),
                    "assessment_status": rec.get("assessment_status") or "NEEDS VERIFICATION",
                    "assessment_confidence": rec.get("assessment_confidence"),
                    "obstruction_category": rec.get("obstruction_category"),
                    "ai_configured": bool(rec.get("ai_configured")),
                    "human_verified": bool(rec.get("human_verified")),
                    "assessment_details": rec.get("assessment_details"),
                    "created_at": rec.get("created_at"),
                },
            }
        )

    return {
        "type": "FeatureCollection",
        "features": features,
    }
