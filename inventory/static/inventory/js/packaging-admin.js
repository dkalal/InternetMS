"use strict";
document.addEventListener("DOMContentLoaded", function () {
  const transports = {
    counted: {pattern: /^counted-/, name: "counted_payload"},
    cart: {pattern: /^container_[0-9]+$/, name: "container_payload"},
    invoice: {pattern: /^line_[0-9]+_container_[0-9]+$/, name: "selection_payload"}
  };
  document.querySelectorAll("[data-packaging-transport]").forEach(function (target) {
    const spec = transports[target.dataset.packagingTransport];
    if (!spec) return;
    target.addEventListener("formdata", function (event) {
      const fields = {};
      Array.from(event.formData.keys()).forEach(function (name) {
        if (!spec.pattern.test(name)) return;
        fields[name] = String(event.formData.get(name));
        event.formData.delete(name);
      });
      if (Object.keys(fields).length) event.formData.set(spec.name, JSON.stringify(fields));
    });
  });
  const review = document.querySelector("[data-piece-review]");
  if (review) {
    const factors = JSON.parse(document.getElementById("cart-piece-factors").textContent);
    const sellingUnit = review.elements.sale_packaging;
    const quantity = review.elements.quantity;
    const pieces = Array.from(review.querySelectorAll("[data-piece-quantity]"));
    const progress = review.querySelector("[data-piece-progress]");
    const format = new Intl.NumberFormat(document.documentElement.lang || undefined);

    const updateProgress = function () {
      const entered = Number(quantity.value);
      const required = entered * Number(factors[sellingUnit.value]);
      const amounts = pieces.map(function (field) { return Number(field.value); });
      const allocated = amounts.reduce(function (total, amount) { return total + amount; }, 0);
      const difference = required - allocated;

      if (!Number.isSafeInteger(entered) || !Number.isSafeInteger(required) || required <= 0) {
        progress.textContent = "Enter a whole quantity to see how many base units to allocate.";
      } else if (amounts.some(function (amount) { return !Number.isSafeInteger(amount) || amount < 0; })) {
        progress.textContent = "Enter nonnegative whole base units for each piece.";
      } else {
        const summary = format.format(allocated) + " of " + format.format(required) + " base units allocated.";
        if (difference > 0) {
          progress.textContent = summary + " Allocate " + format.format(difference) + " more.";
        } else if (difference < 0) {
          progress.textContent = summary + " Remove " + format.format(-difference) + ".";
        } else {
          progress.textContent = summary;
        }
      }
    };
    review.addEventListener("input", updateProgress);
    sellingUnit.addEventListener("change", updateProgress);
    updateProgress();
    progress.hidden = false;
  }
  const form = document.querySelector("[data-counted-containers]");
  if (!form) return;
  const add = form.querySelector("[data-counted-add]");
  if (!add) return;
  add.addEventListener("click", function () {
    const total = form.querySelector('[name="counted-TOTAL_FORMS"]');
    const index = Number(total.value);
    if (!Number.isInteger(index) || index < 0 || index >= 2000) return;
    const holder = document.createElement("div");
    holder.innerHTML = form.querySelector("[data-counted-empty]").innerHTML.replace(/__prefix__/g, String(index));
    form.querySelector("[data-counted-rows]").appendChild(holder.firstElementChild);
    total.value = String(index + 1);
  });
});
