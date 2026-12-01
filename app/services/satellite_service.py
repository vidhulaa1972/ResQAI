"""Copernicus Data Space Ecosystem STAC client for real Sentinel-2 discovery.

Connects to https://stac.dataspace.copernicus.eu/v1/ (collection: sentinel-2-l2a)
to retrieve real product metadata for the Chennai pilot AOI (or custom bbox).
Never creates mock satellite products, fake thumbnails, or fabricated metadata.
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.config import Config


class SatelliteServiceError(RuntimeError):
    """Structured error raised when querying or validating Copernicus STAC requests."""

    def __init__(self, message: str, status_code: int = 502, code: str = "STAC_ERROR"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def parse_bbox_param(bbox_raw: str | list[float] | tuple[float, ...] | None) -> list[float]:
    """Parse and validate a [west, south, east, north] bounding box."""
    if bbox_raw is None or bbox_raw == "":
        return list(Config.SATELLITE_DEFAULT_BBOX)

    if isinstance(bbox_raw, str):
        parts = [p.strip() for p in bbox_raw.split(",") if p.strip()]
    else:
        parts = list(bbox_raw)

    if len(parts) != 4:
        raise SatelliteServiceError(
            "Bounding box must contain 4 numbers: west,south,east,north.",
            status_code=400,
            code="INVALID_BBOX",
        )

    try:
        west, south, east, north = [float(x) for x in parts]
    except (TypeError, ValueError) as exc:
        raise SatelliteServiceError(
            "Bounding box coordinates must be valid numbers.",
            status_code=400,
            code="INVALID_BBOX",
        ) from exc

    if not (-180 <= west < east <= 180) or not (-90 <= south < north <= 90):
        raise SatelliteServiceError(
            "Bounding box coordinates are out of range or inverted (west < east, south < north).",
            status_code=400,
            code="INVALID_BBOX",
        )

    return [west, south, east, north]


def validate_search_params(
    start_date: str | None = None,
    end_date: str | None = None,
    max_cloud_cover: str | float | None = None,
    limit: str | int | None = None,
    bbox_raw: str | list[float] | tuple[float, ...] | None = None,
) -> dict[str, Any]:
    """Validate and normalize STAC search parameters."""
    today = datetime.now(timezone.utc).date()
    default_end = today
    default_start = today - timedelta(days=30)

    try:
        parsed_start = (
            date.fromisoformat(start_date.strip()) if start_date and start_date.strip() else default_start
        )
        parsed_end = (
            date.fromisoformat(end_date.strip()) if end_date and end_date.strip() else default_end
        )
    except ValueError as exc:
        raise SatelliteServiceError(
            "Dates must follow YYYY-MM-DD format.",
            status_code=400,
            code="INVALID_DATE",
        ) from exc

    if parsed_start > parsed_end:
        raise SatelliteServiceError(
            "Start date cannot be later than end date.",
            status_code=400,
            code="INVALID_DATE_RANGE",
        )

    if max_cloud_cover is None or str(max_cloud_cover).strip() == "":
        cloud_val = float(Config.SATELLITE_DEFAULT_CLOUD_COVER)
    else:
        try:
            cloud_val = float(max_cloud_cover)
        except (TypeError, ValueError) as exc:
            raise SatelliteServiceError(
                "Maximum cloud cover must be a number between 0 and 100.",
                status_code=400,
                code="INVALID_CLOUD_COVER",
            ) from exc

    if not (0.0 <= cloud_val <= 100.0):
        raise SatelliteServiceError(
            "Maximum cloud cover must be between 0% and 100%.",
            status_code=400,
            code="INVALID_CLOUD_COVER",
        )

    if limit is None or str(limit).strip() == "":
        limit_val = int(Config.SATELLITE_DEFAULT_LIMIT)
    else:
        try:
            limit_val = int(limit)
        except (TypeError, ValueError) as exc:
            raise SatelliteServiceError(
                "Result limit must be a whole number between 1 and 50.",
                status_code=400,
                code="INVALID_LIMIT",
            ) from exc

    if not (1 <= limit_val <= 50):
        raise SatelliteServiceError(
            "Result limit must be between 1 and 50.",
            status_code=400,
            code="INVALID_LIMIT",
        )

    bbox = parse_bbox_param(bbox_raw)

    return {
        "start_date": parsed_start.isoformat(),
        "end_date": parsed_end.isoformat(),
        "max_cloud_cover": round(cloud_val, 2),
        "limit": limit_val,
        "bbox": bbox,
    }


def _parse_stac_feature(feature: dict[str, Any], retrieved_at: str | None = None) -> dict[str, Any]:
    """Normalize a real STAC Item Feature into ResQAI's satellite product schema."""
    item_id = str(feature.get("id") or "")
    props = feature.get("properties") or {}
    raw_assets = feature.get("assets") or {}
    links = feature.get("links") or []

    parsed_assets: dict[str, dict[str, Any]] = {}
    for asset_key, asset_val in raw_assets.items():
        if not isinstance(asset_val, dict):
            continue
        parsed_assets[asset_key] = {
            "title": asset_val.get("title") or asset_key,
            "type": asset_val.get("type"),
            "href": asset_val.get("href"),
            "roles": asset_val.get("roles") or [],
        }

    # Pick actual thumbnail/overview URL only if STAC item provides one
    thumbnail_url: str | None = None
    for candidate_key in ("thumbnail", "overview", "rendered_preview"):
        cand = parsed_assets.get(candidate_key)
        if cand and cand.get("href"):
            thumbnail_url = str(cand["href"])
            break

    preview_assets = [
        key
        for key, asset in parsed_assets.items()
        if any(r in ("thumbnail", "overview", "visual") for r in (asset.get("roles") or []))
        or key.lower() in ("thumbnail", "overview", "tci_10m", "tci_20m", "tci_60m")
    ]

    metadata_url: str | None = None
    for link in links:
        if isinstance(link, dict) and link.get("rel") == "self" and link.get("href"):
            metadata_url = str(link["href"])
            break
    if not metadata_url and parsed_assets.get("product_metadata", {}).get("href"):
        metadata_url = str(parsed_assets["product_metadata"]["href"])

    cloud_raw = props.get("eo:cloud_cover")
    cloud_cover = round(float(cloud_raw), 2) if cloud_raw is not None else None
    actual_retrieved_at = retrieved_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    return {
        "item_id": item_id,
        "product_title": props.get("title") or item_id,
        "platform": props.get("platform"),
        "constellation": props.get("constellation"),
        "acquisition_datetime": props.get("datetime") or props.get("start_datetime"),
        "retrieved_at": actual_retrieved_at,
        "cloud_cover": cloud_cover,
        "collection": feature.get("collection") or Config.COPERNICUS_COLLECTION,
        "geometry": feature.get("geometry"),
        "bbox": feature.get("bbox") or [],
        "assets": parsed_assets,
        "preview_assets": preview_assets,
        "asset_count": len(parsed_assets),
        "thumbnail_url": thumbnail_url,
        "preview_proxy_url": f"/api/satellite/thumbnail/{urllib.parse.quote(item_id, safe='')}"
        if thumbnail_url
        else None,
        "metadata_url": metadata_url,
        "properties": {
            "grid:code": props.get("grid:code"),
            "gsd": props.get("gsd"),
            "processing:level": props.get("processing:level"),
            "product:type": props.get("product:type"),
            "sat:relative_orbit": props.get("sat:relative_orbit"),
            "sat:orbit_state": props.get("sat:orbit_state"),
            "instruments": props.get("instruments"),
            "view:sun_elevation": props.get("view:sun_elevation"),
        },
        "download_access_note": (
            "Catalogue metadata & thumbnails are retrieved via public STAC. Full SAFE/JP2 "
            "product downloads (OData / S3 eodata) require Copernicus Data Space credentials."
        ),
    }


class CopernicusSatelliteService:
    """Client for Copernicus Data Space Ecosystem STAC API."""

    @staticmethod
    def _request_json(url: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        headers = {
            "Accept": "application/json",
            "User-Agent": "ResQAI-DisasterAssessment/1.0",
        }
        data_bytes = None
        method = "GET"
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data_bytes = json.dumps(payload).encode("utf-8")
            method = "POST"

        req = urllib.request.Request(url, data=data_bytes, headers=headers, method=method)
        timeout = Config.COPERNICUS_TIMEOUT_SECONDS

        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="ignore")[:240]
            except Exception:
                pass
            if exc.code == 404:
                raise SatelliteServiceError(
                    "Requested Sentinel-2 product was not found in the Copernicus STAC catalogue.",
                    status_code=404,
                    code="STAC_NOT_FOUND",
                ) from exc
            raise SatelliteServiceError(
                f"Copernicus STAC API returned HTTP {exc.code}: {err_body or exc.reason}",
                status_code=502,
                code="STAC_HTTP_ERROR",
            ) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise SatelliteServiceError(
                f"Copernicus STAC API request timed out after {timeout} seconds. Please narrow your date range or try again.",
                status_code=504,
                code="STAC_TIMEOUT",
            ) from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise SatelliteServiceError(
                    f"Copernicus STAC API request timed out after {timeout} seconds.",
                    status_code=504,
                    code="STAC_TIMEOUT",
                ) from exc
            raise SatelliteServiceError(
                f"Unable to connect to Copernicus STAC API: {exc.reason}",
                status_code=503,
                code="STAC_NETWORK_ERROR",
            ) from exc
        except json.JSONDecodeError as exc:
            raise SatelliteServiceError(
                "Received invalid JSON response from Copernicus STAC API.",
                status_code=502,
                code="STAC_INVALID_JSON",
            ) from exc

    @classmethod
    def search_sentinel2(
        cls,
        start_date: str | None = None,
        end_date: str | None = None,
        max_cloud_cover: str | float | None = None,
        limit: str | int | None = None,
        bbox_raw: str | list[float] | tuple[float, ...] | None = None,
    ) -> dict[str, Any]:
        """Search real Sentinel-2 L2A products over Chennai (or custom bbox)."""
        params = validate_search_params(
            start_date=start_date,
            end_date=end_date,
            max_cloud_cover=max_cloud_cover,
            limit=limit,
            bbox_raw=bbox_raw,
        )

        # Fetch a modest candidate window so cloud-cover filtering stays reliable
        fetch_limit = min(max(params["limit"] * 2, 15), 25)
        stac_payload = {
            "collections": [Config.COPERNICUS_COLLECTION],
            "bbox": params["bbox"],
            "datetime": f"{params['start_date']}T00:00:00Z/{params['end_date']}T23:59:59Z",
            "limit": fetch_limit,
        }

        search_url = f"{Config.COPERNICUS_STAC_URL}/search"
        stac_response = cls._request_json(search_url, payload=stac_payload)
        retrieved_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        raw_features = stac_response.get("features") or []

        parsed_items: list[dict[str, Any]] = []
        for feature in raw_features:
            item = _parse_stac_feature(feature, retrieved_at=retrieved_at)
            cloud = item.get("cloud_cover")
            if cloud is not None and cloud > params["max_cloud_cover"]:
                continue
            parsed_items.append(item)
            if len(parsed_items) >= params["limit"]:
                break

        return {
            "result_origin": "live_api",
            "is_cached": False,
            "connection_status": "Connected",
            "search_status": "Live Search Successful" if parsed_items else "No Matching Products",
            "source": "Copernicus Data Space STAC API",
            "upstream_endpoint": search_url,
            "upstream_http_status": 200,
            "retrieved_at": retrieved_at,
            "collection": Config.COPERNICUS_COLLECTION,
            "pilot_location": Config.SATELLITE_PILOT_LOCATION,
            "query": params,
            "count": len(parsed_items),
            "items": parsed_items,
            "message": (
                "No Sentinel-2 imagery found for the selected area and dates."
                if len(parsed_items) == 0
                else f"Live search returned {len(parsed_items)} Sentinel-2 product(s) from Copernicus Data Space STAC API."
            ),
        }

    @classmethod
    def get_item_metadata(cls, item_id: str) -> dict[str, Any]:
        """Fetch real STAC metadata for a specific Sentinel-2 item ID."""
        clean_id = (item_id or "").strip()
        if not clean_id:
            raise SatelliteServiceError("Item ID is required.", status_code=400, code="INVALID_ITEM_ID")

        encoded_id = urllib.parse.quote(clean_id, safe="")
        item_url = (
            f"{Config.COPERNICUS_STAC_URL}/collections/"
            f"{Config.COPERNICUS_COLLECTION}/items/{encoded_id}"
        )
        feature = cls._request_json(item_url)
        return _parse_stac_feature(feature)

    @classmethod
    def fetch_thumbnail_bytes(cls, thumbnail_url: str) -> tuple[bytes, str]:
        """Fetch actual thumbnail bytes from a Copernicus STAC thumbnail URL."""
        if not thumbnail_url or not thumbnail_url.startswith("https://"):
            raise SatelliteServiceError("No valid thumbnail URL available.", status_code=404, code="NO_THUMBNAIL")

        req = urllib.request.Request(
            thumbnail_url,
            headers={"User-Agent": "ResQAI-DisasterAssessment/1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=Config.COPERNICUS_TIMEOUT_SECONDS) as resp:
                content = resp.read()
                ctype = resp.headers.get("Content-Type") or "image/jpeg"
                if ctype == "application/octet-stream":
                    ctype = "image/jpeg"
                return content, ctype
        except urllib.error.HTTPError as exc:
            raise SatelliteServiceError(
                f"Thumbnail unavailable (HTTP {exc.code}).",
                status_code=404 if exc.code in (401, 403, 404) else 502,
                code="THUMBNAIL_FETCH_FAILED",
            ) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            raise SatelliteServiceError(
                f"Failed to retrieve thumbnail from Copernicus: {exc}",
                status_code=503,
                code="THUMBNAIL_NETWORK_ERROR",
            ) from exc
