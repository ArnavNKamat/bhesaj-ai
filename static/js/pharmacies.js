// BHESAJ - Goa Pharmacies Directory & Contact Handler (CSP & XSS-safe)

(function () {
  "use strict";

  var form = document.getElementById("pharmacy-contact-form");
  if (!form) { return; }

  var csrfMeta = document.querySelector('meta[name="csrf-token"]');
  var csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

  var facSelect = document.getElementById("contact-facility-id");
  var methodSelect = document.getElementById("contact-method");
  var medSelect = document.getElementById("contact-medicine-id");
  var subjectInput = document.getElementById("contact-subject");
  var messageInput = document.getElementById("contact-message");
  var feedbackEl = document.getElementById("pharmacy-contact-feedback");
  var tbody = document.getElementById("pharmacy-inquiries-tbody");
  var directTel = document.getElementById("contact-direct-tel");
  var directMailto = document.getElementById("contact-direct-mailto");
  var submitBtn = form.querySelector('button[type="submit"]');

  function syncDirectLinks() {
    if (!facSelect) { return; }
    var opt = facSelect.options[facSelect.selectedIndex];
    if (!opt) { return; }
    var phone = opt.getAttribute("data-phone") || "";
    var email = opt.getAttribute("data-email") || "";
    if (directTel) {
      if (phone) {
        directTel.setAttribute("href", "tel:" + phone.replace(/\s+/g, ""));
        directTel.hidden = false;
      } else {
        directTel.hidden = true;
      }
    }
    if (directMailto) {
      if (email) {
        directMailto.setAttribute("href", "mailto:" + email);
        directMailto.hidden = false;
      } else {
        directMailto.hidden = true;
      }
    }
  }

  if (facSelect) {
    facSelect.addEventListener("change", syncDirectLinks);
    syncDirectLinks();
  }

  document.addEventListener("click", function (event) {
    var btn = event.target.closest("[data-pick-pharmacy]");
    if (!btn) { return; }
    var facId = btn.getAttribute("data-pick-pharmacy");
    var facName = btn.getAttribute("data-pick-pharmacy-name") || "";
    if (facSelect && facId) {
      facSelect.value = facId;
      syncDirectLinks();
    }
    if (subjectInput && !subjectInput.value.trim() && facName) {
      subjectInput.value = "Stock availability inquiry for " + facName;
    }
    var contactSection = document.getElementById("pharmacy-contact-section");
    if (contactSection && typeof contactSection.scrollIntoView === "function") {
      contactSection.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    if (messageInput) { messageInput.focus(); }
  });

  function prependInquiryRow(inq) {
    if (!tbody || !inq) { return; }
    var emptyCell = tbody.querySelector("td.empty");
    if (emptyCell && emptyCell.parentElement) {
      emptyCell.parentElement.remove();
    }

    var tr = document.createElement("tr");

    var tdFac = document.createElement("td");
    var strongFac = document.createElement("strong");
    strongFac.textContent = String(inq.facility_name || "");
    var divSender = document.createElement("div");
    divSender.className = "muted small";
    divSender.textContent = String(inq.sender_name || "");
    tdFac.appendChild(strongFac);
    tdFac.appendChild(divSender);

    var tdMethod = document.createElement("td");
    var badge = document.createElement("span");
    badge.className = "badge badge-info";
    badge.textContent = String(inq.contact_method || "");
    tdMethod.appendChild(badge);

    var tdBody = document.createElement("td");
    tdBody.className = "small";
    var subjStrong = document.createElement("strong");
    subjStrong.textContent = String(inq.subject || "");
    tdBody.appendChild(subjStrong);
    if (inq.medicine_name) {
      var medDiv = document.createElement("div");
      medDiv.className = "muted small";
      medDiv.textContent = "Medicine: " + String(inq.medicine_name);
      tdBody.appendChild(medDiv);
    }
    var msgDiv = document.createElement("div");
    msgDiv.textContent = String(inq.message || "");
    tdBody.appendChild(msgDiv);

    var tdDate = document.createElement("td");
    tdDate.className = "small";
    tdDate.textContent = String(inq.created_at || "");

    tr.appendChild(tdFac);
    tr.appendChild(tdMethod);
    tr.appendChild(tdBody);
    tr.appendChild(tdDate);
    tbody.insertBefore(tr, tbody.firstChild);
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var facId = facSelect ? facSelect.value : form.getAttribute("data-fixed-facility-id");
    if (!facId) { return; }

    var url = "/facilities/api/contact/" + encodeURIComponent(String(facId));
    var payload = {
      contact_method: methodSelect ? methodSelect.value : "message",
      medicine_id: medSelect && medSelect.value ? Number(medSelect.value) : null,
      subject: subjectInput ? subjectInput.value.trim() : "",
      message: messageInput ? messageInput.value.trim() : ""
    };

    if (submitBtn) { submitBtn.disabled = true; }
    fetch(url, {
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
        if (!feedbackEl) { return; }
        feedbackEl.hidden = false;
        if (!res.ok) {
          feedbackEl.className = "map-request-feedback is-error";
          feedbackEl.textContent = (res.body && res.body.error) || "Unable to send contact inquiry.";
          return;
        }
        feedbackEl.className = "map-request-feedback is-success";
        feedbackEl.textContent = (res.body && res.body.message) || "Inquiry sent.";
        if (res.body && res.body.inquiry) {
          prependInquiryRow(res.body.inquiry);
        }
        if (subjectInput) { subjectInput.value = ""; }
        if (messageInput) { messageInput.value = ""; }
        if (window.BhesajToasts) {
          window.BhesajToasts.show(String(feedbackEl.textContent), "success");
        }
      })
      .catch(function () {
        if (feedbackEl) {
          feedbackEl.hidden = false;
          feedbackEl.className = "map-request-feedback is-error";
          feedbackEl.textContent = "Network error while sending contact inquiry.";
        }
      })
      .finally(function () {
        if (submitBtn) { submitBtn.disabled = false; }
      });
  });
})();
