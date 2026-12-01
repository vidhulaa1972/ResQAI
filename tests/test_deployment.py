"""Deployment tests for static export, Netlify config, proxy-secret auth, and storage."""

from __future__ import annotations

import io
import re
import tomllib
from pathlib import Path

import pytest
from PIL import Image

from app import create_app
from app.config import Config, TestConfig, _resolve_storage_dir
from app.services.satellite_service import CopernicusSatelliteService
from scripts.build_static_frontend import build_static_frontend


BASE_DIR = Path(__file__).resolve().parent.parent


def _png_bytes() -> io.BytesIO:
    buf = io.BytesIO()
    Image.new("RGB", (180, 120), color=(30, 80, 140)).save(buf, format="PNG")
    buf.seek(0)
    return buf


def test_static_frontend_export_contains_no_jinja_or_secrets(tmp_path: Path):
    out_dir = build_static_frontend(tmp_path / "dist")
    index_html = (out_dir / "index.html").read_text(encoding="utf-8")

    assert not re.findall(r"\{\{.*?\}\}|\{%.*?%\}", index_html)
    assert "RESQAI_PROXY_SECRET" not in index_html
    assert (out_dir / "static" / "css" / "styles.css").is_file()
    assert (out_dir / "static" / "js" / "app.js").is_file()
    assert (out_dir / "static" / "js" / "map.js").is_file()
    assert (out_dir / "static" / "img" / "resqai-mark.svg").is_file()

    js_text = (
        (out_dir / "static" / "js" / "app.js").read_text(encoding="utf-8")
        + "\n"
        + (out_dir / "static" / "js" / "map.js").read_text(encoding="utf-8")
    )
    assert "X-ResQAI-Proxy-Secret" not in js_text

    html_ids = set(re.findall(r'id="([^"]+)"', index_html))
    js_ids = set(re.findall(r'(?:\$\(|getElementById\()"([^"]+)"', js_text))
    assert not (js_ids - html_ids)


def test_netlify_toml_and_edge_proxy_configuration():
    toml_path = BASE_DIR / "netlify.toml"
    assert toml_path.is_file()
    parsed = tomllib.loads(toml_path.read_text(encoding="utf-8"))

    assert parsed["build"]["publish"] == "dist"
    assert "build_static_frontend.py" in parsed["build"]["command"]
    assert "deploy-preview" in parsed["context"]

    edge_fns = parsed.get("edge_functions", [])
    assert any(e.get("path") == "/api/*" and e.get("function") == "api-proxy" for e in edge_fns)

    proxy_js = (BASE_DIR / "netlify" / "edge-functions" / "api-proxy.js").read_text(encoding="utf-8")
    assert "RESQAI_BACKEND_URL" in proxy_js
    assert "RESQAI_PROXY_SECRET" in proxy_js
    assert "X-ResQAI-Proxy-Secret" in proxy_js


def test_proxy_secret_authentication_and_cors(tmp_path: Path):
    app = create_app(
        TestConfig,
        overrides={
            "DATABASE_PATH": tmp_path / "test.db",
            "UPLOAD_ROOT": tmp_path / "uploads",
            "WEIGHTS_DIR": tmp_path / "weights",
            "PROXY_SECRET": "super-secret-proxy-token",
            "ALLOW_NETLIFY_PREVIEWS": True,
        },
    )
    client = app.test_client()

    # /api/health remains accessible for platform liveness probes
    health = client.get("/api/health")
    assert health.status_code == 200

    # Protected API endpoints reject missing or invalid secret
    assert client.get("/api/stats").status_code == 401
    assert client.get("/api/connection-status").status_code == 401
    bad = client.get("/api/stats", headers={"X-ResQAI-Proxy-Secret": "wrong"})
    assert bad.status_code == 401
    assert bad.get_json()["code"] == "UNAUTHORIZED_PROXY"

    # Valid secret succeeds and Deploy Preview origin receives CORS headers
    ok = client.get(
        "/api/connection-status",
        headers={
            "X-ResQAI-Proxy-Secret": "super-secret-proxy-token",
            "Origin": "https://deploy-preview-42--resqai-demo.netlify.app",
        },
    )
    assert ok.status_code == 200
    assert ok.headers.get("Access-Control-Allow-Origin") == "https://deploy-preview-42--resqai-demo.netlify.app"
    conn_data = ok.get_json()
    assert conn_data["database"]["connected"] is True
    assert conn_data["proxy_auth"]["enabled"] is True


def test_connection_status_with_stac_probe(tmp_path: Path, monkeypatch):
    app = create_app(
        TestConfig,
        overrides={
            "DATABASE_PATH": tmp_path / "test.db",
            "UPLOAD_ROOT": tmp_path / "uploads",
            "WEIGHTS_DIR": tmp_path / "weights",
        },
    )
    client = app.test_client()

    monkeypatch.setattr(
        CopernicusSatelliteService,
        "_request_json",
        staticmethod(lambda url, payload=None: {"id": "sentinel-2-l2a"}),
    )
    res = client.get("/api/connection-status?check_stac=1")
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "ok"
    assert data["storage"]["upload_root_ready"] is True
    assert data["storage"]["weights_dir_ready"] is True
    assert data["copernicus_stac"]["checked"] is True
    assert data["copernicus_stac"]["connected"] is True


def test_persistent_storage_env_paths_and_external_weights(tmp_path: Path, monkeypatch):
    data_mount = tmp_path / "persistent_mount"
    monkeypatch.setenv("RESQAI_DATA_DIR", str(data_mount))
    monkeypatch.delenv("RESQAI_DB_PATH", raising=False)
    monkeypatch.delenv("RESQAI_UPLOAD_ROOT", raising=False)
    monkeypatch.delenv("RESQAI_WEIGHTS_DIR", raising=False)

    assert _resolve_storage_dir("RESQAI_DB_PATH", "instance/resqai.db") == data_mount / "instance/resqai.db"
    assert _resolve_storage_dir("RESQAI_UPLOAD_ROOT", "uploads") == data_mount / "uploads"
    assert _resolve_storage_dir("RESQAI_WEIGHTS_DIR", "models_weights") == data_mount / "models_weights"

    weights_dir = data_mount / "models_weights"
    weights_dir.mkdir(parents=True, exist_ok=True)
    # Place non-empty dummy weight file only to verify path resolution outside BASE_DIR
    (weights_dir / "drone_obstruction_yolo.pt").write_bytes(b"pt-placeholder")
    (weights_dir / "image_embedding_model.onnx").write_bytes(b"onnx-placeholder")

    app = create_app(
        TestConfig,
        overrides={
            "DATABASE_PATH": data_mount / "instance" / "resqai.db",
            "UPLOAD_ROOT": data_mount / "uploads",
            "WEIGHTS_DIR": weights_dir,
        },
    )
    client = app.test_client()
    status = client.get("/api/system/status").get_json()
    assert status["models"]["drone"]["weights_available"] is True
    assert status["models"]["satellite"]["weights_available"] is False
    assert status["embedding"]["weights_available"] is True
    assert "satellite_defaults" in status


def test_static_frontend_api_flow_end_to_end(tmp_path: Path, monkeypatch):
    app = create_app(
        TestConfig,
        overrides={
            "DATABASE_PATH": tmp_path / "test.db",
            "UPLOAD_ROOT": tmp_path / "uploads",
            "WEIGHTS_DIR": tmp_path / "weights",
        },
    )
    client = app.test_client()

    # Upload, stats, history, and satellite search API calls expected by static dist/
    up = client.post(
        "/api/uploads",
        data={"source_type": "drone", "image_title": "Static UI Test", "image": (_png_bytes(), "test.png")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    assert client.get("/api/stats").get_json()["total_uploads"] == 1
    assert client.get("/api/uploads").get_json()["count"] == 1

    monkeypatch.setattr(
        CopernicusSatelliteService,
        "_request_json",
        staticmethod(lambda url, payload=None: {"features": []}),
    )
    sat = client.get("/api/satellite/search?start_date=2026-11-01&end_date=2026-11-05")
    assert sat.status_code == 200
    assert sat.get_json()["count"] == 0
