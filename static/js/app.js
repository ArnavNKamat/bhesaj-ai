// BHESAJ AI - small progressive enhancements (the site works without JavaScript).

// Show / hide the password on the login form.
document.querySelectorAll("[data-toggle-password]").forEach(function (button) {
  button.addEventListener("click", function () {
    var input = document.getElementById(button.dataset.togglePassword);
    var showing = input.type === "text";
    input.type = showing ? "password" : "text";
    button.textContent = showing ? "Show" : "Hide";
  });
});

// Filter table rows as the user types in a search box.
// <input data-filter-input data-filter-tables="table-id-1,table-id-2">
document.querySelectorAll("[data-filter-input]").forEach(function (input) {
  var tableIds = (input.dataset.filterTables || "").split(",");

  input.addEventListener("input", function () {
    var query = input.value.trim().toLowerCase();
    tableIds.forEach(function (id) {
      var table = document.getElementById(id);
      if (!table) { return; }
      table.querySelectorAll("tbody tr").forEach(function (row) {
        // Leave the "no data" placeholder row alone.
        if (row.querySelector("td.empty")) { return; }
        row.hidden = query !== "" && row.textContent.toLowerCase().indexOf(query) === -1;
      });
    });
  });
});

// Confirmation prompt before destructive / irreversible actions.
document.querySelectorAll("form[data-confirm]").forEach(function (form) {
  form.addEventListener("submit", function (event) {
    if (!window.confirm(form.dataset.confirm)) {
      event.preventDefault();
    }
  });
});

// Confirm only when the selected delivery status is "cancelled".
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

// Toggle new vs existing batch fields on the delivery receipt form.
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
