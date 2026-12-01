# ResQAI — AI-Powered Disaster Assessment & Emergency Response System

ResQAI is a modular disaster-intelligence web platform built with Flask, Pillow, SQLite, Leaflet + OpenStreetMap, and prepared integration pipelines for OpenCV, Ultralytics YOLO, and NetworkX emergency routing.

## Current Implementation Status

- **Phase 1 (Complete):**
  - Dark-navy, teal/cyan disaster-intelligence landing page & responsive desktop/mobile dashboard.
  - Separate **Drone** and **Satellite** imagery upload workflows.
  - Server-side & client-side validation (extension, true image encoding via Pillow, file size up to 25 MB, dimension bounds, corruption protection).
  - Real EXIF metadata & GPS coordinate extraction (never fabricated; prompts user to provide or pin coordinates on the map if missing).
  - Automatic PNG web-preview generation for TIFF satellite imagery alongside original file storage.
  - Partitioned backend file storage (`uploads/drone/`, `uploads/satellite/`, `uploads/previews/`) and SQLite upload history with filtering and deletion.
  - Interactive **Side-by-Side** and **Split Slider** image comparison panel with honest Phase 2 model status.

- **Phase 2–5 (Prepared Architecture — Model Weights Pending):**
  - **Phase 2 (`app/services/ai_detector.py`):** Separate model configurations for Drone UAV imagery (`drone_obstruction_yolo.pt`) and Satellite overhead tiles (`satellite_corridor_yolo.pt`). Explicitly reports `not_configured` until trained weights are placed in `models_weights/`.
  - **Phase 3 (`app/services/road_assessor.py`):** Canonical road accessibility states (`PASSABLE`, `PARTIALLY BLOCKED`, `BLOCKED`, `NEEDS VERIFICATION`) persisted in SQLite.
  - **Phase 4 (`app/services/geo_service.py` & `app/static/js/map.js`):** Leaflet + OpenStreetMap tactical map displaying verified EXIF or user-pinned coordinates and supporting interactive click-to-pin georeferencing.
  - **Phase 5 (`app/services/route_planner.py`):** NetworkX route planner interface that excludes `BLOCKED` segments and flags `PARTIALLY BLOCKED` / `NEEDS VERIFICATION` segments for human review.

## Folder Structure

```
ResQAI/
├── app/
│   ├── __init__.py
│   ├── config.py
│   ├── models/
│   │   ├── __init__.py
│   │   └── database.py
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── api.py
│   │   └── main.py
│   ├── services/
│   │   ├── __init__.py
│   │   ├── ai_detector.py
│   │   ├── geo_service.py
│   │   ├── image_validator.py
│   │   ├── road_assessor.py
│   │   ├── route_planner.py
│   │   └── storage.py
│   ├── static/
│   │   ├── css/styles.css
│   │   ├── img/resqai-mark.svg
│   │   └── js/
│   │       ├── app.js
│   │       └── map.js
│   └── templates/
│       └── index.html
├── instance/
├── models_weights/
├── tests/
│   ├── __init__.py
│   ├── test_api.py
│   └── test_validation.py
├── uploads/
│   ├── drone/
│   └── satellite/
├── requirements.txt
├── run.py
└── README.md
```

## Setup & Installation (macOS)

1. **Create and activate a virtual environment:**

   ```bash
   cd /Users/shreyarishitha/Desktop/ResQAI
   python3 -m venv .venv
   source .venv/bin/activate
   ```

2. **Install dependencies:**

   Full stack (Phases 1–5, includes OpenCV, Ultralytics YOLO, and NetworkX):

   ```bash
   pip install --upgrade pip
   pip install -r requirements.txt
   ```

   *(If you only want to run Phase 1 first without downloading PyTorch/Ultralytics, you can install `Flask Pillow Werkzeug pytest networkx` directly; the Phase 2 modules detect missing ML packages gracefully.)*

3. **Run the application:**

   ```bash
   python3 run.py
   ```

   By default, ResQAI runs on `http://127.0.0.1:5001` (avoiding macOS AirPlay Receiver on port 5000). You can override the port with `RESQAI_PORT=8000 python3 run.py`.

4. **Run the automated test suite:**

   ```bash
   pytest -v
   ```
