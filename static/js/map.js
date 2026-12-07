// BHESAJ - Interactive Goa Healthcare Network Map (CSP & XSS-safe, resilient tiles + vector basemap)

(function () {
  "use strict";

  var mapEl = document.getElementById("goa-map");
  var dataEl = document.getElementById("facilities-markers-data");
  if (!mapEl || !dataEl) { return; }

  var detailBox = document.getElementById("map-facility-detail");
  var districtSelect = document.getElementById("map-district-filter");
  var typeSelect = document.getElementById("map-type-filter");
  var availSelect = document.getElementById("map-availability-filter");
  var timeSelect = document.getElementById("map-time-preview");
  var searchInput = document.getElementById("map-facility-search");
  var resetBtn = document.getElementById("map-fit-btn");
  var fallbackNotice = document.getElementById("map-tile-fallback");
  var markerCountEl = document.getElementById("map-marker-count");
  var liveClockEl = document.getElementById("map-live-clock");
  var requestsTbody = document.getElementById("medicine-requests-tbody");
  var requestsRefreshBtn = document.getElementById("requests-refresh-btn");
  var csrfMeta = document.querySelector('meta[name="csrf-token"]');
  var csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

  var allMarkers = [];
  try {
    allMarkers = JSON.parse(dataEl.textContent) || [];
  } catch (err) {
    allMarkers = [];
  }
  var currentMarkers = allMarkers.slice();
  var selectedId = currentMarkers.length ? currentMarkers[0].id : null;

  var activeController = null;
  var stockController = null;
  var requestSeq = 0;
  var stockSeq = 0;
  var searchDebounce = null;
  var resizeTimer = null;

  function openStatusBadgeClass(openStatus) {
    if (openStatus === "open_24h") { return "badge-ok"; }
    if (openStatus === "open") { return "badge-info"; }
    return "badge-neutral";
  }

  function requestStatusBadgeClass(status) {
    if (status === "received" || status === "ready_for_pickup") { return "badge-ok"; }
    if (status === "queued_until_open") { return "badge-low"; }
    if (status === "dispatched") { return "badge-info"; }
    return "badge-neutral";
  }

  function getSelectedAtHour() {
    return timeSelect ? timeSelect.value.trim() : "";
  }

  var latestOpenStats = null;

  function formatLiveHMS() {
    if (window.BhesajClock) {
      return window.BhesajClock.formatTimeHMS(new Date());
    }
    var d = new Date();
    var p = function (n) { return n < 10 ? "0" + n : String(n); };
    return p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
  }

  function renderLiveClockText(modeLabel, timeStr, openCnt, openPharm) {
    if (!liveClockEl) { return; }
    liveClockEl.textContent = modeLabel + String(timeStr) + " · " + String(openCnt) + " open (" + String(openPharm) + " pharmacies)";
  }

  function updateKpisAndClock(kpis, effectiveTime) {
    if (!kpis) { return; }
    var elTotal = document.getElementById("fac-stat-total");
    var elPharm = document.getElementById("fac-stat-pharmacies");
    var elOpen = document.getElementById("fac-stat-open");
    var elOpenSub = document.getElementById("fac-stat-open-sub");
    var elCrit = document.getElementById("fac-stat-critical");
    var elAttn = document.getElementById("fac-stat-attention");
    var elHealth = document.getElementById("fac-stat-healthy");
    if (elTotal) { elTotal.textContent = String(kpis.total_facilities); }
    if (elPharm && typeof kpis.pharmacies_count === "number") { elPharm.textContent = String(kpis.pharmacies_count); }
    if (elOpen && typeof kpis.open_now_count === "number") { elOpen.textContent = String(kpis.open_now_count); }
    if (elOpenSub && typeof kpis.open_pharmacies_count === "number") {
      elOpenSub.textContent = String(kpis.open_pharmacies_count) + " pharmacies · " + String(kpis.closed_now_count || 0) + " closed";
    }
    if (elCrit) { elCrit.textContent = String(kpis.critical_facilities); }
    if (elAttn) { elAttn.textContent = String(kpis.attention_facilities); }
    if (elHealth) { elHealth.textContent = String(kpis.healthy_facilities); }

    var openCnt = typeof kpis.open_now_count === "number" ? kpis.open_now_count : (kpis.open_facilities_count || 0);
    var openPharm = typeof kpis.open_pharmacies_count === "number" ? kpis.open_pharmacies_count : 0;
    latestOpenStats = { open: openCnt, pharm: openPharm };

    if (liveClockEl && effectiveTime) {
      var atHour = getSelectedAtHour();
      var modeLabel = atHour ? "Preview " : "Live ";
      var shownTime = atHour ? String(effectiveTime) : formatLiveHMS();
      renderLiveClockText(modeLabel, shownTime, openCnt, openPharm);
    }
  }

  function formatTimestamp(ts) {
    if (!ts) { return ""; }
    return String(ts).replace("T", " ").slice(0, 16);
  }

  function renderRequestsTable(requests) {
    if (!requestsTbody) { return; }
    requestsTbody.replaceChildren();
    if (!Array.isArray(requests) || !requests.length) {
      var emptyRow = document.createElement("tr");
      var emptyCell = document.createElement("td");
      emptyCell.setAttribute("colspan", "6");
      emptyCell.className = "empty";
      emptyCell.textContent = "No medicine requests submitted yet. Select any facility or pharmacy marker on the map to request stock.";
      emptyRow.appendChild(emptyCell);
      requestsTbody.appendChild(emptyRow);
      return;
    }

    requests.forEach(function (req) {
      var tr = document.createElement("tr");
      tr.setAttribute("data-request-id", String(req.id));

      var tdFac = document.createElement("td");
      var facStrong = document.createElement("strong");
      facStrong.textContent = String(req.source_facility_name || "");
      var facSub = document.createElement("div");
      facSub.className = "muted small";
      facSub.textContent = String(req.source_facility_code || "") + " · " + String(req.source_facility_type_label || "");
      tdFac.appendChild(facStrong);
      tdFac.appendChild(facSub);

      var tdMed = document.createElement("td");
      tdMed.textContent = String(req.medicine_name || "") + " (" + String(req.medicine_code || "") + ")";

      var tdQty = document.createElement("td");
      tdQty.className = "num";
      tdQty.textContent = String(req.quantity) + " " + String(req.medicine_unit || "");

      var tdStatus = document.createElement("td");
      var statusBadge = document.createElement("span");
      statusBadge.className = "badge " + requestStatusBadgeClass(req.status);
      statusBadge.textContent = String(req.status_label || req.status || "");
      tdStatus.appendChild(statusBadge);

      var tdWindow = document.createElement("td");
      tdWindow.className = "small";
      if (req.status === "queued_until_open" && req.scheduled_release_at) {
        tdWindow.textContent = "Queued until " + formatTimestamp(req.scheduled_release_at) + " (" + String(req.source_hours_display || "") + ")";
      } else if (req.status === "received" && req.received_at) {
        tdWindow.textContent = "Received " + formatTimestamp(req.received_at);
      } else {
        tdWindow.textContent = String(req.source_hours_display || "");
      }

      var tdActions = document.createElement("td");
      tdActions.className = "request-actions-cell";
      if (req.can_receive) {
        var recBtn = document.createElement("button");
        recBtn.type = "button";
        recBtn.className = "btn btn-primary btn-sm";
        recBtn.setAttribute("data-receive-request", String(req.id));
        recBtn.textContent = "Mark received";
        tdActions.appendChild(recBtn);
      } else if (req.status === "queued_until_open") {
        var waitSpan = document.createElement("span");
        waitSpan.className = "muted small";
        waitSpan.textContent = String(req.source_next_open_label || "Queued until open");
        tdActions.appendChild(waitSpan);
      }
      if (req.can_cancel) {
        var cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "btn btn-light btn-sm";
        cancelBtn.setAttribute("data-cancel-request", String(req.id));
        cancelBtn.textContent = "Cancel";
        tdActions.appendChild(cancelBtn);
      }

      tr.appendChild(tdFac);
      tr.appendChild(tdMed);
      tr.appendChild(tdQty);
      tr.appendChild(tdStatus);
      tr.appendChild(tdWindow);
      tr.appendChild(tdActions);
      requestsTbody.appendChild(tr);
    });
  }

  function loadRequests() {
    if (!requestsTbody) { return; }
    var atHour = getSelectedAtHour();
    var url = "/facilities/api/requests" + (atHour ? "?at_hour=" + encodeURIComponent(atHour) : "");
    fetch(url, {
      method: "GET",
      credentials: "same-origin",
      headers: { "X-Requested-With": "fetch" }
    })
      .then(function (r) {
        if (!r.ok) { throw new Error("HTTP " + r.status); }
        return r.json();
      })
      .then(function (data) {
        if (data && Array.isArray(data.requests)) {
          renderRequestsTable(data.requests);
        }
      })
      .catch(function () {});
  }

  function renderDetailsPanel(item) {
    if (!detailBox) { return; }
    detailBox.replaceChildren();

    if (!item) {
      var emptyMsg = document.createElement("p");
      emptyMsg.className = "muted";
      emptyMsg.textContent = "No matching Goa facilities or pharmacies found. Clear filters to view all locations.";
      detailBox.appendChild(emptyMsg);
      return;
    }

    var badgeClass = item.health_status === "critical" ? "badge-critical"
                   : item.health_status === "warning" ? "badge-low" : "badge-ok";

    var head = document.createElement("div");
    head.className = "panel-header-row";
    var title = document.createElement("h3");
    title.textContent = String(item.name || "");
    var badgeGroup = document.createElement("div");
    badgeGroup.className = "badge-row";

    var openBadge = document.createElement("span");
    openBadge.className = "badge " + openStatusBadgeClass(item.open_status);
    openBadge.textContent = String(item.open_status_label || "");
    badgeGroup.appendChild(openBadge);

    var badge = document.createElement("span");
    badge.className = "badge " + badgeClass;
    badge.textContent = String(item.health_label || "");
    badgeGroup.appendChild(badge);

    head.appendChild(title);
    head.appendChild(badgeGroup);
    detailBox.appendChild(head);

    if (item.image_url && String(item.image_url).indexOf("/static/") === 0) {
      var photo = document.createElement("img");
      photo.className = "map-detail-photo";
      photo.setAttribute("src", String(item.image_url));
      photo.setAttribute("alt", String(item.name || "Goa Pharmacy"));
      photo.setAttribute("loading", "lazy");
      detailBox.appendChild(photo);
    }

    var meta = document.createElement("p");
    meta.className = "muted small";
    meta.textContent = String(item.code || "") + " · " + String(item.town || "") + ", " + String(item.district || "") + " · " + String(item.facility_type || "");
    detailBox.appendChild(meta);

    if (item.address || item.phone || item.email) {
      var contactLine = document.createElement("p");
      contactLine.className = "small";
      var contactParts = [];
      if (item.address) { contactParts.push(String(item.address)); }
      if (item.phone) { contactParts.push("Tel: " + String(item.phone)); }
      if (item.email) { contactParts.push("Email: " + String(item.email)); }
      contactLine.textContent = contactParts.join(" · ");
      detailBox.appendChild(contactLine);
    }

    var hoursLine = document.createElement("p");
    hoursLine.className = "small";
    hoursLine.textContent = "Hours: " + String(item.hours_display || "") + " · " + String(item.next_open_label || "");
    detailBox.appendChild(hoursLine);

    var coords = document.createElement("p");
    coords.className = "muted small";
    coords.textContent = "Ref. coordinates: " + Number(item.latitude).toFixed(4) + " N, " + Number(item.longitude).toFixed(4) + " E";
    detailBox.appendChild(coords);

    var grid = document.createElement("dl");
    grid.className = "detail-grid map-detail-grid";
    var stats = [
      ["Medicines stocked", String(item.medicines_stocked)],
      ["Usable units", Number(item.total_units || 0).toLocaleString("en-US")],
      ["Critical shortages", String(item.critical_alerts)],
      ["Expiry alerts (<=30d)", String(item.expiry_alerts)],
      ["Incoming deliveries", String(item.incoming_deliveries)]
    ];
    stats.forEach(function (pair) {
      var wrap = document.createElement("div");
      var dt = document.createElement("dt");
      dt.textContent = pair[0];
      var dd = document.createElement("dd");
      dd.textContent = pair[1];
      wrap.appendChild(dt);
      wrap.appendChild(dd);
      grid.appendChild(wrap);
    });
    detailBox.appendChild(grid);

    if (Array.isArray(item.missing_medicines) && item.missing_medicines.length) {
      var missBox = document.createElement("div");
      missBox.className = "missing-meds-box";
      var missTitle = document.createElement("div");
      missTitle.className = "small muted";
      missTitle.textContent = "Currently out of stock / not carried (" + String(item.missing_medicines.length) + "):";
      missBox.appendChild(missTitle);
      var missPills = document.createElement("div");
      missPills.className = "missing-med-pills";
      item.missing_medicines.forEach(function (medName) {
        var pill = document.createElement("span");
        pill.className = "missing-med-pill";
        pill.textContent = String(medName);
        missPills.appendChild(pill);
      });
      missBox.appendChild(missPills);
      detailBox.appendChild(missBox);
    }

    var actions = document.createElement("div");
    actions.className = "contact-btn-row";
    if (item.detail_url && String(item.detail_url).charAt(0) === "/") {
      var link = document.createElement("a");
      link.className = "btn btn-primary btn-sm";
      link.setAttribute("href", item.detail_url);
      link.textContent = "Details & medicine stock";
      actions.appendChild(link);
    }
    if (item.phone) {
      var telLink = document.createElement("a");
      telLink.className = "btn btn-light btn-sm";
      telLink.setAttribute("href", "tel:" + String(item.phone).replace(/\s+/g, ""));
      telLink.textContent = "Call";
      actions.appendChild(telLink);
    }
    if (item.email) {
      var mailLink = document.createElement("a");
      mailLink.className = "btn btn-light btn-sm";
      mailLink.setAttribute("href", "mailto:" + String(item.email));
      mailLink.textContent = "Email";
      actions.appendChild(mailLink);
    }
    detailBox.appendChild(actions);

    var reqBox = document.createElement("div");
    reqBox.className = "map-request-box";
    var reqHeading = document.createElement("h4");
    reqHeading.textContent = item.is_open
      ? "Request medicine (Dispatches immediately)"
      : "Request medicine (Closed now - Queued until open)";
    reqBox.appendChild(reqHeading);

    if (!item.is_open) {
      var closedNote = document.createElement("div");
      closedNote.className = "map-request-feedback is-queued";
      closedNote.textContent = String(item.name || "This location") + " is closed right now (" +
        String(item.hours_display || "") + "). Requests placed now queue automatically until " +
        String(item.next_open_label || "opening time") + ", or choose an open 24h pharmacy alternative below.";
      reqBox.appendChild(closedNote);
    }

    var form = document.createElement("form");
    form.className = "map-request-form";
    form.id = "map-medicine-request-form";

    var row = document.createElement("div");
    row.className = "map-request-row";

    var medSelect = document.createElement("select");
    medSelect.id = "map-request-medicine";
    medSelect.setAttribute("aria-label", "Select medicine to request");
    var loadingOpt = document.createElement("option");
    loadingOpt.value = "";
    loadingOpt.textContent = "Loading stocked medicines...";
    medSelect.appendChild(loadingOpt);

    var qtyInput = document.createElement("input");
    qtyInput.type = "number";
    qtyInput.id = "map-request-qty";
    qtyInput.min = "1";
    qtyInput.value = "20";
    qtyInput.setAttribute("aria-label", "Quantity to request");

    row.appendChild(medSelect);
    row.appendChild(qtyInput);
    form.appendChild(row);

    var notesInput = document.createElement("input");
    notesInput.type = "text";
    notesInput.id = "map-request-notes";
    notesInput.placeholder = "Optional clinical / replenishment note";
    notesInput.setAttribute("aria-label", "Request notes");
    form.appendChild(notesInput);

    var submitBtn = document.createElement("button");
    submitBtn.type = "submit";
    submitBtn.className = item.is_open ? "btn btn-primary btn-sm" : "btn btn-light btn-sm";
    submitBtn.textContent = item.is_open
      ? "Request medicine now"
      : "Queue request (" + String(item.next_open_label || "until open") + ")";
    form.appendChild(submitBtn);

    var feedbackEl = document.createElement("div");
    feedbackEl.id = "map-request-feedback";
    feedbackEl.hidden = true;

    reqBox.appendChild(form);
    reqBox.appendChild(feedbackEl);
    detailBox.appendChild(reqBox);

    if (stockController) {
      stockController.abort();
    }
    stockController = new AbortController();
    stockSeq += 1;
    var myStockSeq = stockSeq;
    var atHour = getSelectedAtHour();
    var stockUrl = "/facilities/api/stock/" + encodeURIComponent(String(item.id)) +
                   (atHour ? "?at_hour=" + encodeURIComponent(atHour) : "");

    fetch(stockUrl, {
      method: "GET",
      credentials: "same-origin",
      signal: stockController.signal,
      headers: { "X-Requested-With": "fetch" }
    })
      .then(function (r) {
        if (!r.ok) { throw new Error("HTTP " + r.status); }
        return r.json();
      })
      .then(function (data) {
        if (myStockSeq !== stockSeq) { return; }
        medSelect.replaceChildren();
        var items = (data && Array.isArray(data.items)) ? data.items : [];
        if (!items.length) {
          var noneOpt = document.createElement("option");
          noneOpt.value = "";
          noneOpt.textContent = "No usable stock available";
          medSelect.appendChild(noneOpt);
          submitBtn.disabled = true;
          return;
        }
        items.forEach(function (st) {
          var opt = document.createElement("option");
          opt.value = String(st.medicine_id);
          opt.textContent = String(st.medicine_name) + " (" + Number(st.units).toLocaleString("en-US") + " " + String(st.unit) + ")";
          medSelect.appendChild(opt);
        });
      })
      .catch(function (err) {
        if (err && err.name === "AbortError") { return; }
        if (myStockSeq === stockSeq) {
          medSelect.replaceChildren();
          var errOpt = document.createElement("option");
          errOpt.value = "";
          errOpt.textContent = "Unable to load stock";
          medSelect.appendChild(errOpt);
          submitBtn.disabled = true;
        }
      });

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var medId = Number(medSelect.value);
      var qty = Number(qtyInput.value);
      if (!medId || !qty || qty <= 0) { return; }

      submitBtn.disabled = true;
      var payload = {
        source_facility_id: item.id,
        medicine_id: medId,
        quantity: qty,
        notes: notesInput.value.trim()
      };
      var previewHour = getSelectedAtHour();
      if (previewHour) {
        payload.at_hour = previewHour;
      }

      fetch("/facilities/api/requests", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
          "X-Requested-With": "fetch"
        },
        body: JSON.stringify(payload)
      })
        .then(function (r) {
          return r.json().then(function (body) {
            return { ok: r.ok, body: body };
          });
        })
        .then(function (res) {
          feedbackEl.hidden = false;
          feedbackEl.replaceChildren();
          if (!res.ok) {
            feedbackEl.className = "map-request-feedback is-error";
            feedbackEl.textContent = (res.body && res.body.error) || "Unable to submit medicine request.";
            return;
          }

          var body = res.body || {};
          feedbackEl.className = body.queued ? "map-request-feedback is-queued" : "map-request-feedback is-success";
          var msgP = document.createElement("div");
          msgP.textContent = String(body.message || "Medicine request recorded.");
          feedbackEl.appendChild(msgP);

          if (body.queued && Array.isArray(body.alternatives) && body.alternatives.length) {
            var altTitle = document.createElement("div");
            altTitle.className = "small muted";
            altTitle.textContent = "Nearest open alternatives right now:";
            feedbackEl.appendChild(altTitle);

            var altList = document.createElement("ul");
            altList.className = "alternatives-list";
            body.alternatives.forEach(function (alt) {
              var li = document.createElement("li");
              li.className = "alternative-item";
              var left = document.createElement("div");
              var altStrong = document.createElement("strong");
              altStrong.textContent = String(alt.name || "");
              var altMeta = document.createElement("div");
              altMeta.className = "muted small";
              var distText = alt.distance_km !== null && alt.distance_km !== undefined ? String(alt.distance_km) + " km away · " : "";
              altMeta.textContent = distText + String(alt.open_status_label || "") + " · " + Number(alt.available_units || 0).toLocaleString("en-US") + " units";
              left.appendChild(altStrong);
              left.appendChild(altMeta);

              var pickBtn = document.createElement("button");
              pickBtn.type = "button";
              pickBtn.className = "btn btn-light btn-sm";
              pickBtn.textContent = "Select";
              pickBtn.addEventListener("click", function () {
                selectMarkerById(alt.facility_id);
              });

              li.appendChild(left);
              li.appendChild(pickBtn);
              altList.appendChild(li);
            });
            feedbackEl.appendChild(altList);
          }

          if (window.BhesajToasts) {
            window.BhesajToasts.show(String(body.message || "Request saved."), body.queued ? "info" : "success");
          }
          loadRequests();
        })
        .catch(function () {
          feedbackEl.hidden = false;
          feedbackEl.className = "map-request-feedback is-error";
          feedbackEl.textContent = "Network error while submitting request.";
        })
        .finally(function () {
          submitBtn.disabled = false;
        });
    });
  }

  if (typeof window.L === "undefined") {
    if (fallbackNotice) {
      fallbackNotice.hidden = false;
      fallbackNotice.textContent = "Map library could not be initialized. Use the Goa facility summary details.";
    }
    if (allMarkers.length) {
      renderDetailsPanel(allMarkers[0]);
    }
    return;
  }

  if (L.Icon && L.Icon.Default) {
    L.Icon.Default.imagePath = "/static/vendor/leaflet/images/";
  }

  var map = L.map("goa-map", { zoomControl: true }).setView([15.38, 73.92], 10);

  // Offline-only Goa reference polygon layer (shown only if both live map providers fail)
  var northGoaCoords = [
    [15.79, 73.68], [15.77, 73.85], [15.72, 74.02], [15.62, 74.16],
    [15.51, 74.22], [15.41, 74.15], [15.44, 73.96], [15.45, 73.80],
    [15.50, 73.76], [15.63, 73.73]
  ];
  var southGoaCoords = [
    [15.45, 73.80], [15.44, 73.96], [15.41, 74.15], [15.33, 74.28],
    [15.16, 74.26], [15.02, 74.19], [14.90, 74.05], [14.96, 73.99],
    [15.12, 73.92], [15.27, 73.88], [15.38, 73.78]
  ];
  var baseVectorLayer = L.layerGroup([
    L.polygon(northGoaCoords, {
      color: "#0f766e",
      weight: 1.3,
      opacity: 0.55,
      fillColor: "#14b8a6",
      fillOpacity: 0.14,
      interactive: false
    }),
    L.polygon(southGoaCoords, {
      color: "#0f766e",
      weight: 1.3,
      opacity: 0.55,
      fillColor: "#0d9488",
      fillOpacity: 0.12,
      interactive: false
    })
  ]);

  // Live street map layers: primary OpenStreetMap (with origin Referer), automatic fallback Esri World Street Map
  var tilesLoaded = 0;
  var osmErrors = 0;
  var esriErrors = 0;
  var switchedToEsri = false;

  var osmLayer = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    referrerPolicy: "origin",
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  });

  var esriLayer = L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
    {
      maxZoom: 19,
      attribution: "Tiles &copy; Esri &mdash; Source: Esri, TomTom, GIS User Community"
    }
  );

  function markLiveTilesLoaded() {
    tilesLoaded += 1;
    if (fallbackNotice) { fallbackNotice.hidden = true; }
    if (map.hasLayer(baseVectorLayer)) {
      map.removeLayer(baseVectorLayer);
    }
  }

  osmLayer.on("tileload", markLiveTilesLoaded);
  esriLayer.on("tileload", markLiveTilesLoaded);

  osmLayer.on("tileerror", function () {
    osmErrors += 1;
    if (!switchedToEsri && osmErrors >= 2 && tilesLoaded === 0) {
      switchedToEsri = true;
      if (map.hasLayer(osmLayer)) { map.removeLayer(osmLayer); }
      esriLayer.addTo(map);
    }
  });

  esriLayer.on("tileerror", function () {
    esriErrors += 1;
    if (esriErrors >= 3 && tilesLoaded === 0) {
      if (!map.hasLayer(baseVectorLayer)) { baseVectorLayer.addTo(map); }
      if (fallbackNotice) { fallbackNotice.hidden = false; }
    }
  });

  osmLayer.addTo(map);
  L.control.layers(
    {
      "OpenStreetMap": osmLayer,
      "Esri Street Map": esriLayer
    },
    null,
    { position: "topright" }
  ).addTo(map);

  var markerLayer = L.layerGroup().addTo(map);
  var statusColors = {
    healthy: "#0f766e",
    warning: "#d97706",
    critical: "#dc2626"
  };

  function fitToList(list) {
    if (!list || !list.length) { return; }
    var bounds = list.map(function (item) { return [item.latitude, item.longitude]; });
    if (bounds.length === 1) {
      map.setView(bounds[0], 12);
    } else {
      map.fitBounds(bounds, { padding: [34, 34] });
    }
  }

  function redrawMarkerGraphics(list) {
    markerLayer.clearLayers();
    list.forEach(function (item) {
      var isOpen = item.is_open !== false;
      var color = isOpen ? (statusColors[item.health_status] || "#0f766e") : "#64748b";
      var isSelected = selectedId !== null && item.id === selectedId;
      var marker;

      if (item.is_pharmacy) {
        var pinStateClass = !isOpen ? "is-closed" : (item.is_24_hours ? "is-open-24h" : "is-open");
        var pinSelectedClass = isSelected ? " is-selected" : "";
        var pinLabel = !isOpen ? "Rx Closed" : (item.is_24_hours ? "Rx 24h" : "Rx");
        marker = L.marker([item.latitude, item.longitude], {
          icon: L.divIcon({
            className: "map-pin-pharmacy-wrap",
            html: '<span class="map-pin-pharmacy ' + pinStateClass + pinSelectedClass + '">' + pinLabel + "</span>",
            iconSize: null
          }),
          zIndexOffset: isSelected ? 900 : 600
        });
      } else {
        var baseRadius = item.health_status === "critical" ? 11 : (item.health_status === "warning" ? 9 : 8);
        if (isSelected) {
          L.circleMarker([item.latitude, item.longitude], {
            radius: baseRadius + 6,
            color: "#0b1f33",
            weight: 2,
            opacity: 0.75,
            fillColor: color,
            fillOpacity: 0.16,
            interactive: false
          }).addTo(markerLayer);
        }
        marker = L.circleMarker([item.latitude, item.longitude], {
          radius: baseRadius,
          color: isOpen ? "#ffffff" : "#cbd5e1",
          weight: isOpen ? 2.5 : 2,
          dashArray: isOpen ? null : "3 3",
          fillColor: color,
          fillOpacity: isOpen ? 0.95 : 0.68
        });
      }

      var tipEl = document.createElement("div");
      var tipStrong = document.createElement("strong");
      tipStrong.textContent = String(item.name || "");
      tipEl.appendChild(tipStrong);
      tipEl.appendChild(document.createTextNode(
        " (" + String(item.town || "") + " · " + String(item.facility_type || "") + ") — " +
        String(item.open_status_label || "Open") + " | " + String(item.health_label || "") +
        " | Critical: " + String(item.critical_alerts)
      ));
      marker.bindTooltip(tipEl, { direction: "top" });
      marker.on("click", function () {
        selectedId = item.id;
        redrawMarkerGraphics(currentMarkers);
        renderDetailsPanel(item);
      });
      marker.addTo(markerLayer);
    });
  }

  function selectMarkerById(id) {
    for (var i = 0; i < currentMarkers.length; i++) {
      if (currentMarkers[i].id === id) {
        selectedId = id;
        redrawMarkerGraphics(currentMarkers);
        renderDetailsPanel(currentMarkers[i]);
        map.panTo([currentMarkers[i].latitude, currentMarkers[i].longitude]);
        return;
      }
    }
    if (districtSelect || typeSelect || availSelect || searchInput) {
      if (districtSelect) { districtSelect.value = ""; }
      if (typeSelect) { typeSelect.value = ""; }
      if (availSelect) { availSelect.value = ""; }
      if (searchInput) { searchInput.value = ""; }
      selectedId = id;
      applyFilters();
    }
  }

  function plotMarkers(list, preserveView) {
    currentMarkers = Array.isArray(list) ? list : [];
    if (markerCountEl) {
      var pharmacyCnt = currentMarkers.filter(function (m) { return Boolean(m.is_pharmacy); }).length;
      var centreCnt = currentMarkers.length - pharmacyCnt;
      markerCountEl.textContent = String(currentMarkers.length) + " location(s) shown (" +
        String(centreCnt) + " health " + (centreCnt === 1 ? "centre" : "centres") + " · " +
        String(pharmacyCnt) + (pharmacyCnt === 1 ? " pharmacy" : " pharmacies") + ")";
    }
    if (!currentMarkers.length) {
      selectedId = null;
      markerLayer.clearLayers();
      renderDetailsPanel(null);
      return;
    }

    var selectedItem = null;
    for (var i = 0; i < currentMarkers.length; i++) {
      if (currentMarkers[i].id === selectedId) {
        selectedItem = currentMarkers[i];
        break;
      }
    }
    if (!selectedItem) {
      selectedItem = currentMarkers[0];
      selectedId = selectedItem.id;
    }

    redrawMarkerGraphics(currentMarkers);
    if (!preserveView) {
      fitToList(currentMarkers);
    }
    renderDetailsPanel(selectedItem);
  }

  function localFilter(district, query, facType, avail) {
    var needle = query.toLowerCase();
    return allMarkers.filter(function (m) {
      var okDist = !district || m.district === district;
      var okType = !facType ||
                   (facType === "pharmacy" && m.is_pharmacy) ||
                   (facType === "health_centre" && !m.is_pharmacy) ||
                   m.facility_type_key === facType;
      var okAvail = !avail ||
                    (avail === "open" && m.is_open !== false) ||
                    (avail === "24h" && m.is_24_hours) ||
                    (avail === "closed" && m.is_open === false);
      var okQuery = !needle ||
                    String(m.name || "").toLowerCase().indexOf(needle) !== -1 ||
                    String(m.town || "").toLowerCase().indexOf(needle) !== -1 ||
                    String(m.code || "").toLowerCase().indexOf(needle) !== -1 ||
                    String(m.facility_type || "").toLowerCase().indexOf(needle) !== -1;
      return okDist && okType && okAvail && okQuery;
    });
  }

  function applyFilters(opts) {
    var silent = Boolean(opts && opts.silent === true);
    var district = districtSelect ? districtSelect.value : "";
    var facType = typeSelect ? typeSelect.value : "";
    var avail = availSelect ? availSelect.value : "";
    var atHour = getSelectedAtHour();
    var query = searchInput ? searchInput.value.trim() : "";

    var params = new URLSearchParams();
    if (district) { params.set("district", district); }
    if (facType) { params.set("facility_type", facType); }
    if (avail) { params.set("availability", avail); }
    if (atHour) { params.set("at_hour", atHour); }
    if (query) { params.set("q", query); }
    var qs = params.toString();
    var url = "/facilities/api/markers" + (qs ? "?" + qs : "");

    if (activeController) {
      activeController.abort();
    }
    activeController = new AbortController();
    requestSeq += 1;
    var seq = requestSeq;

    if (!silent) {
      mapEl.classList.add("is-loading");
    }

    fetch(url, {
      method: "GET",
      credentials: "same-origin",
      signal: activeController.signal,
      headers: { "X-Requested-With": "fetch" }
    })
      .then(function (r) {
        if (r.redirected) {
          window.location.assign(r.url);
          return null;
        }
        var ct = (r.headers.get("content-type") || "").toLowerCase();
        if (!r.ok || ct.indexOf("application/json") === -1) {
          throw new Error("HTTP " + r.status);
        }
        return r.json();
      })
      .then(function (data) {
        if (!data || seq !== requestSeq) { return; }
        var markers = data.markers || [];
        var dashFacSelect = document.getElementById("dashboard-facility-filter");
        if (dashFacSelect && dashFacSelect.value) {
          markers = markers.filter(function (m) {
            return String(m.id) === String(dashFacSelect.value);
          });
        }
        updateKpisAndClock(data.kpis, data.effective_time);
        plotMarkers(markers, silent);
        loadRequests();
      })
      .catch(function (err) {
        if (err && err.name === "AbortError") { return; }
        if (!silent && seq === requestSeq) {
          plotMarkers(localFilter(district, query, facType, avail));
        }
      })
      .finally(function () {
        if (!silent && seq === requestSeq) {
          mapEl.classList.remove("is-loading");
        }
      });
  }

  plotMarkers(allMarkers);

  // Ensure Leaflet computes exact viewport dimensions cleanly on initial paint and container resizes
  window.setTimeout(function () { map.invalidateSize(); }, 150);
  window.setTimeout(function () { map.invalidateSize(); fitToList(currentMarkers); }, 450);

  if (typeof window.ResizeObserver === "function") {
    var mapResizeObserver = new window.ResizeObserver(function () {
      if (resizeTimer) { window.clearTimeout(resizeTimer); }
      resizeTimer = window.setTimeout(function () {
        map.invalidateSize();
      }, 100);
    });
    mapResizeObserver.observe(mapEl);
  } else {
    window.addEventListener("resize", function () {
      if (resizeTimer) { window.clearTimeout(resizeTimer); }
      resizeTimer = window.setTimeout(function () {
        map.invalidateSize();
      }, 150);
    });
  }

  if (districtSelect) {
    districtSelect.addEventListener("change", applyFilters);
  }
  if (typeSelect) {
    typeSelect.addEventListener("change", applyFilters);
  }
  if (availSelect) {
    availSelect.addEventListener("change", applyFilters);
  }
  if (timeSelect) {
    timeSelect.addEventListener("change", applyFilters);
  }
  if (searchInput) {
    searchInput.addEventListener("input", function () {
      if (searchDebounce) { window.clearTimeout(searchDebounce); }
      searchDebounce = window.setTimeout(applyFilters, 260);
    });
  }
  if (resetBtn) {
    resetBtn.addEventListener("click", function () {
      if (searchDebounce) { window.clearTimeout(searchDebounce); }
      if (districtSelect || typeSelect || availSelect || timeSelect || searchInput) {
        if (districtSelect) { districtSelect.value = ""; }
        if (typeSelect) { typeSelect.value = ""; }
        if (availSelect) { availSelect.value = ""; }
        if (timeSelect) { timeSelect.value = ""; }
        if (searchInput) { searchInput.value = ""; }
        applyFilters();
      } else {
        fitToList(currentMarkers);
        map.invalidateSize();
      }
    });
  }

  if (requestsRefreshBtn) {
    requestsRefreshBtn.addEventListener("click", loadRequests);
  }
  if (requestsTbody) {
    requestsTbody.addEventListener("click", function (event) {
      var receiveBtn = event.target.closest("[data-receive-request]");
      var cancelBtn = event.target.closest("[data-cancel-request]");
      var actionBtn = receiveBtn || cancelBtn;
      if (!actionBtn) { return; }

      var reqId = receiveBtn
        ? receiveBtn.getAttribute("data-receive-request")
        : cancelBtn.getAttribute("data-cancel-request");
      var action = receiveBtn ? "receive" : "cancel";
      var atHour = getSelectedAtHour();

      actionBtn.disabled = true;
      fetch("/facilities/api/requests/" + encodeURIComponent(reqId) + "/" + action, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
          "X-Requested-With": "fetch"
        },
        body: JSON.stringify(atHour ? { at_hour: atHour } : {})
      })
        .then(function (r) {
          return r.json().then(function (body) { return { ok: r.ok, body: body }; });
        })
        .then(function (res) {
          if (window.BhesajToasts) {
            var msg = (res.body && (res.body.message || res.body.error)) || "Request updated.";
            window.BhesajToasts.show(msg, res.ok ? "success" : "error");
          }
          loadRequests();
        })
        .catch(function () {
          actionBtn.disabled = false;
        });
    });
  }

  // Real-time ticking clock (every second) & silent 15s background sync in live mode.
  if (allMarkers.length) {
    var initOpen = allMarkers.filter(function (m) { return m.is_open !== false; }).length;
    var initPharmOpen = allMarkers.filter(function (m) { return Boolean(m.is_pharmacy) && m.is_open !== false; }).length;
    latestOpenStats = { open: initOpen, pharm: initPharmOpen };
  }
  window.setInterval(function () {
    if (!getSelectedAtHour() && latestOpenStats) {
      renderLiveClockText("Live ", formatLiveHMS(), latestOpenStats.open, latestOpenStats.pharm);
    }
  }, 1000);

  window.setInterval(function () {
    if (document.visibilityState !== "visible") { return; }
    if (window.BhesajUtils && window.BhesajUtils.isUserEditingForm && window.BhesajUtils.isUserEditingForm()) { return; }
    if (!getSelectedAtHour()) {
      applyFilters({ silent: true });
    }
  }, 15000);

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible" && !getSelectedAtHour()) {
      applyFilters({ silent: true });
    }
  });
  document.addEventListener("bhesaj:hour-tick", function () {
    if (!getSelectedAtHour()) {
      applyFilters({ silent: true });
    }
  });

  window.BhesajMap = {
    updateMarkers: function (markers, kpis, effectiveTime, preserveView) {
      allMarkers = Array.isArray(markers) ? markers : [];
      if (kpis || effectiveTime) {
        updateKpisAndClock(kpis, effectiveTime);
      }
      var district = districtSelect ? districtSelect.value : "";
      var facType = typeSelect ? typeSelect.value : "";
      var avail = availSelect ? availSelect.value : "";
      var query = searchInput ? searchInput.value.trim() : "";
      var filtered = (district || facType || avail || query)
        ? localFilter(district, query, facType, avail)
        : allMarkers;
      plotMarkers(filtered, Boolean(preserveView));
      window.setTimeout(function () { map.invalidateSize(); }, 80);
    },
    invalidateSize: function () {
      map.invalidateSize();
    }
  };
})();
