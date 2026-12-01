"""Tests for Sentinel-2 Copernicus STAC integration and SQLite storage."""

from __future__ import annotations

import socket
import urllib.error
from pathlib import Path

import pytest

from app import create_app
from app.config import TestConfig
from app.models.database import get_satellite_product_by_id, list_satellite_products, upsert_satellite_products
from app.services.satellite_service import CopernicusSatelliteService, SatelliteServiceError, validate_search_params


SAMPLE_STAC_FEATURE = {
    "id": "S2C_MSIL2A_20261130T050151_N0513_R119_T44PMV_20261130T094503",
    "collection": "sentinel-2-l2a",
    "bbox": [80.0753, 12.5739, 81.0902, 13.5684],
    "geometry": {
        "type": "Polygon",
        "coordinates": [[[80.0753, 12.5739], [81.0902, 12.5739], [81.0902, 13.5684], [80.0753, 13.5684], [80.0753, 12.5739]]],
    },
    "properties": {
        "datetime": "2026-11-30T05:01:51.025000Z",
        "eo:cloud_cover": 22.03,
        "platform": "sentinel-2c",
        "constellation": "sentinel-2",
        "gsd": 10,
    },
    "assets": {
        "thumbnail": {
            "title": "Thumbnail",
            "type": "image/jpeg",
            "href": "https://datahub.creodias.eu/odata/v1/Assets(test-thumb)/$value",
            "roles": ["thumbnail", "overview"],
        },
        "TCI_10m": {
            "title": "True color image",
            "type": "image/jp2",
            "href": "s3://eodata/Sentinel-2/test_TCI_10m.jp2",
            "roles": ["visual"],
        },
    },
    "links": [
        {
            "rel": "self",
            "href": "https://stac.dataspace.copernicus.eu/v1/collections/sentinel-2-l2a/items/S2C_MSIL2A_20261130T050151_N0513_R119_T44PMV_20261130T094503",
        }
    ],
}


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


def test_search_param_validation():
    params = validate_search_params("2026-11-01", "2026-11-30", "30", "10")
    assert params["bbox"] == [80.05, 12.85, 80.35, 13.25]
    assert params["max_cloud_cover"] == 30.0
    assert params["limit"] == 10

    with pytest.raises(SatelliteServiceError) as exc:
        validate_search_params("2026-11-30", "2026-11-01")
    assert exc.value.code == "INVALID_DATE_RANGE"

    with pytest.raises(SatelliteServiceError) as exc2:
        validate_search_params("2026-11-01", "2026-11-30", "120")
    assert exc2.value.code == "INVALID_CLOUD_COVER"


def test_satellite_search_stores_and_deduplicates_in_sqlite(client, monkeypatch):
    test_client, app = client
    high_cloud_feature = {
        **SAMPLE_STAC_FEATURE,
        "id": "S2B_HIGH_CLOUD_TEST",
        "properties": {**SAMPLE_STAC_FEATURE["properties"], "eo:cloud_cover": 75.5},
    }

    def fake_request_json(url, payload=None):
        assert "/search" in url
        assert payload["bbox"] == [80.05, 12.85, 80.35, 13.25]
        return {"features": [SAMPLE_STAC_FEATURE, high_cloud_feature]}

    monkeypatch.setattr(CopernicusSatelliteService, "_request_json", staticmethod(fake_request_json))

    res = test_client.get("/api/satellite/search?start_date=2026-11-01&end_date=2026-12-01&max_cloud_cover=30&limit=10")
    assert res.status_code == 200
    data = res.get_json()
    assert data["count"] == 1
    assert data["result_origin"] == "live_api"
    assert data["is_cached"] is False
    assert data["connection_status"] == "Connected"
    assert data["search_status"] == "Live Search Successful"
    assert data["retrieved_at"]
    assert data["items"][0]["item_id"] == SAMPLE_STAC_FEATURE["id"]
    assert data["items"][0]["cloud_cover"] == 22.03

    # Search again to verify SQLite deduplication and preservation of original acquisition_date
    res_again = test_client.get("/api/satellite/search?start_date=2026-11-01&end_date=2026-12-01&max_cloud_cover=30&limit=10")
    assert res_again.status_code == 200
    saved = list_satellite_products(Path(app.config["DATABASE_PATH"]))
    assert len(saved) == 1
    assert saved[0]["stac_item_id"] == SAMPLE_STAC_FEATURE["id"]
    assert saved[0]["acquisition_date"] == "2026-11-30T05:01:51.025000Z"

    # Saved cache endpoint clearly marks results as cached
    cached_res = test_client.get("/api/satellite/saved")
    assert cached_res.status_code == 200
    cached_data = cached_res.get_json()
    assert cached_data["is_cached"] is True
    assert cached_data["search_status"] == "Cached Results"
    assert cached_data["count"] == 1


def test_satellite_empty_results_message(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(
        CopernicusSatelliteService,
        "_request_json",
        staticmethod(lambda _u, payload=None: {"features": []}),
    )
    res = test_client.get("/api/satellite/search?start_date=2026-11-01&end_date=2026-11-02&max_cloud_cover=5")
    assert res.status_code == 200
    data = res.get_json()
    assert data["count"] == 0
    assert data["message"] == "No Sentinel-2 imagery found for the selected area and dates."


def test_satellite_network_and_timeout_handling(client, monkeypatch):
    test_client, app = client

    # Seed SQLite to verify API failure never silently substitutes cached results
    upsert_satellite_products(
        Path(app.config["DATABASE_PATH"]),
        [{
            "item_id": "CACHED_ONLY_ITEM",
            "product_title": "CACHED_ONLY_ITEM",
            "platform": "sentinel-2a",
            "acquisition_datetime": "2026-11-01T00:00:00Z",
            "cloud_cover": 10.0,
            "collection": "sentinel-2-l2a",
            "geometry": None,
            "bbox": [80.05, 12.85, 80.35, 13.25],
            "assets": {},
            "thumbnail_url": None,
            "metadata_url": None,
            "properties": {},
        }],
    )

    def raise_network(_req, timeout=30):
        raise urllib.error.URLError("DNS resolution failed")

    monkeypatch.setattr(urllib.request, "urlopen", raise_network)
    res = test_client.get("/api/satellite/search?start_date=2026-11-01&end_date=2026-11-30")
    assert res.status_code == 503
    err_data = res.get_json()
    assert err_data["code"] == "STAC_NETWORK_ERROR"
    assert err_data["connection_status"] == "Connection Failed"
    assert err_data["search_status"] == "API Error"
    assert err_data["is_cached"] is False
    assert "items" not in err_data

    def raise_timeout(_req, timeout=30):
        raise socket.timeout("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", raise_timeout)
    res_to = test_client.get("/api/satellite/search?start_date=2026-11-01&end_date=2026-11-30")
    assert res_to.status_code == 504
    assert res_to.get_json()["code"] == "STAC_TIMEOUT"

    # Item endpoint must also not silently substitute cached records on network failure
    item_err = test_client.get("/api/satellite/item/CACHED_ONLY_ITEM")
    assert item_err.status_code == 504
    assert item_err.get_json()["is_cached"] is False


def test_satellite_item_endpoint_and_explorer_ui(client, monkeypatch):
    test_client, app = client
    monkeypatch.setattr(
        CopernicusSatelliteService,
        "_request_json",
        staticmethod(lambda _u, payload=None: SAMPLE_STAC_FEATURE),
    )

    res = test_client.get(f"/api/satellite/item/{SAMPLE_STAC_FEATURE['id']}")
    assert res.status_code == 200
    item = res.get_json()["item"]
    assert item["item_id"] == SAMPLE_STAC_FEATURE["id"]
    assert "TCI_10m" in item["assets"]

    stored = get_satellite_product_by_id(Path(app.config["DATABASE_PATH"]), SAMPLE_STAC_FEATURE["id"])
    assert stored is not None

    home = test_client.get("/")
    assert home.status_code == 200
    assert b"Satellite Imagery Explorer" in home.data
    assert b"Search Live Catalogue" in home.data
    assert b"Load Saved Results" in home.data
    assert b"Copernicus Data Space STAC API" in home.data
    assert b"Chennai, Tamil Nadu" in home.data
