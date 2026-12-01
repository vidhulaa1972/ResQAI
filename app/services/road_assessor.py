"""Phase 3 Architecture: Road accessibility assessment and classification."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any

from app.services.ai_detector import DetectionResult


class RoadStatus(str, Enum):
    """Canonical road accessibility states for ResQAI."""

    PASSABLE = "PASSABLE"
    PARTIALLY_BLOCKED = "PARTIALLY BLOCKED"
    BLOCKED = "BLOCKED"
    NEEDS_VERIFICATION = "NEEDS VERIFICATION"


@dataclass
class RoadAssessment:
    """Structured road accessibility assessment linked to an uploaded image."""

    status: str
    confidence: float | None
    image_source: str
    ai_configured: bool
    assessment_details: str
    requires_human_review: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def assess_road_from_detections(detection_result: DetectionResult) -> RoadAssessment:
    """Translate Phase 2 detections into a Phase 3 road accessibility assessment.

    When AI detection is not configured, always classifies as NEEDS VERIFICATION
    with confidence=None rather than guessing or fabricating a status.
    """
    if not detection_result.configured:
        return RoadAssessment(
            status=RoadStatus.NEEDS_VERIFICATION.value,
            confidence=None,
            image_source=detection_result.source_type,
            ai_configured=False,
            assessment_details=(
                "Pending Phase 2 AI configuration. Human review required until "
                f"{detection_result.source_type} model weights are installed."
            ),
            requires_human_review=True,
        )

    detections = detection_result.detections
    if not detections:
        return RoadAssessment(
            status=RoadStatus.PASSABLE.value,
            confidence=None,
            image_source=detection_result.source_type,
            ai_configured=True,
            assessment_details="No obstructions detected by configured model; verify corridor context.",
            requires_human_review=True,
        )

    max_conf = max(d["confidence"] for d in detections)
    severe_labels = {"landslide", "bridge_collapse", "road_washout", "blocked_intersection"}
    detected_labels = {d["label"] for d in detections}

    if detected_labels & severe_labels or len(detections) >= 3:
        status = RoadStatus.BLOCKED.value
    else:
        status = RoadStatus.PARTIALLY_BLOCKED.value

    return RoadAssessment(
        status=status,
        confidence=round(max_conf, 4),
        image_source=detection_result.source_type,
        ai_configured=True,
        assessment_details=(
            f"Detected {len(detections)} obstruction(s): "
            + ", ".join(sorted(detected_labels))
        ),
        requires_human_review=max_conf < 0.75,
    )
