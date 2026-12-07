// BHESAJ - Public Manager Application Mode Toggle (CSP-safe)

(function () {
  "use strict";

  var navToggle = document.getElementById("pub-nav-toggle");
  var navMenu = document.getElementById("pub-nav-menu");
  if (navToggle && navMenu) {
    navToggle.addEventListener("click", function () {
      var open = navMenu.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  var form = document.getElementById("apply-manager-form");
  if (!form) { return; }

  var existingBox = document.getElementById("existing-location-fields");
  var newBox = document.getElementById("new-pharmacy-fields");
  var is24hCheck = document.getElementById("proposed_is_24_hours");
  var hoursRow = document.getElementById("proposed-hours-row");
  var radios = form.querySelectorAll('input[name="request_type"]');

  function syncMode() {
    var mode = "existing_location";
    radios.forEach(function (r) {
      var card = r.closest(".apply-mode-card");
      if (card) { card.classList.toggle("is-selected", r.checked); }
      if (r.checked) { mode = r.value; }
    });
    if (existingBox) { existingBox.hidden = (mode === "new_pharmacy"); }
    if (newBox) { newBox.hidden = (mode !== "new_pharmacy"); }
  }

  function sync24h() {
    if (hoursRow && is24hCheck) {
      hoursRow.hidden = Boolean(is24hCheck.checked);
    }
  }

  radios.forEach(function (r) {
    r.addEventListener("change", syncMode);
  });
  if (is24hCheck) {
    is24hCheck.addEventListener("change", sync24h);
  }
  syncMode();
  sync24h();
})();
