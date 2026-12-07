// BHESAJ - Public Goa Portal: Interactive Map, Medicine Search & Contact Admin (CSP & XSS-safe)

(function () {
  "use strict";

  var navToggle = document.getElementById("pub-nav-toggle");
  var navMenu = document.getElementById("pub-nav-menu");
  if (navToggle && navMenu) {
    navToggle.addEventListener("click", function () {
      var open = navMenu.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
    navMenu.addEventListener("click", function (event) {
      if (event.target.closest("a")) {
        navMenu.classList.remove("is-open");
        navToggle.setAttribute("aria-expanded", "false");
      }
    });
  }

  var mapEl = document.getElementById("public-goa-map");
  var dataEl = document.getElementById("public-markers-data");
  var csrfMeta = document.querySelector('meta[name="csrf-token"]');
  var csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

  // ---- 1. Public Goa Map ----------------------------------------------------
  var detailBox = document.getElementById("public-map-detail");
  var countEl = document.getElementById("pub-map-count");
  var clockEl = document.getElementById("pub-map-clock");
  var searchEl = document.getElementById("pub-map-search");
  var distEl = document.getElementById("pub-map-district");
  var typeEl = document.getElementById("pub-map-type");
  var availEl = document.getElementById("pub-map-avail");
  var hourEl = document.getElementById("pub-map-hour");
  var fitBtn = document.getElementById("pub-map-fit");
  var fallbackNotice = document.getElementById("pub-tile-fallback");

  var allMarkers = [];
  if (dataEl) {
    try {
      allMarkers = JSON.parse(dataEl.textContent) || [];
    } catch (err) {
      allMarkers = [];
    }
  }
  var currentMarkers = allMarkers.slice();
  var selectedId = currentMarkers.length ? currentMarkers[0].id : null;
  var mapInstance = null;
  var markerLayer = null;
  var mapController = null;
  var mapSeq = 0;

  function openBadgeClass(openStatus) {
    if (openStatus === "open_24h") { return "badge-ok"; }
    if (openStatus === "open") { return "badge-info"; }
    return "badge-neutral";
  }

  function renderPublicDetail(item) {
    if (!detailBox) { return; }
    detailBox.replaceChildren();
    if (!item) {
      var p = document.createElement("p");
      p.className = "muted small";
      p.textContent = "No Goa pharmacies or centres matched your filters.";
      detailBox.appendChild(p);
      return;
    }

    var head = document.createElement("div");
    head.className = "panel-header-row";
    var h3 = document.createElement("h3");
    h3.textContent = String(item.name || "");
    var badge = document.createElement("span");
    badge.className = "badge " + openBadgeClass(item.open_status);
    badge.textContent = String(item.open_status_label || "");
    head.appendChild(h3);
    head.appendChild(badge);
    detailBox.appendChild(head);

    if (item.image_url && String(item.image_url).indexOf("/static/") === 0) {
      var img = document.createElement("img");
      img.className = "map-detail-photo";
      img.setAttribute("src", String(item.image_url));
      img.setAttribute("alt", String(item.name || ""));
      img.setAttribute("loading", "lazy");
      detailBox.appendChild(img);
    }

    var meta = document.createElement("p");
    meta.className = "muted small";
    meta.textContent = String(item.code || "") + " · " + String(item.town || "") + ", " + String(item.district || "") + " · " + String(item.facility_type || "");
    detailBox.appendChild(meta);

    var hrs = document.createElement("p");
    hrs.className = "small";
    hrs.textContent = "Hours: " + String(item.hours_display || "") + " · " + String(item.next_open_label || "");
    detailBox.appendChild(hrs);

    if (item.address || item.phone || item.email) {
      var contact = document.createElement("p");
      contact.className = "small";
      var parts = [];
      if (item.address) { parts.push(String(item.address)); }
      if (item.phone) { parts.push("Tel: " + String(item.phone)); }
      if (item.email) { parts.push("Email: " + String(item.email)); }
      contact.textContent = parts.join(" · ");
      detailBox.appendChild(contact);
    }

    var stockedLine = document.createElement("p");
    stockedLine.className = "muted small";
    stockedLine.textContent = "Stocked medicines tracked: " + String(item.medicines_stocked || 0) + " / 15";
    detailBox.appendChild(stockedLine);

    if (Array.isArray(item.missing_medicines) && item.missing_medicines.length) {
      var missBox = document.createElement("div");
      missBox.className = "missing-meds-box";
      var missTitle = document.createElement("div");
      missTitle.className = "small muted";
      missTitle.textContent = "Out of stock here (" + String(item.missing_medicines.length) + "):";
      missBox.appendChild(missTitle);
      var pills = document.createElement("div");
      pills.className = "missing-med-pills";
      item.missing_medicines.forEach(function (name) {
        var sp = document.createElement("span");
        sp.className = "missing-med-pill";
        sp.textContent = String(name);
        pills.appendChild(sp);
      });
      missBox.appendChild(pills);
      detailBox.appendChild(missBox);
    }

    var btnRow = document.createElement("div");
    btnRow.className = "contact-btn-row";
    if (item.phone) {
      var callA = document.createElement("a");
      callA.className = "btn btn-primary btn-sm";
      callA.setAttribute("href", "tel:" + String(item.phone).replace(/\s+/g, ""));
      callA.textContent = "Call " + String(item.phone);
      btnRow.appendChild(callA);
    }
    if (item.email) {
      var mailA = document.createElement("a");
      mailA.className = "btn btn-light btn-sm";
      mailA.setAttribute("href", "mailto:" + String(item.email));
      mailA.textContent = "Email";
      btnRow.appendChild(mailA);
    }
    var applyA = document.createElement("a");
    applyA.className = "btn btn-light btn-sm";
    applyA.setAttribute("href", "/apply-manager?facility_id=" + encodeURIComponent(String(item.id || "")));
    applyA.textContent = "Request manager access";
    btnRow.appendChild(applyA);
    detailBox.appendChild(btnRow);
  }

  function redrawPublicMarkers(list) {
    if (!markerLayer) { return; }
    markerLayer.clearLayers();
    list.forEach(function (item) {
      var isOpen = item.is_open !== false;
      var isSelected = selectedId !== null && item.id === selectedId;
      var marker;
      if (item.is_pharmacy) {
        var pinClass = !isOpen ? "is-closed" : (item.is_24_hours ? "is-open-24h" : "is-open");
        var selClass = isSelected ? " is-selected" : "";
        var label = !isOpen ? "Rx Closed" : (item.is_24_hours ? "Rx 24h" : "Rx");
        marker = L.marker([item.latitude, item.longitude], {
          icon: L.divIcon({
            className: "map-pin-pharmacy-wrap",
            html: '<span class="map-pin-pharmacy ' + pinClass + selClass + '">' + label + "</span>",
            iconSize: null
          }),
          zIndexOffset: isSelected ? 900 : 600
        });
      } else {
        marker = L.circleMarker([item.latitude, item.longitude], {
          radius: 9,
          color: isOpen ? "#ffffff" : "#cbd5e1",
          weight: 2.5,
          fillColor: isOpen ? "#0f766e" : "#64748b",
          fillOpacity: isOpen ? 0.92 : 0.68
        });
      }
      var tip = document.createElement("div");
      var strong = document.createElement("strong");
      strong.textContent = String(item.name || "");
      tip.appendChild(strong);
      tip.appendChild(document.createTextNode(
        " (" + String(item.town || "") + ") — " + String(item.open_status_label || "")
      ));
      marker.bindTooltip(tip, { direction: "top" });
      marker.on("click", function () {
        selectedId = item.id;
        redrawPublicMarkers(currentMarkers);
        renderPublicDetail(item);
      });
      marker.addTo(markerLayer);
    });
  }

  function fitPublicMap(list) {
    if (!mapInstance || !list || !list.length) { return; }
    var bounds = list.map(function (m) { return [m.latitude, m.longitude]; });
    if (bounds.length === 1) {
      mapInstance.setView(bounds[0], 13);
    } else {
      mapInstance.fitBounds(bounds, { padding: [30, 30] });
    }
  }

  function plotPublicMarkers(list, preserveView) {
    currentMarkers = Array.isArray(list) ? list : [];
    if (countEl) {
      var phmCnt = currentMarkers.filter(function (m) { return Boolean(m.is_pharmacy); }).length;
      countEl.textContent = String(currentMarkers.length) + " location(s) shown (" +
        String(currentMarkers.length - phmCnt) + " centres · " + String(phmCnt) + " pharmacies)";
    }
    if (!currentMarkers.length) {
      selectedId = null;
      if (markerLayer) { markerLayer.clearLayers(); }
      renderPublicDetail(null);
      return;
    }
    var match = null;
    for (var i = 0; i < currentMarkers.length; i++) {
      if (currentMarkers[i].id === selectedId) {
        match = currentMarkers[i];
        break;
      }
    }
    if (!match) {
      match = currentMarkers[0];
      selectedId = match.id;
    }
    redrawPublicMarkers(currentMarkers);
    if (!preserveView) {
      fitPublicMap(currentMarkers);
    }
    renderPublicDetail(match);
  }

  var latestPubOpenCount = null;
  function formatPubHMS() {
    if (window.BhesajClock) { return window.BhesajClock.formatTimeHMS(new Date()); }
    var d = new Date();
    var p = function (n) { return n < 10 ? "0" + n : String(n); };
    return p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
  }

  function updatePublicCounters(kpis, effectiveTime) {
    if (!kpis) { return; }
    latestPubOpenCount = kpis.open_now_count;
    var elPhm = document.getElementById("pub-stat-pharmacies");
    var elOpenPhm = document.getElementById("pub-stat-open-pharmacies");
    var elOpenSub = document.getElementById("pub-stat-open-sub");
    var elHeroOpen = document.getElementById("pub-hero-open-count");
    var el24h = document.getElementById("pub-stat-24h");
    var elCentres = document.getElementById("pub-stat-centres");
    if (elPhm) { elPhm.textContent = String(kpis.total_pharmacies); }
    if (elOpenPhm) { elOpenPhm.textContent = String(kpis.open_pharmacies_count); }
    if (elOpenSub) { elOpenSub.textContent = String(kpis.closed_pharmacies_count) + " closed · auto-queued after hours"; }
    if (elHeroOpen) { elHeroOpen.textContent = String(kpis.open_pharmacies_count); }
    if (el24h) { el24h.textContent = String(kpis.open_24h_pharmacies); }
    if (elCentres) { elCentres.textContent = String(kpis.total_centres); }

    if (clockEl && effectiveTime) {
      var preview = hourEl && hourEl.value;
      clockEl.textContent = (preview ? "Preview " + String(effectiveTime) : "Live " + formatPubHMS()) +
        " · " + String(kpis.open_now_count) + " open";
    }
    var searchClockEl = document.getElementById("pub-search-clock");
    if (searchClockEl && effectiveTime) {
      searchClockEl.textContent = "Network time: " + (hourEl && hourEl.value ? String(effectiveTime) : formatPubHMS());
    }
  }

  function refreshPublicMap(opts) {
    var silent = Boolean(opts && opts.silent === true);
    var params = new URLSearchParams();
    if (distEl && distEl.value) { params.set("district", distEl.value); }
    if (typeEl && typeEl.value) { params.set("facility_type", typeEl.value); }
    if (availEl && availEl.value) { params.set("availability", availEl.value); }
    if (hourEl && hourEl.value) { params.set("at_hour", hourEl.value); }
    if (searchEl && searchEl.value.trim()) { params.set("q", searchEl.value.trim()); }

    if (mapController) { mapController.abort(); }
    mapController = new AbortController();
    mapSeq += 1;
    var seq = mapSeq;

    fetch("/api/public/map" + (params.toString() ? "?" + params.toString() : ""), {
      method: "GET",
      signal: mapController.signal
    })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (!data || seq !== mapSeq) { return; }
        updatePublicCounters(data.kpis, data.effective_time);
        plotPublicMarkers(data.markers || [], silent);
      })
      .catch(function () {});
  }

  if (mapEl && typeof window.L !== "undefined") {
    mapInstance = L.map("public-goa-map", { zoomControl: true }).setView([15.38, 73.92], 10);
    var tilesLoaded = 0;
    var osmErrors = 0;
    var esriErrors = 0;
    var switched = false;

    var osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      referrerPolicy: "origin",
      maxZoom: 19
    });
    var esri = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}", {
      attribution: "Tiles &copy; Esri",
      maxZoom: 19
    });
    var vectorGoa = L.layerGroup([
      L.polygon([[15.79, 73.68], [15.77, 73.85], [15.72, 74.02], [15.62, 74.16], [15.41, 74.15], [15.45, 73.80]], {
        color: "#0f766e", weight: 1.3, opacity: 0.55, fillColor: "#14b8a6", fillOpacity: 0.14, interactive: false
      }),
      L.polygon([[15.45, 73.80], [15.41, 74.15], [15.33, 74.28], [14.90, 74.05], [15.10, 73.88]], {
        color: "#0f766e", weight: 1.3, opacity: 0.55, fillColor: "#0d9488", fillOpacity: 0.12, interactive: false
      })
    ]);
    function markTilesLoaded() {
      tilesLoaded += 1;
      if (fallbackNotice) { fallbackNotice.hidden = true; }
      if (mapInstance.hasLayer(vectorGoa)) { mapInstance.removeLayer(vectorGoa); }
    }
    osm.on("tileload", markTilesLoaded);
    esri.on("tileload", markTilesLoaded);
    osm.on("tileerror", function () {
      osmErrors += 1;
      if (!switched && osmErrors >= 2 && tilesLoaded === 0) {
        switched = true;
        if (mapInstance.hasLayer(osm)) { mapInstance.removeLayer(osm); }
        esri.addTo(mapInstance);
      }
    });
    esri.on("tileerror", function () {
      esriErrors += 1;
      if (esriErrors >= 3 && tilesLoaded === 0) {
        if (!mapInstance.hasLayer(vectorGoa)) { vectorGoa.addTo(mapInstance); }
        if (fallbackNotice) { fallbackNotice.hidden = false; }
      }
    });

    osm.addTo(mapInstance);
    L.control.layers({ "OpenStreetMap": osm, "Esri Street Map": esri }, null, { position: "topright" }).addTo(mapInstance);
    markerLayer = L.layerGroup().addTo(mapInstance);
    plotPublicMarkers(allMarkers);

    window.setTimeout(function () { mapInstance.invalidateSize(); }, 180);
    window.setTimeout(function () { mapInstance.invalidateSize(); fitPublicMap(currentMarkers); }, 450);

    [distEl, typeEl, availEl, hourEl].forEach(function (el) {
      if (el) { el.addEventListener("change", refreshPublicMap); }
    });
    var debounceTimer = null;
    if (searchEl) {
      searchEl.addEventListener("input", function () {
        if (debounceTimer) { window.clearTimeout(debounceTimer); }
        debounceTimer = window.setTimeout(refreshPublicMap, 250);
      });
    }
    if (fitBtn) {
      fitBtn.addEventListener("click", function () {
        if (searchEl) { searchEl.value = ""; }
        if (distEl) { distEl.value = ""; }
        if (typeEl) { typeEl.value = ""; }
        if (availEl) { availEl.value = ""; }
        if (hourEl) { hourEl.value = ""; }
        refreshPublicMap();
      });
    }
  } else if (allMarkers.length) {
    renderPublicDetail(allMarkers[0]);
  }

  // ---- 2. Public Medicine Finder --------------------------------------------
  var medForm = document.getElementById("public-medicine-search-form");
  var medInput = document.getElementById("pub-med-q");
  var medTown = document.getElementById("pub-med-town");
  var medAvail = document.getElementById("pub-med-avail");
  var medResults = document.getElementById("public-medicine-results");

  function renderMedicineSearchResults(payload) {
    if (!medResults) { return; }
    medResults.replaceChildren();
    var matches = (payload && Array.isArray(payload.matched_medicines)) ? payload.matched_medicines : [];
    if (!matches.length) {
      var empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "No matching catalog medicine found. Try Paracetamol, Insulin, Amoxicillin, Cetirizine, or ORS.";
      medResults.appendChild(empty);
      return;
    }

    matches.forEach(function (item) {
      var panel = document.createElement("div");
      panel.className = "panel";

      var head = document.createElement("div");
      head.className = "panel-header-row";
      var h3 = document.createElement("h3");
      h3.textContent = String(item.name) + " (" + String(item.code) + ") — " + String(item.carrying_count) + " pharmacy/pharmacies stocking";
      var miss = document.createElement("span");
      miss.className = "badge badge-neutral";
      miss.textContent = String(item.not_carrying_count) + " do not carry";
      head.appendChild(h3);
      head.appendChild(miss);
      panel.appendChild(head);

      var list = Array.isArray(item.pharmacies) ? item.pharmacies : [];
      if (!list.length) {
        var none = document.createElement("p");
        none.className = "empty";
        none.textContent = "No pharmacies matching your filters currently stock this medicine.";
        panel.appendChild(none);
        medResults.appendChild(panel);
        return;
      }

      var grid = document.createElement("div");
      grid.className = "pharmacy-directory-grid";
      list.slice(0, 9).forEach(function (p) {
        var card = document.createElement("article");
        card.className = "facility-card";

        if (p.image_url && String(p.image_url).indexOf("/static/") === 0) {
          var thumb = document.createElement("img");
          thumb.className = "facility-card-photo";
          thumb.setAttribute("src", String(p.image_url));
          thumb.setAttribute("alt", String(p.name || ""));
          thumb.setAttribute("loading", "lazy");
          card.appendChild(thumb);
        }

        var top = document.createElement("div");
        top.className = "facility-card-top";
        var left = document.createElement("div");
        var strong = document.createElement("strong");
        strong.textContent = String(p.name || "");
        var sub1 = document.createElement("div");
        sub1.className = "muted small";
        sub1.textContent = String(p.town || "") + " · " + String(p.hours_display || "");
        var sub2 = document.createElement("div");
        sub2.className = "muted small";
        sub2.textContent = String(p.address || "");
        left.appendChild(strong);
        left.appendChild(sub1);
        left.appendChild(sub2);

        var obadge = document.createElement("span");
        obadge.className = "badge " + openBadgeClass(p.open_status);
        obadge.textContent = String(p.open_status_label || "");
        top.appendChild(left);
        top.appendChild(obadge);
        card.appendChild(top);

        var row = document.createElement("div");
        row.className = "contact-btn-row";
        if (p.phone) {
          var telA = document.createElement("a");
          telA.className = "btn btn-light btn-sm";
          telA.setAttribute("href", "tel:" + String(p.phone).replace(/\s+/g, ""));
          telA.textContent = "Call " + String(p.phone);
          row.appendChild(telA);
        }
        if (p.email) {
          var emailA = document.createElement("a");
          emailA.className = "btn btn-light btn-sm";
          emailA.setAttribute("href", "mailto:" + String(p.email));
          emailA.textContent = "Email";
          row.appendChild(emailA);
        }
        var sbadge = document.createElement("span");
        sbadge.className = "badge " + (p.stock_status === "Low stock" ? "badge-low" : "badge-ok");
        sbadge.textContent = String(p.stock_status || "In stock");
        row.appendChild(sbadge);

        var locateBtn = document.createElement("button");
        locateBtn.type = "button";
        locateBtn.className = "btn btn-primary btn-sm";
        locateBtn.setAttribute("data-pub-locate-id", String(p.id));
        locateBtn.textContent = "Locate on map";
        row.appendChild(locateBtn);

        card.appendChild(row);
        grid.appendChild(card);
      });
      panel.appendChild(grid);
      medResults.appendChild(panel);
    });
  }

  function locateFacilityOnMap(facilityId) {
    var targetId = Number(facilityId);
    if (!targetId) { return; }
    var targetPool = currentMarkers.length ? currentMarkers : allMarkers;
    var match = null;
    for (var i = 0; i < targetPool.length; i++) {
      if (targetPool[i].id === targetId) {
        match = targetPool[i];
        break;
      }
    }
    if (!match) {
      for (var j = 0; j < allMarkers.length; j++) {
        if (allMarkers[j].id === targetId) {
          match = allMarkers[j];
          currentMarkers = allMarkers.slice();
          break;
        }
      }
    }
    if (match) {
      selectedId = match.id;
      redrawPublicMarkers(currentMarkers);
      renderPublicDetail(match);
      if (mapInstance) {
        mapInstance.setView([match.latitude, match.longitude], 14);
      }
    }
    var liveMapEl = document.getElementById("live-map");
    if (liveMapEl && typeof liveMapEl.scrollIntoView === "function") {
      liveMapEl.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function runMedicineSearch() {
    if (!medInput) { return; }
    var q = medInput.value.trim();
    if (!q) { return; }
    var params = new URLSearchParams();
    params.set("q", q);
    if (medTown && medTown.value) { params.set("town", medTown.value); }
    if (medAvail && medAvail.value) { params.set("availability", medAvail.value); }
    if (hourEl && hourEl.value) { params.set("at_hour", hourEl.value); }

    fetch("/api/public/medicine-search?" + params.toString(), { method: "GET" })
      .then(function (r) { return r.json(); })
      .then(function (payload) { renderMedicineSearchResults(payload); })
      .catch(function () {});
  }

  if (medForm) {
    medForm.addEventListener("submit", function (event) {
      event.preventDefault();
      runMedicineSearch();
    });
  }
  var heroSearchForm = document.getElementById("pub-hero-search-form");
  var heroSearchInput = document.getElementById("pub-hero-q");
  if (heroSearchForm && heroSearchInput && medInput) {
    heroSearchForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var q = heroSearchInput.value.trim();
      medInput.value = q;
      var finderEl = document.getElementById("find-medicine");
      if (finderEl && typeof finderEl.scrollIntoView === "function") {
        finderEl.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      if (q) {
        runMedicineSearch();
      } else {
        medInput.focus();
      }
    });
  }

  document.addEventListener("click", function (event) {
    var locateTrigger = event.target.closest("[data-pub-locate-id]");
    if (locateTrigger) {
      locateFacilityOnMap(locateTrigger.getAttribute("data-pub-locate-id"));
      return;
    }
    var chip = event.target.closest("[data-pub-med-chip]");
    if (!chip || !medInput) { return; }
    var val = chip.getAttribute("data-pub-med-chip") || "";
    medInput.value = val;
    if (heroSearchInput) { heroSearchInput.value = val; }
    var finderEl = document.getElementById("find-medicine");
    if (finderEl && typeof finderEl.scrollIntoView === "function") {
      finderEl.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    runMedicineSearch();
  });

  // ---- 3. Public Contact Admin Form -----------------------------------------
  var contactForm = document.getElementById("public-contact-admin-form");
  var contactFeedback = document.getElementById("public-contact-feedback");
  if (contactForm) {
    contactForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var submitBtn = contactForm.querySelector('button[type="submit"]');
      if (submitBtn) { submitBtn.disabled = true; }
      var payload = {
        sender_name: (document.getElementById("contact-sender-name") || {}).value || "",
        sender_email: (document.getElementById("contact-sender-email") || {}).value || "",
        sender_phone: (document.getElementById("contact-sender-phone") || {}).value || "",
        subject: (document.getElementById("contact-admin-subject") || {}).value || "",
        message: (document.getElementById("contact-admin-message") || {}).value || ""
      };
      fetch("/contact-admin", {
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
          return r.json().then(function (body) { return { ok: r.ok, body: body }; });
        })
        .then(function (res) {
          if (!contactFeedback) { return; }
          contactFeedback.hidden = false;
          if (!res.ok) {
            contactFeedback.className = "map-request-feedback is-error";
            contactFeedback.textContent = (res.body && res.body.error) || "Please verify your message details.";
            return;
          }
          contactFeedback.className = "map-request-feedback is-success";
          contactFeedback.textContent = (res.body && res.body.message) || "Message sent to Administrator.";
          contactForm.reset();
        })
        .catch(function () {
          if (contactFeedback) {
            contactFeedback.hidden = false;
            contactFeedback.className = "map-request-feedback is-error";
            contactFeedback.textContent = "Network error while sending message.";
          }
        })
        .finally(function () {
          if (submitBtn) { submitBtn.disabled = false; }
        });
    });
  }
  if (allMarkers.length) {
    latestPubOpenCount = allMarkers.filter(function (m) { return m.is_open !== false; }).length;
  }
  window.setInterval(function () {
    var preview = hourEl && hourEl.value;
    if (preview) { return; }
    var hms = formatPubHMS();
    if (clockEl && latestPubOpenCount !== null) {
      clockEl.textContent = "Live " + hms + " · " + String(latestPubOpenCount) + " open";
    }
    var searchClockEl = document.getElementById("pub-search-clock");
    if (searchClockEl) {
      searchClockEl.textContent = "Network time: " + hms;
    }
  }, 1000);

  window.setInterval(function () {
    if (document.visibilityState !== "visible") { return; }
    if (window.BhesajUtils && window.BhesajUtils.isUserEditingForm && window.BhesajUtils.isUserEditingForm()) { return; }
    if (!hourEl || !hourEl.value) {
      refreshPublicMap({ silent: true });
    }
  }, 20000);

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible" && (!hourEl || !hourEl.value)) {
      refreshPublicMap({ silent: true });
    }
  });
  document.addEventListener("bhesaj:hour-tick", function () {
    if (!hourEl || !hourEl.value) {
      refreshPublicMap({ silent: true });
    }
  });
})();
