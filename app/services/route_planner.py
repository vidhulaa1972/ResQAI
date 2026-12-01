"""Phase 5 Architecture: Emergency route planning using NetworkX."""

from __future__ import annotations

import importlib.util
from typing import Any

from app.services.road_assessor import RoadStatus


class EmergencyRoutePlanner:
    """Graph-based emergency route planner avoiding BLOCKED road segments."""

    @staticmethod
    def get_readiness() -> dict[str, Any]:
        nx_available = importlib.util.find_spec("networkx") is not None
        return {
            "phase": "Phase 5 Prepared Architecture",
            "networkx_available": nx_available,
            "road_network_loaded": False,
            "status": "awaiting_road_network_and_assessments",
            "rules": {
                RoadStatus.BLOCKED.value: "Excluded from emergency routing",
                RoadStatus.PARTIALLY_BLOCKED.value: "High impedance penalty + caution flag",
                RoadStatus.NEEDS_VERIFICATION.value: "Flagged for human verification before dispatch",
                RoadStatus.PASSABLE.value: "Normal traversal cost",
            },
        }

    @staticmethod
    def plan_route(
        origin_node: str,
        destination_node: str,
        segments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Plan an emergency route over verified road segments using NetworkX."""
        if importlib.util.find_spec("networkx") is None:
            return {
                "ready": False,
                "error": "NetworkX is not installed. Install dependencies from requirements.txt.",
            }

        if not segments:
            return {
                "ready": False,
                "error": (
                    "No road network segment data available yet. Phase 5 routing requires "
                    "georeferenced road segments and Phase 3 road assessments."
                ),
            }

        import networkx as nx  # type: ignore[import-not-found]

        graph = nx.Graph()
        uncertain_segments: list[str] = []

        for seg in segments:
            status = seg.get("status", RoadStatus.NEEDS_VERIFICATION.value)
            if status == RoadStatus.BLOCKED.value:
                continue  # Never route rescue teams through verified blocked roads

            base_weight = float(seg.get("distance_m", 100.0))
            if status == RoadStatus.PARTIALLY_BLOCKED.value:
                weight = base_weight * 3.0
                uncertain_segments.append(seg["id"])
            elif status == RoadStatus.NEEDS_VERIFICATION.value:
                weight = base_weight * 2.0
                uncertain_segments.append(seg["id"])
            else:
                weight = base_weight

            graph.add_edge(
                seg["from_node"],
                seg["to_node"],
                weight=weight,
                segment_id=seg["id"],
                status=status,
            )

        if origin_node not in graph or destination_node not in graph:
            return {
                "ready": True,
                "route_found": False,
                "error": "Origin or destination is disconnected or unreachable due to blocked roads.",
            }

        try:
            path = nx.shortest_path(graph, origin_node, destination_node, weight="weight")
        except nx.NetworkXNoPath:
            return {
                "ready": True,
                "route_found": False,
                "error": "No passable route found avoiding blocked road segments.",
            }

        flagged = [
            graph[u][v]["segment_id"]
            for u, v in zip(path[:-1], path[1:])
            if graph[u][v]["status"] != RoadStatus.PASSABLE.value
        ]

        return {
            "ready": True,
            "route_found": True,
            "path": path,
            "requires_human_review": len(flagged) > 0,
            "flagged_uncertain_segments": flagged,
        }
