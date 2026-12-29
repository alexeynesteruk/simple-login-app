// Delegate to cover controls added later by htmx and Vue.
const tooltipSelector = '[data-bs-toggle="tooltip"]';
new bootstrap.Tooltip(document.body, { selector: tooltipSelector });

for (const alias of document.querySelectorAll(`.highlighted${tooltipSelector}`)) {
  bootstrap.Tooltip.getOrCreateInstance(alias).show();
}
