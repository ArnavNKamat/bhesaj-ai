// BHESAJ - Central Read-Only AI Assistant Drawer (CSP & XSS-safe DOM rendering)

(function () {
  "use strict";

  var fab = document.getElementById("bhesaj-ai-fab");
  var panel = document.getElementById("bhesaj-ai-panel");
  var backdrop = document.getElementById("bhesaj-ai-backdrop");
  var closeBtn = document.getElementById("bhesaj-ai-close");
  var suggestionsBox = document.getElementById("ai-suggestions");
  var thread = document.getElementById("ai-thread");
  var form = document.getElementById("ai-form");
  var input = document.getElementById("ai-input");
  var sendBtn = document.getElementById("ai-send-btn");
  var clearBtn = document.getElementById("bhesaj-ai-clear");
  var scopeBadge = document.getElementById("ai-scope-badge");
  var modeBadge = document.getElementById("ai-mode-badge");

  if (!panel || !form || !input || !thread) { return; }

  var initialWelcomeHtml = thread.innerHTML;
  var conversationHistory = [];
  var suggestionsLoaded = false;
  var askController = null;
  var suggestionsController = null;
  var lastTriggerEl = null;

  function getCsrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  function getSelectedFacilityId() {
    var facSelect = document.querySelector('select[name="facility_id"], #dashboard-facility-filter');
    if (facSelect && facSelect.value) {
      var parsed = Number(facSelect.value);
      if (Number.isInteger(parsed) && parsed > 0) {
        return parsed;
      }
    }
    return null;
  }

  function scrollThreadToBottom() {
    thread.scrollTop = thread.scrollHeight;
  }

  function renderSuggestions(items) {
    if (!suggestionsBox) { return; }
    suggestionsBox.replaceChildren();
    var list = Array.isArray(items) && items.length ? items : [
      "Which medicines face critical stockout risk?",
      "What batches are expiring in the next 30 days?",
      "Are there redistribution opportunities right now?"
    ];
    list.slice(0, 5).forEach(function (questionText) {
      var chip = document.createElement("button");
      chip.type = "button";
      chip.className = "ai-chip";
      chip.textContent = String(questionText);
      chip.addEventListener("click", function () {
        submitQuestion(String(questionText));
      });
      suggestionsBox.appendChild(chip);
    });
  }

  function parseJsonResponse(response) {
    if (response.redirected) {
      var errRedirect = new Error("Session expired. Please sign in again.");
      errRedirect.redirected = true;
      errRedirect.redirectUrl = response.url;
      throw errRedirect;
    }
    var ct = (response.headers.get("content-type") || "").toLowerCase();
    if (ct.indexOf("application/json") === -1) {
      throw new Error("Server returned an unexpected response (HTTP " + response.status + ").");
    }
    return response.json().then(function (data) {
      if (!response.ok) {
        var msg = (data && (data.error || data.message)) || ("Request failed (HTTP " + response.status + ")");
        throw new Error(msg);
      }
      return data;
    });
  }

  function loadSuggestions() {
    if (suggestionsLoaded) { return; }
    if (suggestionsController) { suggestionsController.abort(); }
    suggestionsController = new AbortController();

    var facId = getSelectedFacilityId();
    var url = "/api/assistant/suggestions" + (facId ? "?facility_id=" + encodeURIComponent(facId) : "");

    fetch(url, {
      method: "GET",
      credentials: "same-origin",
      signal: suggestionsController.signal
    })
      .then(parseJsonResponse)
      .then(function (data) {
        suggestionsLoaded = true;
        if (scopeBadge && data.scope_label) {
          scopeBadge.textContent = String(data.scope_label);
        }
        renderSuggestions(data.suggested_questions);
      })
      .catch(function (err) {
        if (err && err.name === "AbortError") { return; }
        renderSuggestions([]);
      });
  }

  function appendUserMessage(text) {
    var bubble = document.createElement("div");
    bubble.className = "ai-msg ai-msg-user";
    var p = document.createElement("p");
    p.className = "ai-msg-text";
    p.textContent = text;
    bubble.appendChild(p);
    thread.appendChild(bubble);
    scrollThreadToBottom();
  }

  function appendLoadingBubble() {
    var bubble = document.createElement("div");
    bubble.className = "ai-msg ai-msg-assistant";
    bubble.setAttribute("aria-label", "Analyzing verified inventory data");

    var line1 = document.createElement("div");
    line1.className = "skeleton-line skeleton-lg";
    var line2 = document.createElement("div");
    line2.className = "skeleton-line skeleton-md";
    var line3 = document.createElement("div");
    line3.className = "skeleton-line skeleton-sm";

    bubble.appendChild(line1);
    bubble.appendChild(line2);
    bubble.appendChild(line3);
    thread.appendChild(bubble);
    scrollThreadToBottom();
    return bubble;
  }

  function appendAssistantResponse(data) {
    var bubble = document.createElement("div");
    bubble.className = "ai-msg ai-msg-assistant";

    var answerP = document.createElement("p");
    answerP.className = "ai-msg-text";
    answerP.textContent = data.answer ? String(data.answer) : "No response available.";
    bubble.appendChild(answerP);

    if (Array.isArray(data.facts) && data.facts.length > 0) {
      var ul = document.createElement("ul");
      ul.className = "ai-facts";
      data.facts.forEach(function (fact) {
        var li = document.createElement("li");
        li.textContent = String(fact);
        ul.appendChild(li);
      });
      bubble.appendChild(ul);
    }

    if (Array.isArray(data.links) && data.links.length > 0) {
      var linksWrap = document.createElement("div");
      linksWrap.className = "ai-links";
      data.links.forEach(function (linkItem) {
        if (!linkItem || typeof linkItem.href !== "string" || linkItem.href.charAt(0) !== "/") {
          return;
        }
        var a = document.createElement("a");
        a.className = "ai-link-chip";
        a.setAttribute("href", linkItem.href);
        a.textContent = String(linkItem.label || linkItem.href);
        linksWrap.appendChild(a);
      });
      if (linksWrap.childNodes.length > 0) {
        bubble.appendChild(linksWrap);
      }
    }

    var metaDiv = document.createElement("div");
    metaDiv.className = "ai-msg-meta";
    var modeText = data.mode === "llm_phrased" ? "AI Phrased · Verified Data" : "Verified Intelligence";
    var scopeText = data.scope_label ? " · " + String(data.scope_label) : "";
    var dateText = data.data_as_of ? " · As of " + String(data.data_as_of) : "";
    metaDiv.textContent = modeText + scopeText + dateText;
    bubble.appendChild(metaDiv);

    if (scopeBadge && data.scope_label) {
      scopeBadge.textContent = String(data.scope_label);
    }
    if (modeBadge) {
      modeBadge.textContent = data.mode === "llm_phrased" ? "AI Phrased · Verified Data" : "Verified Intelligence";
    }
    if (Array.isArray(data.suggested_questions) && data.suggested_questions.length > 0) {
      renderSuggestions(data.suggested_questions);
    }

    thread.appendChild(bubble);
    scrollThreadToBottom();
  }

  function appendErrorMessage(message) {
    var bubble = document.createElement("div");
    bubble.className = "ai-msg ai-msg-assistant";
    var p = document.createElement("p");
    p.className = "ai-msg-text";
    p.textContent = message;
    bubble.appendChild(p);
    thread.appendChild(bubble);
    scrollThreadToBottom();
  }

  function submitQuestion(rawText) {
    var question = String(rawText || "").trim();
    if (!question) {
      if (window.BhesajToasts) {
        window.BhesajToasts.show("Please enter a question for BHESAJ AI.", "warning");
      }
      input.focus();
      return;
    }
    if (question.length > 500) {
      appendErrorMessage("Questions must be 500 characters or fewer.");
      return;
    }

    if (askController) { askController.abort(); }
    askController = new AbortController();

    appendUserMessage(question);
    input.value = "";
    if (sendBtn) { sendBtn.disabled = true; }

    var loadingBubble = appendLoadingBubble();
    var payload = {
      question: question,
      history: conversationHistory.slice(-6)
    };
    var facId = getSelectedFacilityId();
    if (facId !== null) {
      payload.facility_id = facId;
    }

    fetch("/api/assistant/ask", {
      method: "POST",
      credentials: "same-origin",
      signal: askController.signal,
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCsrfToken()
      },
      body: JSON.stringify(payload)
    })
      .then(parseJsonResponse)
      .then(function (data) {
        if (loadingBubble.parentNode) { loadingBubble.parentNode.removeChild(loadingBubble); }
        conversationHistory.push({ role: "user", content: question });
        if (data && data.answer) {
          conversationHistory.push({ role: "assistant", content: String(data.answer) });
        }
        if (conversationHistory.length > 10) {
          conversationHistory = conversationHistory.slice(-10);
        }
        appendAssistantResponse(data);
      })
      .catch(function (err) {
        if (loadingBubble.parentNode) { loadingBubble.parentNode.removeChild(loadingBubble); }
        if (err && err.name === "AbortError") { return; }
        if (err && err.redirected) {
          appendErrorMessage("Your session has expired. Please reload and sign in again.");
          if (window.BhesajToasts) {
            window.BhesajToasts.show("Session expired. Please sign in again.", "warning");
          }
          return;
        }
        appendErrorMessage((err && err.message) || "Unable to reach BHESAJ AI right now.");
      })
      .finally(function () {
        if (sendBtn) { sendBtn.disabled = false; }
      });
  }

  function openDrawer(triggerEl) {
    lastTriggerEl = triggerEl || document.activeElement;
    panel.hidden = false;
    if (backdrop) { backdrop.hidden = false; }
    if (fab) { fab.setAttribute("aria-expanded", "true"); }
    loadSuggestions();
    window.setTimeout(function () { input.focus(); }, 30);
  }

  function closeDrawer() {
    if (askController) {
      askController.abort();
      askController = null;
    }
    panel.hidden = true;
    if (backdrop) { backdrop.hidden = true; }
    if (fab) { fab.setAttribute("aria-expanded", "false"); }
    if (lastTriggerEl && typeof lastTriggerEl.focus === "function") {
      lastTriggerEl.focus();
    }
  }

  if (fab) {
    fab.addEventListener("click", function () {
      if (panel.hidden) { openDrawer(fab); }
      else { closeDrawer(); }
    });
  }

  document.addEventListener("click", function (event) {
    var opener = event.target.closest("[data-open-assistant]");
    if (!opener) { return; }
    event.preventDefault();
    var preset = opener.getAttribute("data-assistant-prompt");
    openDrawer(opener);
    if (preset) {
      submitQuestion(preset);
    }
  });

  if (clearBtn) {
    clearBtn.addEventListener("click", function () {
      conversationHistory = [];
      thread.innerHTML = initialWelcomeHtml;
      input.focus();
    });
  }
  if (closeBtn) {
    closeBtn.addEventListener("click", closeDrawer);
  }
  if (backdrop) {
    backdrop.addEventListener("click", closeDrawer);
  }

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !panel.hidden) {
      closeDrawer();
    }
  });

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    submitQuestion(input.value);
  });
})();
