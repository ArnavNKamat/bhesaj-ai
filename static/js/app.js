// BHESAJ - Core UI Shell, Theme/Density, Auto-Filter Engine & Progressive Enhancements
document.documentElement.classList.add("js-enabled");

(function () {
  "use strict";

  function getCsrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  function toastsEnabled() {
    var meta = document.querySelector('meta[name="user-toasts"]');
    return !meta || meta.getAttribute("content") !== "0";
  }

  function showToast(message, type, durationMs) {
    if (!message || !toastsEnabled()) { return; }
    var container = document.getElementById("toast-container");
    if (!container) { return; }

    var toast = document.createElement("div");
    toast.className = "toast toast-" + (type || "info");
    toast.setAttribute("role", "status");

    var textSpan = document.createElement("span");
    textSpan.textContent = String(message);

    var closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "toast-close";
    closeBtn.setAttribute("aria-label", "Dismiss notification");
    closeBtn.textContent = "x";

    function removeToast() {
      if (toast.parentNode) { toast.parentNode.removeChild(toast); }
    }
    closeBtn.addEventListener("click", removeToast);

    toast.appendChild(textSpan);
    toast.appendChild(closeBtn);
    container.appendChild(toast);

    var ttl = typeof durationMs === "number" ? durationMs : 4200;
    if (ttl > 0) {
      window.setTimeout(removeToast, ttl);
    }
  }

  window.BhesajToasts = { show: showToast };

  function fetchJson(url, options) {
    var opts = Object.assign({ credentials: "same-origin" }, options || {});
    return fetch(url, opts).then(function (r) {
      if (r.redirected) {
        var errRedirect = new Error("Session expired. Please sign in again.");
        errRedirect.redirected = true;
        errRedirect.redirectUrl = r.url;
        throw errRedirect;
      }
      var ct = (r.headers.get("content-type") || "").toLowerCase();
      if (ct.indexOf("application/json") === -1) {
        if (!r.ok) {
          throw new Error("Request failed (HTTP " + r.status + ").");
        }
        throw new Error("Unexpected non-JSON response from server.");
      }
      return r.json().then(function (data) {
        if (!r.ok) {
          var msg = (data && (data.error || data.message)) || ("HTTP " + r.status);
          var errHttp = new Error(msg);
          errHttp.status = r.status;
          errHttp.payload = data;
          throw errHttp;
        }
        return data;
      });
    });
  }

  function isUserEditingForm() {
    var active = document.activeElement;
    if (!active) { return false; }
    if (!active.matches("input, textarea, select")) { return false; }
    if (active.matches("select")) { return false; }
    return Boolean(active.value && active.value.length > 0);
  }

  window.BhesajUtils = {
    getCsrfToken: getCsrfToken,
    fetchJson: fetchJson,
    isUserEditingForm: isUserEditingForm
  };

  // ---- Global Real-Time Clock & Hour/Minute Tick Dispatcher -----------------
  function pad2(num) {
    return num < 10 ? "0" + num : String(num);
  }
  function formatTimeHMS(d) {
    return pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
  }
  function formatTimeHM(d) {
    return pad2(d.getHours()) + ":" + pad2(d.getMinutes());
  }
  function formatDateISO(d) {
    return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate());
  }

  var lastMinuteKey = null;
  var lastHourKey = null;

  function updateClockNodes(now) {
    var d = now || new Date();
    var hms = formatTimeHMS(d);
    var hm = formatTimeHM(d);
    var isoDate = formatDateISO(d);

    document.querySelectorAll("[data-live-clock]").forEach(function (el) {
      el.textContent = hms;
    });
    document.querySelectorAll("[data-live-time-hm]").forEach(function (el) {
      el.textContent = hm;
    });
    document.querySelectorAll("[data-live-date]").forEach(function (el) {
      el.textContent = isoDate;
    });
    document.querySelectorAll("[data-live-option-prefix]").forEach(function (opt) {
      var prefix = opt.getAttribute("data-live-option-prefix") || "Live";
      opt.textContent = prefix + " (" + hm + ")";
    });

    var minuteKey = isoDate + " " + hm;
    var hourKey = isoDate + " " + pad2(d.getHours());
    if (lastMinuteKey !== null && lastMinuteKey !== minuteKey) {
      document.dispatchEvent(new CustomEvent("bhesaj:minute-tick", { detail: { time: hm, date: isoDate } }));
    }
    if (lastHourKey !== null && lastHourKey !== hourKey) {
      document.dispatchEvent(new CustomEvent("bhesaj:hour-tick", { detail: { hour: d.getHours(), time: hm, date: isoDate } }));
    }
    lastMinuteKey = minuteKey;
    lastHourKey = hourKey;
  }

  updateClockNodes(new Date());
  window.setInterval(function () {
    updateClockNodes(new Date());
  }, 1000);

  window.BhesajClock = {
    formatTimeHMS: formatTimeHMS,
    formatTimeHM: formatTimeHM,
    formatDateISO: formatDateISO,
    updateClockNodes: updateClockNodes
  };

  // ---- Theme ("system") Live Media Query Sync for Charts ----------------------
  if (window.matchMedia) {
    var darkMq = window.matchMedia("(prefers-color-scheme: dark)");
    var onThemeMediaChange = function () {
      if (document.documentElement.getAttribute("data-theme") === "system") {
        if (window.BhesajCharts && typeof window.BhesajCharts.initAllCharts === "function") {
          window.BhesajCharts.initAllCharts();
        }
      }
    };
    if (typeof darkMq.addEventListener === "function") {
      darkMq.addEventListener("change", onThemeMediaChange);
    }
  }

  // ---- Sidebar Collapse & API Persistence -----------------------------------
  var appShell = document.getElementById("app-shell");
  var sidebarToggle = document.getElementById("sidebar-toggle");
  if (appShell && sidebarToggle) {
    sidebarToggle.addEventListener("click", function () {
      var collapsed = appShell.classList.toggle("sidebar-collapsed");
      sidebarToggle.setAttribute("aria-expanded", collapsed ? "false" : "true");

      window.setTimeout(function () {
        if (window.BhesajCharts && typeof window.BhesajCharts.initAllCharts === "function") {
          window.BhesajCharts.initAllCharts();
        }
      }, 220);

      var csrf = getCsrfToken();
      if (!csrf) { return; }
      fetch("/api/preferences/ui", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrf
        },
        body: JSON.stringify({ sidebar_collapsed: collapsed })
      }).then(function (r) {
        if (r.redirected) {
          showToast("Session expired. Please sign in again.", "warning");
          return null;
        }
        var ct = (r.headers.get("content-type") || "").toLowerCase();
        if (!r.ok || ct.indexOf("application/json") === -1) {
          throw new Error("Could not save sidebar preference.");
        }
        return r.json();
      }).catch(function () {
        showToast("Sidebar preference could not be saved.", "warning");
      });
    });
  }

  // ---- Mobile Drawer --------------------------------------------------------
  var mobileToggle = document.getElementById("mobile-nav-toggle");
  var mobileCloseBtn = document.getElementById("mobile-nav-close");
  var sidebarBackdrop = document.getElementById("sidebar-backdrop");
  var appSidebar = document.getElementById("app-sidebar");

  function setMobileDrawer(open) {
    if (!appShell) { return; }
    var nextOpen = Boolean(open);
    var wasOpen = appShell.classList.contains("mobile-nav-open");
    appShell.classList.toggle("mobile-nav-open", nextOpen);
    document.body.classList.toggle("mobile-nav-locked", nextOpen);
    if (sidebarBackdrop) { sidebarBackdrop.hidden = !nextOpen; }
    if (mobileToggle) { mobileToggle.setAttribute("aria-expanded", nextOpen ? "true" : "false"); }
    if (nextOpen && mobileCloseBtn) {
      window.setTimeout(function () { mobileCloseBtn.focus(); }, 20);
    } else if (!nextOpen && wasOpen && mobileToggle && appSidebar && appSidebar.contains(document.activeElement)) {
      mobileToggle.focus();
    }
  }

  if (mobileToggle && appShell) {
    mobileToggle.addEventListener("click", function () {
      var isOpen = appShell.classList.contains("mobile-nav-open");
      setMobileDrawer(!isOpen);
    });
  }
  if (mobileCloseBtn) {
    mobileCloseBtn.addEventListener("click", function () { setMobileDrawer(false); });
  }
  if (sidebarBackdrop) {
    sidebarBackdrop.addEventListener("click", function () { setMobileDrawer(false); });
  }
  if (appSidebar) {
    appSidebar.querySelectorAll("a").forEach(function (link) {
      link.addEventListener("click", function () {
        if (window.innerWidth <= 960) {
          setMobileDrawer(false);
        }
      });
    });
  }
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && appShell && appShell.classList.contains("mobile-nav-open")) {
      setMobileDrawer(false);
    }
  });
  window.addEventListener("resize", function () {
    if (window.innerWidth > 960 && appShell && appShell.classList.contains("mobile-nav-open")) {
      setMobileDrawer(false);
    }
  });

  // ---- Flash Message Dismiss ------------------------------------------------
  document.addEventListener("click", function (event) {
    var dismissBtn = event.target.closest("[data-dismiss-flash]");
    if (!dismissBtn) { return; }
    var item = dismissBtn.closest("[data-flash-item]");
    if (item && item.parentNode) {
      item.parentNode.removeChild(item);
    }
  });

  // ---- Password Show / Hide Toggle ------------------------------------------
  document.querySelectorAll("[data-toggle-password]").forEach(function (button) {
    button.addEventListener("click", function () {
      var input = document.getElementById(button.dataset.togglePassword);
      if (!input) { return; }
      var showing = input.type === "text";
      input.type = showing ? "password" : "text";
      button.textContent = showing ? "Show" : "Hide";
    });
  });

  // ---- Popovers (e.g. Header Notifications Bell) ----------------------------
  function closeAllPopovers() {
    document.querySelectorAll("[data-popover-panel]").forEach(function (panel) {
      panel.hidden = true;
    });
    document.querySelectorAll("[data-popover-toggle]").forEach(function (btn) {
      btn.setAttribute("aria-expanded", "false");
    });
  }

  document.addEventListener("click", function (event) {
    var toggle = event.target.closest("[data-popover-toggle]");
    if (toggle) {
      event.stopPropagation();
      var targetId = toggle.getAttribute("data-popover-toggle");
      var panel = targetId ? document.getElementById(targetId) : null;
      if (!panel) { return; }
      var willOpen = panel.hidden;
      closeAllPopovers();
      panel.hidden = !willOpen;
      toggle.setAttribute("aria-expanded", willOpen ? "true" : "false");
      return;
    }
    if (!event.target.closest("[data-popover-panel]")) {
      closeAllPopovers();
    }
  });

  // ---- Confirmation Prompts -------------------------------------------------
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (!window.confirm(form.dataset.confirm)) {
        event.preventDefault();
      }
    });
  });

  document.querySelectorAll("form[data-cancel-confirm-select]").forEach(function (form) {
    var select = document.getElementById(form.dataset.cancelConfirmSelect);
    if (!select) { return; }
    form.addEventListener("submit", function (event) {
      if (select.value === "cancelled" &&
          !window.confirm("Cancel this incoming delivery? Cancelled deliveries cannot be received.")) {
        event.preventDefault();
      }
    });
  });

  // ---- Delivery Receipt New vs Existing Batch Mode --------------------------
  document.querySelectorAll("[data-batch-mode-toggle]").forEach(function (select) {
    var newBox = document.getElementById("batch-mode-new");
    var existingBox = document.getElementById("batch-mode-existing");
    if (!newBox) { return; }

    function syncVisibility() {
      var useExisting = select.value === "existing" && existingBox;
      newBox.hidden = Boolean(useExisting);
      if (existingBox) {
        existingBox.hidden = !useExisting;
      }
    }

    select.addEventListener("change", syncVisibility);
    syncVisibility();
  });

  // ---- Dynamic Bindings: Expandable Table Rows & Batch Modal ----------------
  function bindDynamicContent(root) {
    var scope = root || document;

    // Expandable inline detail rows
    scope.querySelectorAll("[data-expand-row]").forEach(function (btn) {
      if (btn.dataset.expandBound === "1") { return; }
      btn.dataset.expandBound = "1";
      btn.addEventListener("click", function () {
        var targetId = btn.dataset.expandRow || btn.getAttribute("aria-controls");
        var detailRow = targetId ? document.getElementById(targetId) : null;
        if (!detailRow) { return; }
        var isHidden = detailRow.hidden;
        detailRow.hidden = !isHidden;
        btn.setAttribute("aria-expanded", isHidden ? "true" : "false");
      });
    });

    // Batch quick-view modal triggers
    var batchModal = document.getElementById("batch-modal");
    if (batchModal) {
      if (batchModal.dataset.modalBound !== "1") {
        batchModal.dataset.modalBound = "1";
        var closeBtn = document.getElementById("batch-modal-close");
        var closeModal = function () { batchModal.hidden = true; };
        if (closeBtn) { closeBtn.addEventListener("click", closeModal); }
        batchModal.addEventListener("click", function (e) {
          if (e.target === batchModal) { closeModal(); }
        });
      }

      scope.querySelectorAll("[data-batch-modal-trigger]").forEach(function (btn) {
        if (btn.dataset.modalTriggerBound === "1") { return; }
        btn.dataset.modalTriggerBound = "1";
        btn.addEventListener("click", function () {
          var setTxt = function (id, val) {
            var el = document.getElementById(id);
            if (el) { el.textContent = val; }
          };
          setTxt("bm-batch", btn.dataset.batch || "");
          setTxt("bm-medicine", btn.dataset.medicine || "");
          setTxt("bm-facility", btn.dataset.facility || "");
          setTxt("bm-qty", (btn.dataset.remaining || "0") + " / " + (btn.dataset.received || "0"));
          setTxt("bm-mfg", btn.dataset.mfg || "—");
          setTxt("bm-expiry", btn.dataset.expiry || "");
          setTxt("bm-supplier", btn.dataset.supplier || "—");
          var detailLink = document.getElementById("bm-detail-link");
          if (detailLink) {
            detailLink.setAttribute("href", btn.dataset.detailUrl || "#");
          }
          batchModal.hidden = false;
        });
      });
    }
  }

  bindDynamicContent(document);
  window.BhesajUtils.bindDynamicContent = bindDynamicContent;

  // ---- Global Escape Key Dismissal ------------------------------------------
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") { return; }
    closeAllPopovers();
    setMobileDrawer(false);
    var batchModal = document.getElementById("batch-modal");
    if (batchModal && !batchModal.hidden) {
      batchModal.hidden = true;
    }
  });

  // ---- Legacy Client-Side Table Filter (only when NOT auto-filter form) -----
  document.querySelectorAll("[data-filter-input]").forEach(function (input) {
    if (input.closest("form[data-auto-filter]")) { return; }
    var tableIds = (input.dataset.filterTables || "").split(",");
    input.addEventListener("input", function () {
      var query = input.value.trim().toLowerCase();
      tableIds.forEach(function (id) {
        var table = document.getElementById(id);
        if (!table) { return; }
        table.querySelectorAll("tbody tr").forEach(function (row) {
          if (row.querySelector("td.empty")) { return; }
          row.hidden = query !== "" && row.textContent.toLowerCase().indexOf(query) === -1;
        });
      });
    });
  });

  // ---- Shared Auto-Filter + #auto-filter-results DOM-Swap Engine ------------
  document.querySelectorAll("form[data-auto-filter]").forEach(function (form) {
    var resultsSelector = form.dataset.autoFilterTarget || "#auto-filter-results";
    var resultsEl = document.querySelector(resultsSelector);
    if (!resultsEl) { return; }

    var activeController = null;
    var requestSeq = 0;
    var debounceTimer = null;

    function buildTargetUrl(overrideUrl) {
      if (overrideUrl) { return overrideUrl; }
      var action = form.getAttribute("action") || window.location.pathname;
      var baseUrl = new URL(action, window.location.origin);
      var params = new URLSearchParams();
      var fd = new FormData(form);
      fd.forEach(function (value, key) {
        var str = String(value);
        if (str !== "") {
          params.set(key, str);
        }
      });
      var qs = params.toString();
      return baseUrl.pathname + (qs ? "?" + qs : "");
    }

    function runFilterFetch(overrideUrl) {
      var currentContainer = document.querySelector(resultsSelector);
      if (!currentContainer) { return; }

      if (activeController) {
        activeController.abort();
      }
      activeController = new AbortController();
      requestSeq += 1;
      var seq = requestSeq;

      var targetUrl = buildTargetUrl(overrideUrl);

      // Capture active search focus & cursor position before DOM swap
      var activeEl = document.activeElement;
      var activeId = activeEl && activeEl.id ? activeEl.id : null;
      var selStart = activeEl && typeof activeEl.selectionStart === "number" ? activeEl.selectionStart : null;
      var selEnd = activeEl && typeof activeEl.selectionEnd === "number" ? activeEl.selectionEnd : null;

      currentContainer.classList.add("is-loading");
      currentContainer.setAttribute("aria-busy", "true");

      fetch(targetUrl, {
        method: "GET",
        credentials: "same-origin",
        signal: activeController.signal,
        headers: { "X-Requested-With": "fetch" }
      }).then(function (r) {
        if (r.redirected) {
          window.location.assign(r.url);
          return null;
        }
        if (!r.ok) {
          throw new Error("HTTP " + r.status);
        }
        return r.text();
      }).then(function (html) {
        if (html === null || seq !== requestSeq) { return; }
        var parser = new DOMParser();
        var doc = parser.parseFromString(html, "text/html");
        var nextResults = doc.querySelector(resultsSelector);
        if (!nextResults) {
          throw new Error("Missing results container in response.");
        }

        // Swap children cleanly
        var importedNodes = [];
        Array.prototype.forEach.call(nextResults.childNodes, function (node) {
          importedNodes.push(document.importNode(node, true));
        });
        currentContainer.replaceChildren.apply(currentContainer, importedNodes);

        // Sync any companion KPI/header elements marked with [data-auto-filter-sync]
        doc.querySelectorAll("[data-auto-filter-sync][id]").forEach(function (incomingSync) {
          var liveSync = document.getElementById(incomingSync.id);
          if (liveSync && !currentContainer.contains(liveSync)) {
            var syncNodes = [];
            Array.prototype.forEach.call(incomingSync.childNodes, function (n) {
              syncNodes.push(document.importNode(n, true));
            });
            liveSync.replaceChildren.apply(liveSync, syncNodes);
          }
        });

        window.history.replaceState(null, "", targetUrl);

        // Restore focus & cursor if needed
        if (activeId) {
          var focusTarget = document.getElementById(activeId);
          if (focusTarget && document.activeElement !== focusTarget) {
            focusTarget.focus();
            if (selStart !== null && typeof focusTarget.setSelectionRange === "function") {
              try {
                focusTarget.setSelectionRange(selStart, selEnd !== null ? selEnd : selStart);
              } catch (e) { /* ignore non-text inputs */ }
            }
          }
        }

        bindDynamicContent(currentContainer);
        if (window.BhesajCharts && typeof window.BhesajCharts.initAllCharts === "function") {
          window.BhesajCharts.initAllCharts();
        }
      }).catch(function (err) {
        if (err && err.name === "AbortError") { return; }
        showToast("Unable to update filtered results.", "error");
      }).finally(function () {
        if (seq === requestSeq) {
          var box = document.querySelector(resultsSelector);
          if (box) {
            box.classList.remove("is-loading");
            box.removeAttribute("aria-busy");
          }
        }
      });
    }

    form.addEventListener("change", function (event) {
      var t = event.target;
      if (!t) { return; }
      if (t.matches("select, input[type='checkbox'], input[type='radio'], input[type='date']")) {
        runFilterFetch();
      }
    });

    form.querySelectorAll("input[type='search'], input[data-debounce-search]").forEach(function (searchInput) {
      searchInput.addEventListener("input", function () {
        if (debounceTimer) { window.clearTimeout(debounceTimer); }
        debounceTimer = window.setTimeout(function () {
          runFilterFetch();
        }, 280);
      });
    });

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (debounceTimer) { window.clearTimeout(debounceTimer); }
      runFilterFetch();
    });

    form.querySelectorAll("[data-reset-filters]").forEach(function (resetEl) {
      resetEl.addEventListener("click", function (event) {
        event.preventDefault();
        if (debounceTimer) { window.clearTimeout(debounceTimer); }
        form.querySelectorAll("select").forEach(function (sel) {
          sel.selectedIndex = 0;
        });
        form.querySelectorAll("input[type='search'], input[type='text'], input[type='date']").forEach(function (inp) {
          inp.value = "";
        });
        form.querySelectorAll("input[type='checkbox'], input[type='radio']").forEach(function (chk) {
          chk.checked = chk.defaultChecked;
        });
        var resetHref = resetEl.getAttribute("href") || form.getAttribute("action") || window.location.pathname;
        runFilterFetch(resetHref);
      });
    });
  });
})();
