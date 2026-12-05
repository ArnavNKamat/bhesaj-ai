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
