"use strict";
document.addEventListener("DOMContentLoaded", function () {
  document.querySelector("[data-packaging-error]")?.focus();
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
    const reviewUnit = review.querySelector("[data-review-selling-unit]");
    if (reviewUnit && typeof review.requestSubmit === "function") {
      reviewUnit.hidden = true;
      sellingUnit.addEventListener("change", function () { review.requestSubmit(reviewUnit); });
    }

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
    updateProgress();
    progress.hidden = pieces.length === 0;
  }
  const form = document.querySelector("[data-counted-containers]");
  if (!form) return;
  const add = form.querySelector("[data-counted-add]");
  if (!add) return;
  const rows = form.querySelector("[data-counted-rows]");
  const progress = form.querySelector("[data-counted-progress]");
  const expected = Number(progress.dataset.countedProgress);
  const formatCount = new Intl.NumberFormat("en-TZ");
  const updateCount = function () {
    let sum = 0;
    for (const row of rows.querySelectorAll("[data-counted-row]")) {
      if (row.querySelector('[name$="-DELETE"]').checked) continue;
      const quantity = Number(row.querySelector('[name$="-quantity"]').value);
      if (!Number.isSafeInteger(quantity) || quantity < 0) {
        progress.textContent = "Enter a whole number in each row.";
        return;
      }
      sum += quantity;
    }
    const difference = expected - sum;
    const summary = "You have counted " + formatCount.format(sum) + " " + progress.dataset.unit + ". ";
    if (difference > 0) {
      progress.textContent = summary + "Count " + formatCount.format(difference) + " " + progress.dataset.unit + " more.";
    } else if (difference < 0) {
      progress.textContent = summary + "Over by " + formatCount.format(-difference) + " " + progress.dataset.unit + ".";
    } else {
      progress.textContent = summary + "The count matches your stock.";
    }
  };
  rows.addEventListener("input", updateCount);
  updateCount();
  progress.hidden = false;
  add.addEventListener("click", function () {
    const total = form.querySelector('[name="counted-TOTAL_FORMS"]');
    const index = Number(total.value);
    if (!Number.isInteger(index) || index < 0 || index >= 2000) return;
    const holder = document.createElement("div");
    holder.innerHTML = form.querySelector("[data-counted-empty]").innerHTML.replace(/__prefix__/g, String(index));
    const row = holder.firstElementChild;
    rows.appendChild(row);
    total.value = String(index + 1);
    row.querySelector("select").focus();
    updateCount();
  });
});
