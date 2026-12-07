// BHESAJ - Decision Workspace Dashboard Auto-Filter & Live Refresh (CSP & XSS-safe)

(function () {
  "use strict";

  var form = document.getElementById("dashboard-filter-form");
  var workspaceBody = document.getElementById("dashboard-workspace-body");
  if (!form || !workspaceBody) { return; }

  var facilitySelect = document.getElementById("dashboard-facility-filter");
  var daysSelect = document.getElementById("dashboard-days-filter");
  var resetLink = document.getElementById("dashboard-reset-filters");
  var medSelect = document.getElementById("chart-medicine-select");

  var activeController = null;
  var requestSeq = 0;

  function setText(id, text) {
    var el = document.getElementById(id);
    if (el) { el.textContent = text === null || text === undefined ? "" : String(text); }
  }

  function makeBadge(text, cls) {
    var span = document.createElement("span");
    span.className = "badge " + (cls || "badge-neutral");
    span.textContent = String(text || "");
    return span;
  }

  function severityClass(sev) {
    if (sev === "critical") { return "badge-critical"; }
    if (sev === "warning" || sev === "high") { return "badge-low"; }
    if (sev === "healthy") { return "badge-ok"; }
    return "badge-info";
  }

  function deliveryBadgeInfo(status) {
    if (status === "delayed") { return { label: "Delayed", cls: "badge-critical" }; }
    if (status === "in_transit") { return { label: "In transit", cls: "badge-info" }; }
    if (status === "scheduled") { return { label: "Pending", cls: "badge-neutral" }; }
    if (status === "delivered") { return { label: "Received", cls: "badge-ok" }; }
    if (status === "cancelled") { return { label: "Cancelled", cls: "badge-neutral" }; }
    return { label: String(status || "Unknown"), cls: "badge-neutral" };
  }

  function syncWidgetVisibility(widgets) {
    if (!widgets) { return; }
    var map = {
      ai_summary: "widget-ai-summary",
      priority_actions: "widget-priority-actions",
      analytics: "widget-analytics",
      network_activity: "widget-network-activity",
      redistribution_preview: "widget-redistribution-preview",
      deliveries_preview: "widget-deliveries-preview"
    };
    Object.keys(map).forEach(function (key) {
      var el = document.getElementById(map[key]);
      if (el && key in widgets) {
        el.hidden = !Boolean(widgets[key]);
      }
    });
  }

  function renderAlertsPopover(alerts) {
    var countEl = document.getElementById("notif-badge-count");
    var listEl = document.getElementById("notif-popover-list");
    var items = Array.isArray(alerts) ? alerts : [];
    if (countEl) { countEl.textContent = String(items.length); }
    if (!listEl) { return; }
    listEl.replaceChildren();

    if (!items.length) {
      var emptyP = document.createElement("p");
      emptyP.className = "empty small";
      emptyP.textContent = "No active alerts matching your notification settings.";
      listEl.appendChild(emptyP);
      return;
    }

    items.forEach(function (a) {
      var item = document.createElement("div");
      var sev = a.severity === "critical" || a.severity === "warning" ? a.severity : "info";
      item.className = "alert-item alert-" + sev;

      var head = document.createElement("div");
      head.className = "alert-item-head";
      var strong = document.createElement("strong");
      strong.className = "small";
      strong.textContent = String(a.title || "");
      head.appendChild(strong);
      head.appendChild(makeBadge(a.category || "Alert", severityClass(sev)));
      item.appendChild(head);

      var detail = document.createElement("div");
      detail.className = "small muted";
      detail.appendChild(document.createTextNode(String(a.detail || "") + " "));
      if (a.href && String(a.href).charAt(0) === "/") {
        var link = document.createElement("a");
        link.className = "link-action";
        link.setAttribute("href", a.href);
        link.textContent = "Inspect";
        detail.appendChild(link);
      }
      item.appendChild(detail);
      listEl.appendChild(item);
    });
  }

  function renderAiBriefing(briefing) {
    if (!briefing) { return; }
    var card = document.getElementById("widget-ai-summary");
    if (card) {
      card.classList.remove("ai-briefing-critical", "ai-briefing-warning", "ai-briefing-healthy");
      var sev = briefing.severity || "healthy";
      card.classList.add("ai-briefing-" + sev);
    }

    var sevWrap = document.getElementById("ai-briefing-severity-wrap");
    if (sevWrap) {
      sevWrap.replaceChildren(makeBadge(String(briefing.severity || "healthy").toUpperCase(), severityClass(briefing.severity)));
    }

    setText("ai-briefing-headline", briefing.headline || "");
    setText("ai-briefing-happened", briefing.what_happened || "");
    setText("ai-briefing-matters", briefing.why_it_matters || "");
    setText("ai-briefing-impact", briefing.expected_impact || "");
    setText("ai-briefing-next", briefing.recommended_next_action || "");

    var cta = document.getElementById("ai-briefing-cta");
    if (cta) {
      if (briefing.action_href && String(briefing.action_href).charAt(0) === "/") {
        cta.setAttribute("href", briefing.action_href);
      }
      cta.textContent = String(briefing.action_label || "Explore Analytics");
    }
  }

  function renderPriorityActions(actions) {
    var listEl = document.getElementById("priority-actions-list");
    if (!listEl) { return; }
    listEl.replaceChildren();
    var items = Array.isArray(actions) ? actions : [];
    if (!items.length) {
      var emptyP = document.createElement("p");
      emptyP.className = "empty";
      emptyP.textContent = "No urgent stockout, expiry, or delay actions queued in this scope.";
      listEl.appendChild(emptyP);
      return;
    }

    items.forEach(function (item) {
      var sev = item.severity === "critical" || item.severity === "warning" ? item.severity : "info";
      var article = document.createElement("article");
      article.className = "priority-item priority-" + sev;

      var main = document.createElement("div");
      main.className = "priority-main";

      var metaTop = document.createElement("div");
      metaTop.className = "priority-meta";
      metaTop.appendChild(makeBadge(sev.charAt(0).toUpperCase() + sev.slice(1), severityClass(sev)));
      metaTop.appendChild(makeBadge(item.category || "", "badge-neutral"));
      var title = document.createElement("strong");
      title.textContent = String(item.title || "");
      metaTop.appendChild(title);
      main.appendChild(metaTop);

      var detail = document.createElement("p");
      detail.className = "muted small";
      detail.textContent = String(item.detail || "");
      main.appendChild(detail);
      article.appendChild(main);

      var metaRight = document.createElement("div");
      metaRight.className = "priority-meta";
      metaRight.appendChild(makeBadge(item.metric || "", "badge-info"));
      if (item.href && String(item.href).charAt(0) === "/") {
        var btn = document.createElement("a");
        btn.className = "btn btn-light btn-sm";
        btn.setAttribute("href", item.href);
        btn.textContent = String(item.action_label || "View");
        metaRight.appendChild(btn);
      }
      article.appendChild(metaRight);

      listEl.appendChild(article);
    });
  }

  function renderNetworkActivity(rows) {
    var listEl = document.getElementById("network-activity-list");
    if (!listEl) { return; }
    listEl.replaceChildren();
    var items = Array.isArray(rows) ? rows.slice(0, 8) : [];
    if (!items.length) {
      var emptyP = document.createElement("p");
      emptyP.className = "empty";
      emptyP.textContent = "No inventory audit activity recorded in this scope.";
      listEl.appendChild(emptyP);
      return;
    }

    items.forEach(function (tx) {
      var row = document.createElement("div");
      row.className = "activity-item";

      var left = document.createElement("div");
      var topLine = document.createElement("div");
      topLine.appendChild(makeBadge(tx.type_label || tx.transaction_type || "", "badge-neutral"));
      topLine.appendChild(document.createTextNode(" "));
      var medStrong = document.createElement("strong");
      medStrong.textContent = String(tx.medicine_name || "");
      topLine.appendChild(medStrong);
      topLine.appendChild(document.createTextNode(" "));
      if (tx.href && String(tx.href).charAt(0) === "/") {
        var batchLink = document.createElement("a");
        batchLink.className = "link-action small";
        batchLink.setAttribute("href", tx.href);
        batchLink.textContent = String(tx.batch_number || "");
        topLine.appendChild(batchLink);
      }
      left.appendChild(topLine);

      var sub = document.createElement("div");
      sub.className = "muted small";
      sub.textContent = String(tx.facility_name || "") + " · " + String(tx.actor_name || "") + " · " + String(tx.created_at || "");
      left.appendChild(sub);
      row.appendChild(left);

      var right = document.createElement("div");
      right.className = "num";
      var delta = Number(tx.quantity_change || 0);
      var deltaSpan = document.createElement("span");
      if (delta > 0) {
        deltaSpan.className = "delta-pos";
        deltaSpan.textContent = "+" + delta;
      } else if (delta < 0) {
        deltaSpan.className = "delta-neg";
        deltaSpan.textContent = String(delta);
      } else {
        deltaSpan.className = "muted";
        deltaSpan.textContent = "0";
      }
      right.appendChild(deltaSpan);
      var bal = document.createElement("div");
      bal.className = "muted small";
      bal.textContent = "Bal " + String(tx.new_quantity);
      right.appendChild(bal);
      row.appendChild(right);

      listEl.appendChild(row);
    });
  }

  function renderRedistributionPreview(rows) {
    var box = document.getElementById("redistribution-preview-body");
    if (!box) { return; }
    box.replaceChildren();
    var items = Array.isArray(rows) ? rows.slice(0, 6) : [];
    if (!items.length) {
      var emptyP = document.createElement("p");
      emptyP.className = "empty";
      emptyP.textContent = "No cross-facility surplus/shortage matches in current scope.";
      box.appendChild(emptyP);
      return;
    }

    var wrap = document.createElement("div");
    wrap.className = "table-wrap";
    var table = document.createElement("table");
    var thead = document.createElement("thead");
    var headRow = document.createElement("tr");
    [
      ["Medicine", ""],
      ["Surplus facility", ""],
      ["Shortage facility", ""],
      ["Candidate qty", "num"]
    ].forEach(function (col) {
      var th = document.createElement("th");
      if (col[1]) { th.className = col[1]; }
      th.textContent = col[0];
      headRow.appendChild(th);
    });
    thead.appendChild(headRow);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    items.forEach(function (o) {
      var tr = document.createElement("tr");

      var tdMed = document.createElement("td");
      tdMed.textContent = String(o.medicine_name || "");
      tr.appendChild(tdMed);

      var tdSurplus = document.createElement("td");
      tdSurplus.appendChild(document.createTextNode(String(o.surplus_facility || "") + " "));
      var surSpan = document.createElement("span");
      surSpan.className = "muted small";
      surSpan.textContent = "(" + String(o.surplus_units) + ")";
      tdSurplus.appendChild(surSpan);
      tr.appendChild(tdSurplus);

      var tdShort = document.createElement("td");
      tdShort.appendChild(document.createTextNode(String(o.shortage_facility || "") + " "));
      var shSpan = document.createElement("span");
      shSpan.className = "muted small";
      shSpan.textContent = "(" + String(o.shortage_units) + ")";
      tdShort.appendChild(shSpan);
      tr.appendChild(tdShort);

      var tdQty = document.createElement("td");
      tdQty.className = "num";
      var strong = document.createElement("strong");
      strong.textContent = String(o.suggested_quantity);
      tdQty.appendChild(strong);
      tdQty.appendChild(document.createTextNode(" " + String(o.unit || "unit") + "s"));
      tr.appendChild(tdQty);

      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    box.appendChild(wrap);
  }

  function renderDeliveriesPreview(rows) {
    var box = document.getElementById("deliveries-preview-body");
    if (!box) { return; }
    box.replaceChildren();
    var items = Array.isArray(rows) ? rows : [];
    if (!items.length) {
      var emptyP = document.createElement("p");
      emptyP.className = "empty";
      emptyP.textContent = "No deliveries are scheduled.";
      box.appendChild(emptyP);
      return;
    }

    var wrap = document.createElement("div");
    wrap.className = "table-wrap";
    var table = document.createElement("table");
    var thead = document.createElement("thead");
    var headRow = document.createElement("tr");
    [
      ["Expected", ""],
      ["Facility", ""],
      ["Medicine", ""],
      ["Quantity", "num"],
      ["Supplier", ""],
      ["Status", ""]
    ].forEach(function (col) {
      var th = document.createElement("th");
      if (col[1]) { th.className = col[1]; }
      th.textContent = col[0];
      headRow.appendChild(th);
    });
    thead.appendChild(headRow);
    table.appendChild(thead);

    var tbody = document.createElement("tbody");
    items.forEach(function (d) {
      var tr = document.createElement("tr");

      var tdExp = document.createElement("td");
      tdExp.textContent = String(d.expected_date || "");
      tr.appendChild(tdExp);

      var tdFac = document.createElement("td");
      tdFac.textContent = String(d.facility_name || "");
      tr.appendChild(tdFac);

      var tdMed = document.createElement("td");
      tdMed.textContent = String(d.medicine_name || "");
      tr.appendChild(tdMed);

      var tdQty = document.createElement("td");
      tdQty.className = "num";
      tdQty.textContent = String(d.quantity) + " " + String(d.unit || "unit") + "s";
      tr.appendChild(tdQty);

      var tdSup = document.createElement("td");
      tdSup.textContent = String(d.supplier_name || "");
      tr.appendChild(tdSup);

      var tdStat = document.createElement("td");
      var info = deliveryBadgeInfo(d.status);
      var link = document.createElement("a");
      link.setAttribute("href", "/inventory/deliveries/" + encodeURIComponent(String(d.id)));
      link.appendChild(makeBadge(info.label, info.cls));
      tdStat.appendChild(link);
      tr.appendChild(tdStat);

      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    box.appendChild(wrap);
  }

  function applyDashboardPayload(payload, facId, days, silent) {
    setText("dashboard-scope-label", payload.scope_label || "");
    if (!silent) {
      setText("dashboard-today", payload.today || "");
    }

    if (payload.kpis) {
      setText("stat-facilities", String(payload.kpis.total_facilities || 0));
      setText("stat-medicines", String(payload.kpis.total_medicines || 0));
      setText("stat-units", Number(payload.kpis.total_units || 0).toLocaleString("en-US"));
    }
    setText("stat-low", String(payload.low_stock_count || 0));

    syncWidgetVisibility(payload.widgets);
    renderAlertsPopover(payload.recent_alerts);
    renderAiBriefing(payload.ai_briefing);
    renderPriorityActions(payload.priority_actions);
    renderNetworkActivity(payload.network_activity);
    renderRedistributionPreview(payload.redistribution_opportunities);
    renderDeliveriesPreview(payload.upcoming_deliveries);

    if (medSelect) {
      medSelect.dataset.facilityId = facId || "";
      medSelect.dataset.daysRange = days || "21";
    }

    var dataEl = document.getElementById("dashboard-charts-data");
    if (dataEl && payload.charts) {
      dataEl.textContent = JSON.stringify(payload.charts);
    }

    if (window.BhesajCharts && typeof window.BhesajCharts.drawDashboard === "function" && payload.charts) {
      window.BhesajCharts.drawDashboard(payload.charts, false);
    }

    if (Array.isArray(payload.map_markers)) {
      var markersDataEl = document.getElementById("facilities-markers-data");
      if (markersDataEl) {
        markersDataEl.textContent = JSON.stringify(payload.map_markers);
      }
      if (window.BhesajMap && typeof window.BhesajMap.updateMarkers === "function") {
        window.BhesajMap.updateMarkers(payload.map_markers, payload.kpis, payload.effective_time, Boolean(silent));
      }
    }

    if (window.BhesajClock) {
      setText("dashboard-sync-label", "Synced " + window.BhesajClock.formatTimeHMS(new Date()));
    }

    // If a non-default medicine is selected in the consumption dropdown, refresh its series for the new scope.
    if (medSelect && payload.charts && payload.charts.consumption_series &&
        String(medSelect.value) !== String(payload.charts.consumption_series.medicine_id)) {
      medSelect.dispatchEvent(new Event("change"));
    }
  }

  function fetchDashboardUpdate(opts) {
    var options = opts || {};
    var silent = Boolean(options.silent);
    var facId = facilitySelect ? facilitySelect.value : "";
    var days = daysSelect ? daysSelect.value : (form.dataset.defaultDays || "21");
    var timePreviewEl = document.getElementById("map-time-preview");
    var atHour = timePreviewEl ? timePreviewEl.value.trim() : "";

    var params = new URLSearchParams();
    if (facId) { params.set("facility_id", facId); }
    if (days) { params.set("days", days); }
    if (atHour) { params.set("at_hour", atHour); }
    var qs = params.toString();

    var apiUrl = "/api/dashboard/charts" + (qs ? "?" + qs : "");
    var pageUrl = (form.getAttribute("action") || "/dashboard") + (qs ? "?" + qs : "");

    if (activeController) {
      activeController.abort();
    }
    activeController = new AbortController();
    requestSeq += 1;
    var seq = requestSeq;

    if (!silent) {
      workspaceBody.classList.add("is-loading");
      workspaceBody.setAttribute("aria-busy", "true");
    }

    fetch(apiUrl, {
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
        if (ct.indexOf("application/json") === -1) {
          throw new Error("Unexpected response from server.");
        }
        return r.json().then(function (data) {
          if (!r.ok) {
            throw new Error((data && (data.error || data.message)) || ("HTTP " + r.status));
          }
          return data;
        });
      })
      .then(function (payload) {
        if (!payload || seq !== requestSeq) { return; }
        applyDashboardPayload(payload, facId, days, silent);
        if (!silent) {
          window.history.replaceState(null, "", pageUrl);
        }
      })
      .catch(function (err) {
        if (err && err.name === "AbortError") { return; }
        if (!silent && window.BhesajToasts) {
          window.BhesajToasts.show((err && err.message) || "Unable to refresh dashboard.", "error");
        }
      })
      .finally(function () {
        if (!silent && seq === requestSeq) {
          workspaceBody.classList.remove("is-loading");
          workspaceBody.removeAttribute("aria-busy");
        }
      });
  }

  if (facilitySelect) {
    facilitySelect.addEventListener("change", function () { fetchDashboardUpdate(); });
  }
  if (daysSelect) {
    daysSelect.addEventListener("change", function () { fetchDashboardUpdate(); });
  }
  var timePreviewSelect = document.getElementById("map-time-preview");
  if (timePreviewSelect) {
    timePreviewSelect.addEventListener("change", function () { fetchDashboardUpdate({ silent: true }); });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    fetchDashboardUpdate();
  });

  if (resetLink) {
    resetLink.addEventListener("click", function (event) {
      event.preventDefault();
      if (facilitySelect) { facilitySelect.value = ""; }
      if (daysSelect) {
        daysSelect.value = form.dataset.defaultDays || "21";
      }
      fetchDashboardUpdate();
    });
  }

  // Real-time background refresh every 15s, on tab return, and on hour boundary transitions.
  window.setInterval(function () {
    if (document.visibilityState !== "visible") { return; }
    if (window.BhesajUtils && window.BhesajUtils.isUserEditingForm && window.BhesajUtils.isUserEditingForm()) { return; }
    var atHour = timePreviewSelect ? timePreviewSelect.value.trim() : "";
    if (!atHour) {
      fetchDashboardUpdate({ silent: true });
    }
  }, 15000);

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") {
      fetchDashboardUpdate({ silent: true });
    }
  });
  document.addEventListener("bhesaj:hour-tick", function () {
    fetchDashboardUpdate({ silent: true });
  });
})();
