/**
 * ResQAI GIS Disaster Map Controller (Leaflet + OpenStreetMap Light Theme).
 * Includes layer controls for Drone/Satellite imagery, Obstructions,
 * Verified Blocked Roads, Road Network, Field Teams, and Emergency Routes.
 * Never invents GPS coordinates: only plots verified EXIF or user-pinned data.
 */

window.ResQAIMap = (() => {
  let map = null;
  let pinTargetUpload = null;
  let onPinCompleteCallback = null;

  const layers = {
    drone: null,
    satellite: null,
    satelliteFootprint: null,
    obstructions: null,
    blocked: null,
    roadNetwork: null,
    fieldTeams: null,
    emergencyRoutes: null,
  };

  const STATUS_COLORS = {
    "PASSABLE": "#15803d",
    "PARTIALLY BLOCKED": "#b45309",
    "BLOCKED": "#b91c1c",
    "NEEDS VERIFICATION": "#1d4ed8",
  };

  function init(onPinComplete) {
    onPinCompleteCallback = onPinComplete;
    const container = document.getElementById("mapContainer");
    if (!container || typeof L === "undefined") {
      return;
    }

    // Centered on India operational view by default; auto-fits whenever real points exist
    map = L.map(container, {
      center: [22.5937, 78.9629],
      zoom: 5,
      worldCopyJump: true,
    });

    const osmStandard = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map);

    layers.drone = L.layerGroup().addTo(map);
    layers.satellite = L.layerGroup().addTo(map);
    layers.satelliteFootprint = L.layerGroup().addTo(map);
    layers.obstructions = L.layerGroup().addTo(map);
    layers.blocked = L.layerGroup().addTo(map);
    layers.roadNetwork = L.layerGroup().addTo(map);
    layers.fieldTeams = L.layerGroup().addTo(map);
    layers.emergencyRoutes = L.layerGroup().addTo(map);

    L.control.layers(
      { "OpenStreetMap (Standard Light)": osmStandard },
      {
        "Drone Image Locations": layers.drone,
        "Satellite Image Locations": layers.satellite,
        "Sentinel-2 Footprints": layers.satelliteFootprint,
        "Potential Obstructions": layers.obstructions,
        "Verified Blocked Roads": layers.blocked,
        "Road Network (Awaiting Data)": layers.roadNetwork,
        "Field Team Locations": layers.fieldTeams,
        "Emergency Route Overlays": layers.emergencyRoutes,
      },
      { collapsed: false }
    ).addTo(map);

    map.on("click", async (event) => {
      if (!pinTargetUpload) return;
      const lat = Number(event.latlng.lat.toFixed(6));
      const lng = Number(event.latlng.lng.toFixed(6));
      const targetId = pinTargetUpload.id;
      stopPinMode();
      if (typeof onPinCompleteCallback === "function") {
        await onPinCompleteCallback(targetId, lat, lng);
      }
    });
  }

  function renderFeatures(featureCollection) {
    if (!map) return;
    Object.entries(layers).forEach(([key, layer]) => {
      if (key !== "satelliteFootprint" && layer) layer.clearLayers();
    });

    const features = (featureCollection && featureCollection.features) || [];
    const countEl = document.getElementById("mapFeatureCount");
    if (countEl) {
      countEl.textContent = `${features.length} georeferenced location${features.length === 1 ? "" : "s"}`;
    }
    if (features.length === 0) {
      return;
    }

    const bounds = [];
    features.forEach((feature) => {
      const [lng, lat] = feature.geometry.coordinates;
      const props = feature.properties || {};
      const status = props.assessment_status || "NEEDS VERIFICATION";
      const color = STATUS_COLORS[status] || STATUS_COLORS["NEEDS VERIFICATION"];

      const marker = L.circleMarker([lat, lng], {
        radius: 8,
        color: "#0f2847",
        fillColor: color,
        fillOpacity: 0.85,
        weight: 2,
      });

      const title = props.image_title || props.original_filename || "Imagery";
      const coordOrigin = props.coord_source === "exif" ? "EXIF GPS" : "User-supplied";
      const verifiedLabel = props.human_verified ? "Human-Verified" : "Pending Verification";

      marker.bindPopup(
        `<div style="min-width:210px;font-family:Inter,sans-serif;font-size:12px;color:#0f172a;">
          <div style="font-weight:700;margin-bottom:4px;color:#0f2847;">${escapeHtml(title)}</div>
          <div><strong>Source:</strong> ${escapeHtml((props.source_type || "").toUpperCase())} (${escapeHtml(coordOrigin)})</div>
          <div><strong>Road Condition:</strong> ${escapeHtml(status)}</div>
          <div><strong>Verification:</strong> ${escapeHtml(verifiedLabel)}</div>
          ${props.disaster_type ? `<div><strong>Disaster:</strong> ${escapeHtml(props.disaster_type)}</div>` : ""}
          ${props.location_label ? `<div><strong>Location:</strong> ${escapeHtml(props.location_label)}</div>` : ""}
          <div style="margin-top:4px;color:#475569;">${escapeHtml(props.assessment_details || "")}</div>
        </div>`
      );

      if (props.source_type === "drone") {
        marker.addTo(layers.drone);
      } else {
        marker.addTo(layers.satellite);
      }

      if (status === "BLOCKED") {
        L.circleMarker([lat, lng], {
          radius: 13,
          color: "#b91c1c",
          fillOpacity: 0.08,
          weight: 2,
          dashArray: "4 3",
        }).addTo(layers.blocked);
      } else if (status === "PARTIALLY BLOCKED") {
        L.circleMarker([lat, lng], {
          radius: 12,
          color: "#b45309",
          fillOpacity: 0.08,
          weight: 2,
          dashArray: "3 3",
        }).addTo(layers.obstructions);
      }

      bounds.push([lat, lng]);
    });

    if (bounds.length === 1) {
      map.setView(bounds[0], 13);
    } else if (bounds.length > 1) {
      map.fitBounds(bounds, { padding: [36, 36], maxZoom: 14 });
    }
  }

  function focusCoordinates(lat, lng) {
    if (!map || lat == null || lng == null) return;
    map.setView([lat, lng], 14, { animate: true });
  }

  function startPinMode(uploadRecord) {
    pinTargetUpload = uploadRecord;
    const banner = document.getElementById("mapPinBanner");
    const nameEl = document.getElementById("pinTargetName");
    const container = document.getElementById("mapContainer");
    if (banner && nameEl) {
      nameEl.textContent = uploadRecord.image_title || uploadRecord.original_filename;
      banner.classList.remove("hidden");
    }
    if (container) {
      container.style.cursor = "crosshair";
      container.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  function stopPinMode() {
    pinTargetUpload = null;
    const banner = document.getElementById("mapPinBanner");
    const container = document.getElementById("mapContainer");
    if (banner) banner.classList.add("hidden");
    if (container) container.style.cursor = "";
  }

  function plotSentinelFootprint(item) {
    if (!map || !layers.satelliteFootprint || !item) return;
    layers.satelliteFootprint.clearLayers();

    let geoLayer = null;
    if (item.geometry) {
      geoLayer = L.geoJSON(item.geometry, {
        style: {
          color: "#0f2847",
          weight: 2,
          fillColor: "#d97706",
          fillOpacity: 0.12,
        },
      });
    } else if (Array.isArray(item.bbox) && item.bbox.length === 4) {
      const [w, s, e, n] = item.bbox;
      geoLayer = L.rectangle([[s, w], [n, e]], {
        color: "#0f2847",
        weight: 2,
        fillColor: "#d97706",
        fillOpacity: 0.12,
      });
    }

    if (!geoLayer) return;

    const acq = item.acquisition_datetime || "Unknown";
    const cloud = item.cloud_cover != null ? `${item.cloud_cover}%` : "N/A";
    geoLayer.bindPopup(
      `<div style="font-family:Inter,sans-serif;font-size:12px;">
        <div style="font-weight:700;color:#0f2847;">${escapeHtml(item.item_id)}</div>
        <div><strong>Collection:</strong> ${escapeHtml(item.collection || "sentinel-2-l2a")}</div>
        <div><strong>Acquisition:</strong> ${escapeHtml(acq)}</div>
        <div><strong>Cloud Cover:</strong> ${escapeHtml(cloud)}</div>
      </div>`
    );
    geoLayer.addTo(layers.satelliteFootprint);
    map.fitBounds(geoLayer.getBounds(), { padding: [24, 24] });
    document.getElementById("mapContainer")?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  return {
    init,
    renderFeatures,
    focusCoordinates,
    plotSentinelFootprint,
    startPinMode,
    stopPinMode,
  };
})();
