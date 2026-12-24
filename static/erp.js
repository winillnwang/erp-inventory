const orderForm = document.querySelector("[data-order-form]");

if (orderForm) {
  const rows = orderForm.querySelector("[data-order-lines]");
  const template = orderForm.querySelector("[data-order-template]");
  const totalForms = orderForm.elements["items-TOTAL_FORMS"];
  const addButton = orderForm.querySelector("[data-add-line]");

  function updateRows() {
    const visible = [...rows.querySelectorAll("[data-order-line]:not([hidden])")];
    addButton.disabled = visible.length >= 50 || Number(totalForms.value) >= 100;
    for (const row of visible) {
      row.querySelector("[data-remove-line]").disabled = visible.length === 1;
    }
  }

  addButton.addEventListener("click", () => {
    const index = Number(totalForms.value);
    if (index >= 100) return;
    rows.insertAdjacentHTML("beforeend", template.innerHTML.replaceAll("__prefix__", String(index)));
    totalForms.value = index + 1;
    rows.lastElementChild.querySelector("select").focus();
    updateRows();
  });

  rows.addEventListener("click", (event) => {
    const button = event.target.closest("[data-remove-line]");
    if (!button) return;
    const row = button.closest("[data-order-line]");
    row.querySelector("input[name$='-DELETE']").checked = true;
    row.hidden = true;
    addButton.focus();
    updateRows();
  });

  updateRows();
}
