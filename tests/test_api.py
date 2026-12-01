"""Integration tests for ResQAI Flask API and storage workflow."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from app import create_app
from app.config import TestConfig


def _image_stream(fmt: str = "PNG", size: tuple[int, int] = (240, 180)) -> io.BytesIO:
    buf = io.BytesIO()
    Image.new("RGB", size, color=(15, 90, 120)).save(buf, format=fmt)
    buf.seek(0)
    return buf


@pytest.fixture()
def client(tmp_path: Path):
    app = create_app(
        TestConfig,
        overrides={
            "DATABASE_PATH": tmp_path / "test.db",
            "UPLOAD_ROOT": tmp_path / "uploads",
            "WEIGHTS_DIR": tmp_path / "weights",
        },
    )
    with app.test_client() as test_client:
        yield test_client, app


def test_landing_page_and_health(client):
    test_client, _ = client
    res = test_client.get("/")
    assert res.status_code == 200
    assert b"ResQAI" in res.data

    health = test_client.get("/api/health")
    assert health.status_code == 200
    assert health.get_json()["status"] == "ok"


def test_system_status_reports_unconfigured_ai(client):
    test_client, _ = client
    res = test_client.get("/api/system/status")
    assert res.status_code == 200
    data = res.get_json()
    assert data["ai_ready"] is False
    assert data["models"]["drone"]["weights_available"] is False
    assert data["models"]["satellite"]["weights_available"] is False


def test_upload_drone_and_satellite_and_filter_history(client):
    test_client, app = client

    res1 = test_client.post(
        "/api/uploads",
        data={
            "source_type": "drone",
            "location_label": "Bridge Sector A",
            "image": (_image_stream("JPEG"), "bridge_drone.jpg"),
        },
        content_type="multipart/form-data",
    )
    assert res1.status_code == 201
    p1 = res1.get_json()
    assert p1["upload"]["source_type"] == "drone"
    assert p1["upload"]["assessment_status"] == "NEEDS VERIFICATION"
    assert p1["upload"]["has_coordinates"] is False
    assert p1["ai_analysis"]["configured"] is False
    assert p1["ai_analysis"]["detections"] == []

    # Satellite TIFF upload should also generate a PNG preview
    res2 = test_client.post(
        "/api/uploads",
        data={
            "source_type": "satellite",
            "latitude": "34.0522",
            "longitude": "-118.2437",
            "image": (_image_stream("TIFF"), "corridor_sat.tiff"),
        },
        content_type="multipart/form-data",
    )
    assert res2.status_code == 201
    p2 = res2.get_json()
    assert p2["upload"]["source_type"] == "satellite"
    assert p2["upload"]["has_coordinates"] is True
    assert p2["upload"]["coord_source"] == "user"

    preview_res = test_client.get(p2["upload"]["preview_url"])
    assert preview_res.status_code == 200
    assert preview_res.mimetype == "image/png"

    # Filter history
    drone_hist = test_client.get("/api/uploads?source=drone").get_json()
    assert drone_hist["count"] == 1
    assert drone_hist["items"][0]["original_filename"] == "bridge_drone.jpg"

    sat_hist = test_client.get("/api/uploads?source=satellite").get_json()
    assert sat_hist["count"] == 1
    assert sat_hist["items"][0]["original_filename"] == "corridor_sat.tiff"

    # Georeferenced GeoJSON map feed only includes items with real coordinates
    geojson = test_client.get("/api/map/features").get_json()
    assert len(geojson["features"]) == 1
    assert geojson["features"][0]["properties"]["upload_id"] == p2["upload"]["id"]

    # Georeference the drone upload via API
    geo_res = test_client.post(
        f"/api/uploads/{p1['upload']['id']}/georeference",
        json={"latitude": 35.1234, "longitude": -120.5678, "location_label": "Pinned Bridge"},
    )
    assert geo_res.status_code == 200
    assert geo_res.get_json()["upload"]["has_coordinates"] is True

    # Phase 2 analyze endpoint must report unconfigured (503) rather than fake detections
    ai_res = test_client.post(f"/api/uploads/{p1['upload']['id']}/analyze")
    assert ai_res.status_code == 503
    assert ai_res.get_json()["configured"] is False

    # Delete removes DB row and stored file
    stored_file = Path(app.config["UPLOAD_ROOT"]) / p1["upload"]["stored_rel_path"]
    assert stored_file.is_file()
    del_res = test_client.delete(f"/api/uploads/{p1['upload']['id']}")
    assert del_res.status_code == 200
    assert not stored_file.exists()


def test_upload_error_handling_returns_friendly_json(client):
    test_client, _ = client

    missing = test_client.post("/api/uploads", data={"source_type": "drone"})
    assert missing.status_code == 400
    assert "error" in missing.get_json()

    bad_ext = test_client.post(
        "/api/uploads",
        data={
            "source_type": "drone",
            "image": (io.BytesIO(b"hello world"), "malware.exe"),
        },
        content_type="multipart/form-data",
    )
    assert bad_ext.status_code == 415
    assert bad_ext.get_json()["code"] == "UNSUPPORTED_FORMAT"


def test_extended_metadata_human_verification_and_embedding_status(client):
    test_client, _ = client

    up_res = test_client.post(
        "/api/uploads",
        data={
            "source_type": "drone",
            "image_title": "NH-44 Km 18 Approach",
            "disaster_type": "Landslide / Debris Flow",
            "observed_at": "2026-12-01T10:15",
            "location_label": "Sector 4",
            "notes": "Slope debris observed",
            "image": (_image_stream("PNG"), "nh44_km18.png"),
        },
        content_type="multipart/form-data",
    )
    assert up_res.status_code == 201
    up = up_res.get_json()["upload"]
    assert up["image_title"] == "NH-44 Km 18 Approach"
    assert up["disaster_type"] == "Landslide / Debris Flow"
    assert up["observed_at"] == "2026-12-01T10:15"
    assert up["human_verified"] is False

    # Stats before human verification: 0 assessed, 0 verified blockages
    stats_before = test_client.get("/api/stats").get_json()
    assert stats_before["total_uploads"] == 1
    assert stats_before["roads_assessed"] == 0
    assert stats_before["verified_blockages"] == 0

    # Human verification updates road_assessments cleanly without faking AI
    ver_res = test_client.post(
        f"/api/uploads/{up['id']}/verify",
        json={
            "status": "BLOCKED",
            "obstruction_category": "Landslide debris",
            "verified_by": "Field Team Alpha",
            "assessment_details": "Full carriageway covered by rockslide.",
        },
    )
    assert ver_res.status_code == 200
    ver_up = ver_res.get_json()["upload"]
    assert ver_up["assessment_status"] == "BLOCKED"
    assert ver_up["human_verified"] is True
    assert ver_up["ai_configured"] is False

    stats_after = test_client.get("/api/stats").get_json()
    assert stats_after["roads_assessed"] == 1
    assert stats_after["verified_blockages"] == 1

    # Embedding endpoint reports unconfigured cleanly
    emb_status = test_client.get("/api/embeddings/status").get_json()
    assert emb_status["configured"] is False
    sim_res = test_client.post(f"/api/uploads/{up['id']}/similarity")
    assert sim_res.status_code == 503
    assert sim_res.get_json()["configured"] is False
