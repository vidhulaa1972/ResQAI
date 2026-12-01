/**
 * ResQAI Portal Application Controller.
 * Preserves existing Flask + SQLite APIs while driving the government-grade UI.
 */

(() => {
  const MAX_BYTES = 25 * 1024 * 1024;
  const ALLOWED_EXTENSIONS = new Set(["jpg", "jpeg", "png", "webp", "tif", "tiff"]);

  const state = {
    uploads: [],
    selectedUpload: null,
    activeFilter: "",
    pendingFile: null,
    gnssPosition: null,
    satelliteItems: [],
    selectedSatelliteItem: null,
  };

  const $ = (id) => document.getElementById(id);

  function showAlert(message, variant = "info", title = "Notice") {
    const banner = $("alertBanner");
    const titleEl = $("alertTitle");
    const msgEl = $("alertMessage");
    if (!banner || !titleEl || !msgEl) return;

    banner.className = `alert-banner ${variant}`;
    titleEl.textContent = title;
    msgEl.textContent = message;
    banner.classList.remove("hidden");
  }

  function hideAlert() {
    $("alertBanner")?.classList.add("hidden");
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes < 1024) return `${bytes || 0} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function statusBadgeClass(status) {
    switch (status) {
      case "PASSABLE":
        return "bg-green";
      case "PARTIALLY BLOCKED":
        return "bg-amber";
      case "BLOCKED":
        return "bg-red";
      default:
        return "bg-blue";
    }
  }

  function setupNav() {
    const toggle = $("navToggle");
    const nav = $("mainNav");
    if (!toggle || !nav) return;

    toggle.addEventListener("click", () => {
      const open = nav.classList.toggle("open");
      toggle.setAttribute("aria-expanded", String(open));
    });

    nav.querySelectorAll("a").forEach((link) => {
      link.addEventListener("click", () => {
        nav.classList.remove("open");
        toggle.setAttribute("aria-expanded", "false");
      });
    });
  }

  function setupSourceSelector() {
    const cards = document.querySelectorAll("[data-source-card]");
    cards.forEach((card) => {
      const input = card.querySelector("input[type='radio']");
      if (!input) return;
      input.addEventListener("change", () => {
        cards.forEach((c) => c.classList.remove("active"));
        if (input.checked) card.classList.add("active");
      });
    });
  }

  function validateFileClientSide(file) {
    if (!file) return "Please select an image file.";
    const parts = file.name.split(".");
    const ext = parts.length > 1 ? parts.pop().toLowerCase() : "";
    if (!ALLOWED_EXTENSIONS.has(ext)) {
      return `Unsupported extension '.${ext || "none"}'. Allowed: JPG, JPEG, PNG, WEBP, TIFF.`;
    }
    if (file.size === 0) {
      return "Selected file is empty (0 bytes).";
    }
    if (file.size > MAX_BYTES) {
      return `File size (${formatBytes(file.size)}) exceeds the 25 MB limit.`;
    }
    return null;
  }

  function setPendingFile(file) {
    const err = validateFileClientSide(file);
    if (err) {
      showAlert(err, "error", "Validation Error");
      clearPendingFile();
      return;
    }

    hideAlert();
    state.pendingFile = file;
    $("selectedFileName").textContent = file.name;
    $("selectedFileMeta").textContent = `${formatBytes(file.size)} • Ready for validation`;

    const ext = file.name.split(".").pop().toLowerCase();
    const previewImg = $("localPreviewImg");
    if (ext === "tif" || ext === "tiff") {
      previewImg.removeAttribute("src");
      previewImg.alt = "TIFF selected — PNG web preview generated upon upload";
    } else {
      const reader = new FileReader();
      reader.onload = (e) => {
        previewImg.src = e.target.result;
      };
      reader.readAsDataURL(file);
    }

    $("dropzoneEmpty").classList.add("hidden");
    $("dropzoneSelected").classList.remove("hidden");
  }

  function clearPendingFile() {
    state.pendingFile = null;
    $("imageInput").value = "";
    $("localPreviewImg").removeAttribute("src");
    $("dropzoneSelected").classList.add("hidden");
    $("dropzoneEmpty").classList.remove("hidden");
  }

  function setupDropzone() {
    const dropzone = $("dropzone");
    const fileInput = $("imageInput");
    const clearBtn = $("clearFileBtn");

    dropzone.addEventListener("click", (e) => {
      if (e.target === clearBtn) return;
      fileInput.click();
    });

    dropzone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        fileInput.click();
      }
    });

    fileInput.addEventListener("change", () => {
      if (fileInput.files && fileInput.files[0]) {
        setPendingFile(fileInput.files[0]);
      }
    });

    clearBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      clearPendingFile();
    });

    ["dragenter", "dragover"].forEach((evtName) => {
      dropzone.addEventListener(evtName, (e) => {
        e.preventDefault();
        dropzone.classList.add("dragover");
      });
    });

    ["dragleave", "drop"].forEach((evtName) => {
      dropzone.addEventListener(evtName, (e) => {
        e.preventDefault();
        dropzone.classList.remove("dragover");
      });
    });

    dropzone.addEventListener("drop", (e) => {
      const file = e.dataTransfer?.files?.[0];
      if (file) setPendingFile(file);
    });
  }

  function uploadWithProgress(formData) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/uploads");

      const wrap = $("uploadProgressWrap");
      const fill = $("uploadProgressFill");
      const pctLabel = $("uploadProgressPct");
      wrap.classList.remove("hidden");
      fill.style.width = "0%";
      pctLabel.textContent = "0%";

      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) {
          const pct = Math.round((event.loaded / event.total) * 100);
          fill.style.width = `${pct}%`;
          pctLabel.textContent = `${pct}%`;
        }
      };

      xhr.onload = () => {
        let parsed = {};
        try {
          parsed = JSON.parse(xhr.responseText || "{}");
        } catch (_e) {
          parsed = { error: "Unexpected response from server." };
        }
        resolve({ ok: xhr.status >= 200 && xhr.status < 300, status: xhr.status, data: parsed });
      };

      xhr.onerror = () => reject(new Error("Network error during upload."));
      xhr.send(formData);
    });
  }

  function setupUploadForm() {
    const form = $("uploadForm");
    const submitBtn = $("uploadSubmitBtn");

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.pendingFile) {
        showAlert("Please select or drop an image file before submitting.", "warning", "Missing Image");
        return;
      }

      const latVal = $("latitudeInput").value.trim();
      const lngVal = $("longitudeInput").value.trim();
      if ((latVal && !lngVal) || (!latVal && lngVal)) {
        showAlert("Provide both latitude and longitude, or leave both blank.", "error", "Coordinates Incomplete");
        return;
      }

      const sourceInput = form.querySelector("input[name='source_type']:checked");
      const formData = new FormData();
      formData.append("image", state.pendingFile);
      formData.append("source_type", sourceInput ? sourceInput.value : "drone");
      formData.append("image_title", $("imageTitleInput").value.trim());
      formData.append("disaster_type", $("disasterTypeInput").value);
      formData.append("observed_at", $("observedAtInput").value);
      formData.append("location_label", $("locationLabel").value.trim());
      formData.append("latitude", latVal);
      formData.append("longitude", lngVal);
      formData.append("notes", $("notesInput").value.trim());

      submitBtn.disabled = true;
      submitBtn.textContent = "Validating & Submitting...";

      try {
        const result = await uploadWithProgress(formData);
        if (!result.ok) {
          showAlert(result.data.error || "Upload failed.", "error", "Submission Rejected");
          return;
        }

        const up = result.data.upload;
        showAlert(
          `${up.image_title || up.original_filename} validated (${up.width}×${up.height} ${up.image_format}) and archived.`,
          "success",
          "Imagery Submitted"
        );

        form.reset();
        clearPendingFile();
        document.querySelectorAll("[data-source-card]").forEach((c) => {
          const r = c.querySelector("input");
          c.classList.toggle("active", Boolean(r && r.checked));
        });

        await refreshAll(up.id);
      } catch (_err) {
        showAlert("Network error while submitting imagery. Verify the Flask server is running.", "error", "Connection Error");
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Validate & Submit Imagery";
        setTimeout(() => $("uploadProgressWrap").classList.add("hidden"), 800);
      }
    });
  }

  function setupHumanVerificationForm() {
    const form = $("humanVerifyForm");
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.selectedUpload) return;

      const payload = {
        status: $("verifyStatusSelect").value,
        obstruction_category: $("verifyObstructionInput").value.trim(),
        verified_by: $("verifyOperatorInput").value.trim(),
        assessment_details: $("verifyDetailsInput").value.trim(),
      };

      try {
        const res = await fetch(`/api/uploads/${state.selectedUpload.id}/verify`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (!res.ok) {
          showAlert(data.error || "Could not record verification.", "error", "Verification Error");
          return;
        }
        showAlert("Human verification saved and operational status updated.", "success", "Verification Saved");
        await refreshAll(state.selectedUpload.id);
      } catch (_err) {
        showAlert("Network error while saving verification.", "error", "Connection Error");
      }
    });
  }

  function setupComparisonControls() {
    const modeButtons = document.querySelectorAll("[data-compare-mode]");
    const sideBySide = $("compareSideBySide");
    const sliderWrap = $("compareSliderWrap");

    modeButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        modeButtons.forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        if (btn.getAttribute("data-compare-mode") === "slider") {
          sideBySide.classList.add("hidden");
          sliderWrap.classList.remove("hidden");
        } else {
          sliderWrap.classList.add("hidden");
          sideBySide.classList.remove("hidden");
        }
      });
    });

    const range = $("compareRange");
    const topLayer = $("sliderTopLayer");
    const handle = $("sliderHandle");
    range.addEventListener("input", () => {
      const pct = Number(range.value);
      topLayer.style.clipPath = `inset(0 ${100 - pct}% 0 0)`;
      handle.style.left = `${pct}%`;
    });

    $("recheckAiBtn").addEventListener("click", async () => {
      if (!state.selectedUpload) {
        await fetchSystemStatus();
        showAlert("Refreshed AI model readiness from backend.", "info", "System Status");
        return;
      }
      try {
        const res = await fetch(`/api/uploads/${state.selectedUpload.id}/analyze`, { method: "POST" });
        const data = await res.json();
        showAlert(data.message || "Checked AI analysis status.", res.ok ? "success" : "warning", "Phase 2 AI Status");
      } catch (_e) {
        showAlert("Unable to query AI detection endpoint.", "error", "Connection Error");
      }
    });

    $("assessPinMapBtn").addEventListener("click", () => {
      if (state.selectedUpload) window.ResQAIMap.startPinMode(state.selectedUpload);
    });

    $("cancelPinBtn").addEventListener("click", () => window.ResQAIMap.stopPinMode());
  }

  function inspectUpload(upload) {
    state.selectedUpload = upload;

    $("assessmentEmpty").classList.add("hidden");
    $("assessmentActive").classList.remove("hidden");
    $("compareEmpty").classList.add("hidden");
    $("compareActive").classList.remove("hidden");

    const title = upload.image_title || upload.original_filename;
    const previewSrc = `${upload.preview_url}?t=${encodeURIComponent(upload.created_at || "")}`;
    const status = upload.assessment_status || "NEEDS VERIFICATION";

    $("assessHeaderTitle").textContent = title;
    $("assessSourceBadge").textContent = upload.source_type.toUpperCase();
    const badge = $("assessStatusBadge");
    badge.textContent = status;
    badge.className = `status-badge-solid ${statusBadgeClass(status)}`;

    $("assessOriginalImg").src = previewSrc;
    $("assessAnnotatedBg").src = previewSrc;
    $("compareOriginalImg").src = previewSrc;
    $("compareOverlayBg").src = previewSrc;
    $("sliderOriginalImg").src = previewSrc;
    $("sliderOverlayBg").src = previewSrc;

    $("compareFilename").textContent = title;
    $("compareMetaLine").textContent = `${upload.width}×${upload.height} • ${upload.image_format} • ${formatBytes(upload.file_size_bytes)}`;

    const modelCfg = upload.model_config || {};
    $("assessWeightsPath").textContent = modelCfg.weights_path || "models_weights/";
    $("assessAiMsg").textContent = upload.ai_configured
      ? "Model weights active."
      : `AI road blockage detection is not yet configured for ${upload.source_type} imagery. No fabricated bounding boxes shown.`;
    $("compareOverlayMsg").textContent = $("assessAiMsg").textContent;

    $("kvAiCategory").textContent = upload.ai_configured
      ? (upload.obstruction_category || "None detected")
      : "None (AI model not configured)";
    $("kvAiConfidence").textContent = upload.assessment_confidence != null
      ? `${Math.round(upload.assessment_confidence * 100)}%`
      : "N/A (weights unavailable)";
    $("kvRoadCondition").textContent = status;

    if (upload.has_coordinates) {
      const origin = upload.coord_source === "exif" ? "EXIF GPS" : "User-pinned";
      $("kvGeoRef").textContent = `${upload.latitude}, ${upload.longitude} (${origin})`;
      $("assessPinMapBtn").classList.add("hidden");
      window.ResQAIMap.focusCoordinates(upload.latitude, upload.longitude);
    } else {
      $("kvGeoRef").textContent = "Unreferenced (no EXIF GPS)";
      $("assessPinMapBtn").classList.remove("hidden");
    }

    $("kvVerificationStatus").textContent = upload.human_verified
      ? `Human-Verified by ${upload.verified_by || "Operator"}`
      : "Pending Human Verification";
    $("kvAssessmentNotes").textContent = upload.assessment_details || "-";

    $("verifyStatusSelect").value = status;
    $("verifyObstructionInput").value = upload.obstruction_category || "";
    $("verifyOperatorInput").value = upload.verified_by || "";
    $("verifyDetailsInput").value = "";

    // Similarity preview slot
    $("simUploadedImg").src = previewSrc;
    $("simUploadedImg").classList.remove("hidden");
    $("simUploadedEmpty").classList.add("hidden");

    renderHistory();
  }

  function renderOperationalTable(uploads) {
    const tbody = $("operationalTableBody");
    if (!uploads.length) {
      tbody.innerHTML = `<tr><td colspan="5" class="table-empty">No corridor imagery records available yet.</td></tr>`;
      return;
    }

    tbody.innerHTML = "";
    uploads.slice(0, 8).forEach((item) => {
      const tr = document.createElement("tr");
      const title = item.image_title || item.original_filename;
      const status = item.assessment_status || "NEEDS VERIFICATION";
      const verifyText = item.human_verified
        ? `Human-Verified`
        : (item.ai_configured ? "AI Assessed" : "Pending Review");

      tr.innerHTML = `
        <td><strong>${escapeHtml(title)}</strong></td>
        <td>${escapeHtml(item.source_type.toUpperCase())}</td>
        <td>${escapeHtml(item.disaster_type || "Unspecified")}</td>
        <td><span class="status-badge-solid ${statusBadgeClass(status)}">${escapeHtml(status)}</span></td>
        <td>${escapeHtml(verifyText)}</td>
      `;
      tr.style.cursor = "pointer";
      tr.addEventListener("click", () => inspectUpload(item));
      tbody.appendChild(tr);
    });
  }

  function renderHistory() {
    const listEl = $("historyList");
    $("historyCountLabel").textContent = `${state.uploads.length} record${state.uploads.length === 1 ? "" : "s"}`;

    if (!state.uploads.length) {
      listEl.innerHTML = `<div class="history-empty">No ${escapeHtml(state.activeFilter || "")} imagery records stored yet.</div>`;
      return;
    }

    listEl.innerHTML = "";
    state.uploads.forEach((item) => {
      const card = document.createElement("div");
      const isSelected = state.selectedUpload && state.selectedUpload.id === item.id;
      card.className = `history-item ${isSelected ? "selected" : ""}`;

      const title = item.image_title || item.original_filename;
      const status = item.assessment_status || "NEEDS VERIFICATION";
      const gpsLabel = item.has_coordinates
        ? (item.coord_source === "exif" ? "EXIF GPS" : "Pinned")
        : "No GPS";

      card.innerHTML = `
        <img class="history-thumb" src="${escapeHtml(item.preview_url)}" alt="${escapeHtml(title)}" loading="lazy" />
        <div class="history-info">
          <div class="history-title">${escapeHtml(title)}</div>
          <div class="history-sub">
            <span class="tag-outline">${escapeHtml(item.source_type.toUpperCase())}</span>
            <span>${item.width}×${item.height}</span>
            <span>&bull; ${escapeHtml(gpsLabel)}</span>
            <span>&bull; ${escapeHtml(status)}</span>
          </div>
        </div>
        <button type="button" class="delete-btn" aria-label="Delete ${escapeHtml(title)}">Delete</button>
      `;

      card.addEventListener("click", (e) => {
        if (e.target.classList.contains("delete-btn")) return;
        inspectUpload(item);
      });

      card.querySelector(".delete-btn").addEventListener("click", async (e) => {
        e.stopPropagation();
        await deleteUpload(item.id);
      });

      listEl.appendChild(card);
    });
  }

  async function deleteUpload(uploadId) {
    try {
      const res = await fetch(`/api/uploads/${uploadId}`, { method: "DELETE" });
      if (!res.ok) {
        const data = await res.json();
        showAlert(data.error || "Could not delete upload.", "error", "Delete Error");
        return;
      }

      if (state.selectedUpload && state.selectedUpload.id === uploadId) {
        state.selectedUpload = null;
        $("assessmentActive").classList.add("hidden");
        $("assessmentEmpty").classList.remove("hidden");
        $("compareActive").classList.add("hidden");
        $("compareEmpty").classList.remove("hidden");
        $("simUploadedImg").classList.add("hidden");
        $("simUploadedEmpty").classList.remove("hidden");
      }

      showAlert("Imagery record deleted from database and disk storage.", "info", "Record Removed");
      await refreshAll();
    } catch (_e) {
      showAlert("Network error while deleting record.", "error", "Connection Error");
    }
  }

  function setupHistoryFilters() {
    const buttons = document.querySelectorAll("#historyFilterPills [data-filter]");
    buttons.forEach((btn) => {
      btn.addEventListener("click", async () => {
        buttons.forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.activeFilter = btn.getAttribute("data-filter") || "";
        await fetchUploads();
      });
    });
  }

  function setupGnssMonitor() {
    const checkBtn = $("checkGnssBtn");
    const applyBtn = $("applyGnssToFormBtn");
    const headerBadge = $("headerGnssBadge");

    checkBtn.addEventListener("click", () => {
      if (!("geolocation" in navigator)) {
        $("gnssConnectionStatus").textContent = "Unavailable (Browser does not support Geolocation API)";
        showAlert("Browser geolocation is not supported on this device.", "warning", "GNSS Unavailable");
        return;
      }

      $("gnssConnectionStatus").textContent = "Querying device location...";
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          const lat = Number(pos.coords.latitude.toFixed(6));
          const lng = Number(pos.coords.longitude.toFixed(6));
          const acc = Math.round(pos.coords.accuracy || 0);
          state.gnssPosition = { lat, lng, acc };

          $("gnssConnectionStatus").textContent = "Connected (Browser Geolocation Active)";
          $("gnssCoordsValue").textContent = `${lat}, ${lng}`;
          $("gnssAccuracyValue").textContent = acc ? `±${acc} m` : "Not reported";
          $("gnssSourceInfo").textContent = "OS Location Services (Browser Geolocation API)";
          $("navicVerifyStatus").textContent = "Unverified — Browser API cannot confirm NavIC L5/S-band constellation lock";

          if (headerBadge) {
            headerBadge.innerHTML = `<span class="ind-dot ind-amber"></span><span>Browser GPS (±${acc}m) • NavIC Unverified</span>`;
          }
          applyBtn.classList.remove("hidden");
          window.ResQAIMap.focusCoordinates(lat, lng);
        },
        (err) => {
          $("gnssConnectionStatus").textContent = `Permission denied or unavailable (${err.message})`;
          showAlert(`Location query failed: ${err.message}`, "warning", "GNSS Status");
        },
        { enableHighAccuracy: true, timeout: 8000 }
      );
    });

    applyBtn.addEventListener("click", () => {
      if (!state.gnssPosition) return;
      $("latitudeInput").value = state.gnssPosition.lat;
      $("longitudeInput").value = state.gnssPosition.lng;
      showAlert(
        `Applied device coordinates (${state.gnssPosition.lat}, ${state.gnssPosition.lng}) to upload form.`,
        "info",
        "Coordinates Populated"
      );
      $("ingestion").scrollIntoView({ behavior: "smooth" });
    });
  }

  async function fetchStats() {
    const res = await fetch("/api/stats");
    if (!res.ok) return;
    const stats = await res.json();

    document.querySelectorAll("[data-stat]").forEach((el) => {
      const key = el.getAttribute("data-stat");
      if (key in stats) el.textContent = String(stats[key]);
    });

    const sc = stats.status_counts || {};
    document.querySelectorAll("[data-status-count]").forEach((el) => {
      const key = el.getAttribute("data-status-count");
      if (key in sc) el.textContent = String(sc[key]);
    });

    const totalStatus = (sc["PASSABLE"] || 0) + (sc["PARTIALLY BLOCKED"] || 0) + (sc["BLOCKED"] || 0) + (sc["NEEDS VERIFICATION"] || 0);
    $("chartTotalLabel").textContent = `${totalStatus} record${totalStatus === 1 ? "" : "s"}`;
    const pct = (val) => (totalStatus > 0 ? `${((val || 0) / totalStatus) * 100}%` : "0%");
    $("barPassable").style.width = pct(sc["PASSABLE"]);
    $("barPartial").style.width = pct(sc["PARTIALLY BLOCKED"]);
    $("barBlocked").style.width = pct(sc["BLOCKED"]);
    $("barVerify").style.width = pct(sc["NEEDS VERIFICATION"]);

    const totalSources = (stats.drone_uploads || 0) + (stats.satellite_uploads || 0);
    $("barDroneShare").style.width = totalSources > 0 ? `${(stats.drone_uploads / totalSources) * 100}%` : "0%";
    $("barSatShare").style.width = totalSources > 0 ? `${(stats.satellite_uploads / totalSources) * 100}%` : "0%";
    $("sourceShareText").textContent = `${stats.drone_uploads || 0} Drone / ${stats.satellite_uploads || 0} Sat`;

    $("nxBlockedCount").textContent = `${stats.verified_blockages || 0} verified blockage(s)`;
  }

  async function fetchUploads(selectId = null) {
    const query = state.activeFilter ? `?source=${encodeURIComponent(state.activeFilter)}` : "";
    const res = await fetch(`/api/uploads${query}`);
    if (!res.ok) return;
    const data = await res.json();
    state.uploads = data.items || [];
    renderHistory();
    renderOperationalTable(state.uploads);

    if (selectId) {
      const target = state.uploads.find((u) => u.id === selectId);
      if (target) inspectUpload(target);
    } else if (state.selectedUpload) {
      const refreshed = state.uploads.find((u) => u.id === state.selectedUpload.id);
      if (refreshed) inspectUpload(refreshed);
    }
  }

  async function fetchMapFeatures() {
    const res = await fetch("/api/map/features");
    if (!res.ok) return;
    const geojson = await res.json();
    window.ResQAIMap.renderFeatures(geojson);
  }

  async function fetchSystemStatus() {
    try {
      const res = await fetch("/api/system/status", { cache: "no-store" });
      if (!res.ok) return;
      const status = await res.json();

      const droneModel = status.models?.drone || {};
      const satModel = status.models?.satellite || {};
      const droneReady = Boolean(droneModel.weights_available);
      const satReady = Boolean(satModel.weights_available);
      const nxAvailable = Boolean(status.routing?.networkx_available);
      const embedReady = Boolean(status.embedding?.configured);

      if ($("droneModelTitle") && droneModel.display_name) $("droneModelTitle").textContent = droneModel.display_name;
      if ($("droneArch") && droneModel.architecture) $("droneArch").textContent = droneModel.architecture;
      if ($("droneInputSize") && droneModel.input_size) $("droneInputSize").textContent = `${droneModel.input_size} px`;
      if ($("droneClasses") && Array.isArray(droneModel.target_classes)) $("droneClasses").textContent = droneModel.target_classes.join(", ");
      if ($("droneWeightsPath") && droneModel.weights_path) $("droneWeightsPath").textContent = droneModel.weights_path;

      if ($("satModelTitle") && satModel.display_name) $("satModelTitle").textContent = satModel.display_name;
      if ($("satArch") && satModel.architecture) $("satArch").textContent = satModel.architecture;
      if ($("satInputSize") && satModel.input_size) $("satInputSize").textContent = `${satModel.input_size} px`;
      if ($("satClasses") && Array.isArray(satModel.target_classes)) $("satClasses").textContent = satModel.target_classes.join(", ");
      if ($("satWeightsPath") && satModel.weights_path) $("satWeightsPath").textContent = satModel.weights_path;

      if ($("simModelName") && status.embedding?.model_name) {
        $("simModelName").textContent = status.embedding.model_name;
      }
      if ($("maxUploadMbVal") && status.limits?.max_file_size_mb) {
        $("maxUploadMbVal").textContent = String(status.limits.max_file_size_mb);
      }

      if (status.satellite_defaults) {
        const sd = status.satellite_defaults;
        if ($("satPilotCode") && sd.pilot_location) $("satPilotCode").textContent = sd.pilot_location.toUpperCase();
        if ($("satCollectionCode") && sd.collection) $("satCollectionCode").textContent = sd.collection;
        if ($("satBboxCode") && Array.isArray(sd.bbox)) $("satBboxCode").textContent = sd.bbox.join(", ");
        if ($("satStartDate") && !$("satStartDate").value && sd.start_date) $("satStartDate").value = sd.start_date;
        if ($("satEndDate") && !$("satEndDate").value && sd.end_date) $("satEndDate").value = sd.end_date;
      }

      $("droneModelState").textContent = droneReady ? "Weights Loaded" : "Weights Pending";
      $("satModelState").textContent = satReady ? "Weights Loaded" : "Weights Pending";
      $("nxEngineStatus").textContent = nxAvailable ? "NetworkX Installed & Ready" : "NetworkX Not Installed";
      $("embeddingModelBadge").textContent = embedReady ? "Ready" : "Model Not Configured";
      $("simModelStatus").textContent = embedReady
        ? "Local embedding model active"
        : `Not Configured (${status.embedding?.weights_path || "awaiting weights"})`;
    } catch (_err) {
      // Leave clean defaults if backend is temporarily unreachable
    }
  }

  async function fetchConnectionStatus() {
    const badge = $("headerSystemBadge");
    if (!badge) return;
    try {
      const res = await fetch("/api/connection-status", { cache: "no-store" });
      if (!res.ok) {
        badge.innerHTML = `<span class="ind-dot ind-red"></span><span>Backend Error (${res.status})</span>`;
        return;
      }
      const data = await res.json();
      const dbOk = Boolean(data.database?.connected);
      badge.innerHTML = dbOk
        ? `<span class="ind-dot ind-green"></span><span>Backend Connected</span>`
        : `<span class="ind-dot ind-amber"></span><span>Backend Degraded</span>`;
    } catch (_err) {
      badge.innerHTML = `<span class="ind-dot ind-red"></span><span>Backend Unreachable</span>`;
    }
  }

  async function handleMapPin(uploadId, lat, lng) {
    try {
      const res = await fetch(`/api/uploads/${uploadId}/georeference`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ latitude: lat, longitude: lng }),
      });
      const data = await res.json();
      if (!res.ok) {
        showAlert(data.error || "Could not save coordinates.", "error", "Georeference Failed");
        return;
      }
      showAlert(`Pinned coordinates (${lat}, ${lng}) for ${data.upload.image_title || data.upload.original_filename}.`, "success", "Georeferenced");
      await refreshAll(uploadId);
    } catch (_e) {
      showAlert("Network error saving coordinates.", "error", "Connection Error");
    }
  }

  function setSatLoading(isLoading) {
    $("satLoadingIndicator")?.classList.toggle("hidden", !isLoading);
    const btn = $("satSearchBtn");
    const savedBtn = $("satSavedBtn");
    if (btn) {
      btn.disabled = isLoading;
      btn.textContent = isLoading ? "Searching Live Catalogue..." : "Search Live Catalogue";
    }
    if (savedBtn) {
      savedBtn.disabled = isLoading;
    }
  }

  function updateSatTelemetry({ connection, lastSearch, dataSource, searchStatus, isCached }) {
    const connEl = $("satConnStatus");
    if (connEl && connection) {
      let dotClass = "ind-amber";
      if (connection === "Connected") dotClass = "ind-green";
      else if (connection === "Connection Failed") dotClass = "ind-red";
      connEl.innerHTML = `<i class="ind-dot ${dotClass}"></i> ${escapeHtml(connection)}`;
    }
    if (lastSearch !== undefined && $("satLastSearchTime")) {
      $("satLastSearchTime").textContent = lastSearch;
    }
    if (dataSource && $("satDataSource")) {
      $("satDataSource").textContent = dataSource;
    }
    if (searchStatus && $("satSearchStatus")) {
      $("satSearchStatus").textContent = searchStatus;
    }
    if (isCached !== undefined && $("satCacheBadge")) {
      $("satCacheBadge").classList.toggle("hidden", !isCached);
    }
  }

  function showSatError(message) {
    const box = $("satErrorBox");
    const msgEl = $("satErrorMsg");
    if (box && msgEl) {
      msgEl.textContent = message;
      box.classList.remove("hidden");
    }
  }

  function hideSatError() {
    $("satErrorBox")?.classList.add("hidden");
  }

  function formatUtcDate(isoStr) {
    if (!isoStr) return "Unavailable";
    const dt = new Date(isoStr);
    if (Number.isNaN(dt.getTime())) return isoStr;
    return `${dt.toISOString().replace("T", " ").slice(0, 19)} UTC`;
  }

  function renderSatelliteResults(items, messageText, isCached = false) {
    state.satelliteItems = items || [];
    const wrap = $("satResultsWrap");
    const emptyState = $("satEmptyState");
    const countEl = $("satResultsCount");
    const statusEl = $("satStatusMessage");

    if (countEl) countEl.textContent = String(state.satelliteItems.length);
    if (statusEl && messageText) statusEl.textContent = messageText;

    if (!state.satelliteItems.length) {
      wrap.classList.add("hidden");
      wrap.innerHTML = "";
      emptyState.classList.remove("hidden");
      $("satEmptyText").textContent = isCached
        ? "No previously retrieved Sentinel-2 products stored in SQLite."
        : "No Sentinel-2 imagery found for the selected area and dates.";
      return;
    }

    emptyState.classList.add("hidden");
    wrap.classList.remove("hidden");
    wrap.innerHTML = "";

    state.satelliteItems.forEach((item) => {
      const card = document.createElement("article");
      card.className = "sat-product-card";

      const thumbSrc = item.preview_proxy_url || "";
      const cloudVal = item.cloud_cover != null ? `${item.cloud_cover}%` : "N/A";
      const platform = item.platform ? String(item.platform).toUpperCase() : "Sentinel-2";
      const previewAssets = Array.isArray(item.preview_assets) && item.preview_assets.length
        ? item.preview_assets.join(", ")
        : "None";
      const retrievedLabel = item.retrieved_at ? formatUtcDate(item.retrieved_at) : "Unavailable";
      const metaLinkHtml = item.metadata_url
        ? `<a href="${escapeHtml(item.metadata_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-outline btn-sm">STAC JSON</a>`
        : "";
      const cachePill = isCached
        ? `<span class="status-badge-solid bg-amber">CACHED RESULTS</span>`
        : "";

      card.innerHTML = `
        <div class="sat-card-thumb">
          ${thumbSrc
            ? `<img src="${escapeHtml(thumbSrc)}" alt="${escapeHtml(item.item_id)}" loading="lazy" />`
            : `<span class="sim-empty">Preview unavailable</span>`}
        </div>
        <div class="sat-card-body">
          <div>
            <div class="sat-card-head-row">
              <div class="sat-card-title">${escapeHtml(item.product_title || item.item_id)}</div>
              ${cachePill}
            </div>
            <div class="sat-card-id">STAC ID: ${escapeHtml(item.item_id)}</div>
            <div class="sat-card-meta">
              <span><strong>Platform:</strong> ${escapeHtml(platform)}</span>
              <span><strong>Cloud:</strong> ${escapeHtml(cloudVal)}</span>
              <span><strong>Acquired:</strong> ${escapeHtml(formatUtcDate(item.acquisition_datetime))}</span>
              <span><strong>Retrieved:</strong> ${escapeHtml(retrievedLabel)}</span>
              <span><strong>Preview Assets:</strong> ${escapeHtml(previewAssets)}</span>
              <span><strong>Total Assets:</strong> ${escapeHtml(String(item.asset_count ?? Object.keys(item.assets || {}).length))}</span>
            </div>
          </div>
          <div class="sat-card-actions">
            <button type="button" class="btn btn-navy btn-sm" data-sat-inspect>View Metadata</button>
            <button type="button" class="btn btn-outline btn-sm" data-sat-footprint>Show Footprint</button>
            ${metaLinkHtml}
          </div>
        </div>
      `;

      const img = card.querySelector("img");
      if (img) {
        img.addEventListener("error", () => {
          img.parentElement.innerHTML = `<span class="sim-empty">Preview unavailable</span>`;
        });
      }

      card.querySelector("[data-sat-inspect]").addEventListener("click", () => {
        inspectSatelliteItem(item.item_id, item, isCached);
      });
      card.querySelector("[data-sat-footprint]").addEventListener("click", () => {
        window.ResQAIMap.plotSentinelFootprint(item);
      });

      wrap.appendChild(card);
    });
  }

  async function inspectSatelliteItem(itemId, fallbackItem = null, fromCacheView = false) {
    let item = fallbackItem;
    if (!fromCacheView) {
      try {
        const res = await fetch(`/api/satellite/item/${encodeURIComponent(itemId)}`, { cache: "no-store" });
        if (res.ok) {
          const data = await res.json();
          if (data.item) item = data.item;
        }
      } catch (_e) {
        // Keep the live-search item metadata if detail refresh fails
      }
    }
    if (!item) return;

    state.selectedSatelliteItem = item;
    const panel = $("satMetadataPanel");
    panel.classList.remove("hidden");

    $("satMetaTitle").textContent = item.product_title || item.item_id;
    $("satMetaId").textContent = item.item_id;
    $("satMetaProductTitle").textContent = item.product_title || item.item_id;
    $("satMetaPlatform").textContent = item.platform ? String(item.platform).toUpperCase() : "Unavailable";
    $("satMetaDatetime").textContent = item.acquisition_datetime
      ? `${formatUtcDate(item.acquisition_datetime)} (${item.acquisition_datetime})`
      : "Unavailable";
    $("satMetaRetrievedAt").textContent = item.retrieved_at
      ? `${formatUtcDate(item.retrieved_at)} (${item.retrieved_at})`
      : "Unavailable";
    $("satMetaCloud").textContent = item.cloud_cover != null ? `${item.cloud_cover}%` : "Unavailable";
    $("satMetaPreviewAssets").textContent = Array.isArray(item.preview_assets) && item.preview_assets.length
      ? item.preview_assets.join(", ")
      : "None";
    $("satMetaBbox").textContent = Array.isArray(item.bbox) && item.bbox.length === 4
      ? item.bbox.map((v) => Number(v).toFixed(4)).join(", ")
      : "Unavailable";

    const geom = item.geometry;
    const ringCount = geom && Array.isArray(geom.coordinates) ? geom.coordinates.length : 0;
    $("satMetaFootprint").textContent = geom
      ? `${geom.type} (${ringCount} ring(s) stored)`
      : "Unavailable";

    $("satMetaSelfUrl").textContent = item.metadata_url || "Unavailable";
    $("satMetaAccessNote").textContent = item.download_access_note || "";

    const extLink = $("satMetaExternalLink");
    if (item.metadata_url) {
      extLink.href = item.metadata_url;
      extLink.classList.remove("hidden");
    } else {
      extLink.classList.add("hidden");
    }

    const thumbImg = $("satMetaThumbImg");
    const thumbEmpty = $("satMetaThumbEmpty");
    if (item.preview_proxy_url) {
      thumbImg.src = item.preview_proxy_url;
      thumbImg.classList.remove("hidden");
      thumbEmpty.classList.add("hidden");
      thumbImg.onerror = () => {
        thumbImg.classList.add("hidden");
        thumbEmpty.classList.remove("hidden");
      };
    } else {
      thumbImg.classList.add("hidden");
      thumbEmpty.classList.remove("hidden");
    }

    const assets = item.assets || {};
    const keys = Object.keys(assets);
    $("satAssetCount").textContent = String(keys.length);
    const tbody = $("satAssetsTableBody");
    tbody.innerHTML = "";
    keys.forEach((key) => {
      const asset = assets[key] || {};
      const tr = document.createElement("tr");
      const roles = Array.isArray(asset.roles) && asset.roles.length ? asset.roles.join(", ") : "-";
      tr.innerHTML = `
        <td><code>${escapeHtml(key)}</code></td>
        <td>${escapeHtml(asset.title || key)}</td>
        <td>${escapeHtml(asset.type || "-")}</td>
        <td>${escapeHtml(roles)}</td>
        <td><code style="word-break:break-all;">${escapeHtml(asset.href || "-")}</code></td>
      `;
      tbody.appendChild(tr);
    });

    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  async function runSatelliteSearch() {
    hideSatError();
    const startDate = $("satStartDate").value;
    const endDate = $("satEndDate").value;
    const maxCloud = $("satMaxCloud").value;
    const limit = $("satLimit").value;

    if (!startDate || !endDate) {
      showSatError("Please choose both start and end dates.");
      return;
    }
    if (startDate > endDate) {
      showSatError("Start date cannot be later than end date.");
      return;
    }

    setSatLoading(true);
    try {
      const qs = new URLSearchParams({
        start_date: startDate,
        end_date: endDate,
        max_cloud_cover: maxCloud,
        limit,
        _ts: String(Date.now()),
      });
      const res = await fetch(`/api/satellite/search?${qs.toString()}`, { cache: "no-store" });
      const data = await res.json();
      if (!res.ok) {
        updateSatTelemetry({
          connection: "Connection Failed",
          dataSource: "Copernicus Data Space STAC API",
          searchStatus: "API Error",
          isCached: false,
        });
        $("satResultsWrap").classList.add("hidden");
        $("satResultsWrap").innerHTML = "";
        $("satEmptyState").classList.add("hidden");
        $("satResultsCount").textContent = "0";
        $("satStatusMessage").textContent = "Live Copernicus STAC API request failed.";
        showSatError(data.error || "Copernicus STAC search failed.");
        return;
      }

      const retrievedDisplay = data.retrieved_at ? formatUtcDate(data.retrieved_at) : formatUtcDate(new Date().toISOString());
      updateSatTelemetry({
        connection: data.connection_status || "Connected",
        lastSearch: retrievedDisplay,
        dataSource: data.source || "Copernicus Data Space STAC API",
        searchStatus: data.search_status || (data.count ? "Live Search Successful" : "No Matching Products"),
        isCached: false,
      });
      renderSatelliteResults(data.items || [], data.message, false);
    } catch (_err) {
      updateSatTelemetry({
        connection: "Connection Failed",
        dataSource: "Copernicus Data Space STAC API",
        searchStatus: "API Error",
        isCached: false,
      });
      $("satResultsWrap").classList.add("hidden");
      $("satResultsWrap").innerHTML = "";
      $("satEmptyState").classList.add("hidden");
      $("satResultsCount").textContent = "0";
      $("satStatusMessage").textContent = "Network error contacting backend or Copernicus STAC API.";
      showSatError("Unable to reach Copernicus Data Space STAC API. You can inspect previously retrieved SQLite records via Load Saved Results.");
    } finally {
      setSatLoading(false);
    }
  }

  async function loadSavedSatelliteItems() {
    hideSatError();
    setSatLoading(true);
    try {
      const res = await fetch(`/api/satellite/saved?_ts=${Date.now()}`, { cache: "no-store" });
      const data = await res.json();
      if (!res.ok) {
        showSatError(data.error || "Could not load cached satellite products.");
        return;
      }
      const items = data.items || [];
      updateSatTelemetry({
        dataSource: "SQLite Local Cache (Previously Retrieved)",
        searchStatus: "Cached Results",
        isCached: true,
      });
      renderSatelliteResults(
        items,
        data.message || `Cached Results: Loaded ${items.length} saved product(s) from SQLite.`,
        true
      );
    } catch (_err) {
      showSatError("Network error while loading SQLite saved results.");
    } finally {
      setSatLoading(false);
    }
  }

  function setupSatelliteExplorer() {
    const form = $("satSearchForm");
    if (!form) return;

    const today = new Date();
    const past = new Date(today.getTime() - 30 * 86400 * 1000);
    if ($("satEndDate") && !$("satEndDate").value) {
      $("satEndDate").value = today.toISOString().slice(0, 10);
    }
    if ($("satStartDate") && !$("satStartDate").value) {
      $("satStartDate").value = past.toISOString().slice(0, 10);
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      await runSatelliteSearch();
    });

    $("satSavedBtn")?.addEventListener("click", loadSavedSatelliteItems);
    $("satErrorLoadSavedBtn")?.addEventListener("click", loadSavedSatelliteItems);
    $("satCloseMetaBtn")?.addEventListener("click", () => {
      $("satMetadataPanel")?.classList.add("hidden");
    });
    $("satPlotFootprintBtn")?.addEventListener("click", () => {
      if (state.selectedSatelliteItem) {
        window.ResQAIMap.plotSentinelFootprint(state.selectedSatelliteItem);
      }
    });
  }

  async function refreshAll(selectId = null) {
    await Promise.all([
      fetchStats(),
      fetchUploads(selectId),
      fetchMapFeatures(),
      fetchSystemStatus(),
      fetchConnectionStatus(),
    ]);
  }

  document.addEventListener("DOMContentLoaded", async () => {
    $("alertClose")?.addEventListener("click", hideAlert);
    setupNav();
    setupSourceSelector();
    setupDropzone();
    setupUploadForm();
    setupHumanVerificationForm();
    setupComparisonControls();
    setupHistoryFilters();
    setupGnssMonitor();
    setupSatelliteExplorer();
    window.ResQAIMap.init(handleMapPin);

    await refreshAll();
    if (state.uploads.length > 0 && !state.selectedUpload) {
      inspectUpload(state.uploads[0]);
    }
  });
})();
