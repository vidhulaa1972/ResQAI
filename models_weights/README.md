# ResQAI Model Weights Directory (Phase 2)

Trained YOLO weights are intentionally excluded from version control and are not bundled in Phase 1.

Place separate, source-specific model weights here before enabling Phase 2 inference:

- `drone_obstruction_yolo.pt` — Trained for close-range oblique/nadir UAV drone imagery.
- `satellite_corridor_yolo.pt` — Trained for overhead wide-area satellite imagery tiles.

Until these files are present, ResQAI explicitly reports that AI detection is not yet configured and never produces synthetic detections.
