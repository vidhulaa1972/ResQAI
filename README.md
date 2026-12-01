# ResQAI — AI-Powered Disaster Assessment and Emergency Response System

ResQAI is a disaster-intelligence platform combining drone/satellite image ingestion, SQLite storage, interactive Leaflet + OpenStreetMap GIS mapping, and live Copernicus Data Space Ecosystem Sentinel-2 L2A catalogue search (pilot: Chennai, Tamil Nadu, India).

## Architecture Overview

- **Static Frontend (`dist/`):** Exported pure HTML/CSS/JavaScript dashboard (generated from [app/templates/index.html](app/templates/index.html) and [app/static/](app/static/) via `scripts/build_static_frontend.py`) suitable for Netlify hosting.
- **Netlify `/api/*` Proxy ([netlify.toml](netlify.toml) & [netlify/edge-functions/api-proxy.js](netlify/edge-functions/api-proxy.js)):** Proxies `/api/*` requests to `RESQAI_BACKEND_URL` while preserving methods, query strings, `multipart/form-data` bodies, and response headers, and optionally injects `X-ResQAI-Proxy-Secret` server-side.
- **Flask + Gunicorn Backend (`app/`, [gunicorn.conf.py](gunicorn.conf.py), [Procfile](Procfile)):** Provides image validation (Pillow), SQLite persistence, Copernicus STAC discovery (`services/satellite_service.py`), proxy-secret authentication, and `/api/connection-status` diagnostics.

## Required Environment Variables

### Flask Backend (Render / Railway / Fly / Docker / VM)

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `RESQAI_SECRET_KEY` | Recommended in prod | dev fallback | Flask cryptographic secret key |
| `RESQAI_PROXY_SECRET` | Recommended in prod | `""` (disabled) | Shared secret required in `X-ResQAI-Proxy-Secret` for `/api/*` (except `/api/health`) |
| `RESQAI_DATA_DIR` | Recommended in prod | repo root | Persistent mount root; automatically sets `instance/`, `uploads/`, and `models_weights/` underneath unless individually overridden |
| `RESQAI_DB_PATH` | Optional | `<RESQAI_DATA_DIR>/instance/resqai.db` | Explicit SQLite database file path |
| `RESQAI_UPLOAD_ROOT` | Optional | `<RESQAI_DATA_DIR>/uploads` | Persistent directory for uploaded drone/satellite images and PNG previews |
| `RESQAI_WEIGHTS_DIR` | Optional | `<RESQAI_DATA_DIR>/models_weights` | Persistent directory for Phase 2 YOLO & embedding model weights |
| `RESQAI_ALLOWED_ORIGINS` | Optional | `""` | Comma-separated allowed CORS origins (e.g. custom domain) |
| `RESQAI_ALLOW_NETLIFY_PREVIEWS` | Optional | `1` | Allows `https://*.netlify.app` Deploy Preview & production origins |
| `COPERNICUS_STAC_URL` | Optional | `https://stac.dataspace.copernicus.eu/v1` | Copernicus STAC API base URL |
| `COPERNICUS_COLLECTION` | Optional | `sentinel-2-l2a` | Sentinel-2 STAC collection |
| `COPERNICUS_TIMEOUT_SECONDS` | Optional | `60` | Upstream STAC request timeout |
| `RESQAI_DEFAULT_BBOX` | Optional | `80.05,12.85,80.35,13.25` | Pilot AOI bounding box (`west,south,east,north`) |
| `PORT` / `WEB_CONCURRENCY` | Optional | `5001` / `2` | Gunicorn bind port and worker count |

### Netlify Frontend

| Variable | Required | Description |
| --- | --- | --- |
| `RESQAI_BACKEND_URL` | Yes | Public HTTPS URL of your deployed Flask backend (no trailing slash, e.g. `https://resqai-api.onrender.com`) |
| `RESQAI_PROXY_SECRET` | Recommended | Must match `RESQAI_PROXY_SECRET` on the Flask backend; injected server-side by the Netlify Edge Function |

## Local Development (macOS)

```bash
cd /Users/shreyarishitha/Desktop/ResQAI
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# Build static export (optional; Flask also serves / directly)
python3 scripts/build_static_frontend.py

# Run development server
python3 run.py
```

Or run locally with Gunicorn (production WSGI server):

```bash
gunicorn -c gunicorn.conf.py "app:create_app()"
```

Run the automated test suite:

```bash
pytest -v
```

## Deployment Instructions

1. **Deploy the Flask Backend** (Render, Railway, Fly.io, or Linux VM with a persistent disk mounted at `/var/data/resqai`):
   - Set start command: `gunicorn -c gunicorn.conf.py "app:create_app()"` (configured in `Procfile`).
   - Set `RESQAI_DATA_DIR=/var/data/resqai`, `RESQAI_SECRET_KEY`, and `RESQAI_PROXY_SECRET`.
   - Verify health check at `GET /api/health` and diagnostics at `GET /api/connection-status`.
2. **Deploy the Static Frontend to Netlify**:
   - Connect the repository to Netlify (reads `netlify.toml`, builds `dist/` via `python3 scripts/build_static_frontend.py`, publishes `dist`, and mounts `/api/*` via `netlify/edge-functions/api-proxy.js`).
   - Set `RESQAI_BACKEND_URL` and `RESQAI_PROXY_SECRET` in Netlify Site Settings -> Environment variables (for Production & Deploy Previews).
   - Trigger deploy and verify live API proxy via `/api/connection-status` on the Netlify URL.
