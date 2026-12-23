(function () {
  "use strict";

  function ready(callback) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", callback);
    else callback();
  }

  function number(value) {
    var parsed = parseFloat(value || "0");
    return isFinite(parsed) ? parsed : 0;
  }

  ready(function () {
    var quantityFormatter = new Intl.NumberFormat("en-TZ", { maximumFractionDigits: 6 });
    var tzsDisplayFormatter = new Intl.NumberFormat("en-TZ", { maximumFractionDigits: 2 });
    var productForm = document.querySelector("[data-product-form]");
    if (productForm) {
      var itemType = document.getElementById("id_item_type");
      var trackStock = document.getElementById("id_track_stock");
      var serialized = document.getElementById("id_is_serialized");
      var trackExpiry = document.getElementById("id_track_expiry");
      var buying = document.getElementById("id_buying_price");
      var selling = document.getElementById("id_selling_price");
      var technician = document.getElementById("id_technician_price");
      var wholesaleToggle = document.getElementById("id_allow_wholesale");
      var wholesalePanel = document.querySelector("[data-wholesale-panel]");

      function money(value) {
        if (value === null || !isFinite(value)) return "—";
        return tzsDisplayFormatter.format(value) + " TZS";
      }

      function optionalNumber(input) {
        if (!input || input.value === "") return null;
        var value = parseFloat(input.value);
        return isFinite(value) ? value : null;
      }

      function syncProductFields(changedInput) {
        var service = itemType && itemType.value === "service";
        if (!service && changedInput === serialized && serialized.checked && trackStock && !trackStock.disabled) {
          trackStock.checked = true;
        }
        if (changedInput === trackStock && !trackStock.checked) {
          if (serialized && !serialized.disabled) serialized.checked = false;
          if (trackExpiry && !trackExpiry.disabled) trackExpiry.checked = false;
        }
        document.querySelectorAll("[data-physical-only]").forEach(function (element) {
          element.classList.toggle("hidden", service && !element.querySelector('[role="alert"]'));
        });
        var stockEnabled = !service && trackStock && trackStock.checked;
        document.querySelectorAll("[data-stock-only]").forEach(function (element) {
          element.classList.toggle("hidden", !stockEnabled && !element.querySelector('[role="alert"]'));
        });
        var serialEnabled = stockEnabled && serialized && serialized.checked;
        document.querySelectorAll("[data-serialized-only]").forEach(function (element) {
          element.classList.toggle("hidden", !serialEnabled);
        });
        document.querySelectorAll("[data-product-type-summary]").forEach(function (summary) {
          summary.textContent = service
            ? "Services are available for quotations and invoices but do not use stock, serial, expiry, or reorder controls."
            : "Physical items can use stock, serial, expiry, and reorder controls. Stock balances are created through receiving and authorized adjustments.";
        });
      }

      function syncPricing() {
        var buy = optionalNumber(buying);
        var sell = optionalNumber(selling);
        var effective = sell;
        var technicianValue = optionalNumber(technician);
        var effectiveTechnician = technicianValue !== null ? technicianValue : sell;
        var profit = buy !== null && effective !== null ? effective - buy : null;
        var margin = document.querySelector("[data-product-margin]");
        var marginRate = document.querySelector("[data-product-margin-rate]");
        var standardSelling = document.querySelector("[data-product-standard-selling]");
        var effectiveTechnicianNode = document.querySelector("[data-product-effective-technician]");
        var summary = document.querySelector("[data-product-pricing-summary]");
        var summaryReady = buy !== null && sell !== null && sell > 0 && buying.validity.valid && selling.validity.valid && (!technician || technician.validity.valid);
        if (summary) summary.hidden = !summaryReady;
        var placeholder = document.querySelector("[data-product-pricing-placeholder]");
        if (placeholder) placeholder.hidden = summaryReady;
        if (margin) margin.textContent = money(profit);
        if (marginRate) marginRate.textContent = profit !== null && effective ? ((profit / effective) * 100).toFixed(2) + "%" : "—";
        if (standardSelling) standardSelling.textContent = money(effective);
        if (effectiveTechnicianNode) effectiveTechnicianNode.textContent = money(effectiveTechnician);
      }

      function syncWholesale() {
        if (wholesalePanel && wholesaleToggle) wholesalePanel.classList.toggle("hidden", !wholesaleToggle.checked && !wholesalePanel.querySelector('[role="alert"]'));
      }

      [itemType, trackStock, serialized].forEach(function (input) {
        if (input) input.addEventListener("change", function () { syncProductFields(input); });
      });
      [buying, selling, technician].forEach(function (input) {
        if (input) input.addEventListener("input", syncPricing);
      });
      if (wholesaleToggle) wholesaleToggle.addEventListener("change", syncWholesale);
      syncProductFields(null);
      syncPricing();
      syncWholesale();
    }

    var cartLineForm = document.querySelector("[data-cart-line-form]");
    if (cartLineForm) {
      var serialPicker = cartLineForm.querySelector("[data-serial-picker]");
      var productSelect = document.getElementById("id_product");
      if (productSelect) {
        productSelect.addEventListener("change", function () {
          var selectedProduct = productSelect.value;
          if (!selectedProduct) return;
          var url = new URL(window.location.href);
          url.searchParams.set("product", selectedProduct);
          window.location.assign(url.toString());
        });
      }
      if (serialPicker) {
        var serialSearch = serialPicker.querySelector("[data-serial-search]");
        var serialOptions = Array.prototype.slice.call(serialPicker.querySelectorAll("[data-serial-option]"));
        var selectedOutput = serialPicker.querySelector("[data-serial-selected]");
        var requiredOutput = serialPicker.querySelector("[data-serial-required]");
        var quantityInput = document.getElementById("id_quantity");

        function syncSerialPicker() {
          var selected = serialOptions.filter(function (option) {
            var input = option.querySelector("input");
            return input && input.checked;
          }).length;
          if (selectedOutput) selectedOutput.textContent = String(selected);
          if (requiredOutput) requiredOutput.textContent = String(Math.max(1, Math.floor(number(quantityInput && quantityInput.value))));
        }

        function filterSerials() {
          var term = serialSearch ? serialSearch.value.trim().toLowerCase() : "";
          serialOptions.forEach(function (option) {
            option.hidden = Boolean(term && option.textContent.toLowerCase().indexOf(term) === -1);
          });
        }

        if (serialSearch) serialSearch.addEventListener("input", filterSerials);
        if (quantityInput) quantityInput.addEventListener("input", syncSerialPicker);
        serialOptions.forEach(function (option) {
          var input = option.querySelector("input");
          if (input) input.addEventListener("change", syncSerialPicker);
        });
        syncSerialPicker();
      }
    }

    var formset = document.querySelector("[data-purchase-formset]");
    if (formset) {
      var totalForms = document.getElementById("id_lines-TOTAL_FORMS");
      var template = document.getElementById("purchase-line-template");
      var addButton = document.querySelector("[data-add-purchase-line]");
      var purchaseForm = formset.closest("form");
      var productSearchUrl = purchaseForm ? purchaseForm.dataset.productSearchUrl : "";
      var metaNode = document.getElementById("purchase-product-meta");
      var productMeta = metaNode ? JSON.parse(metaNode.textContent) : {};
      var trackingPanel = document.querySelector('[data-tracking-panel]');
      var trackingFields = trackingPanel && trackingPanel.querySelector('[data-tracking-fields]');
      var workspaceColumns = document.querySelector('[data-purchase-grid-layout]');
      var selectedLine = null;

      function fieldFor(line, suffix) {
        return line.querySelector('[name$="-' + suffix + '"]') ||
          (selectedLine === line ? trackingFields.querySelector('[name$="-' + suffix + '"]') : null);
      }

      function closeLineDetails() {
        if (!selectedLine) return;
        selectedLine.querySelector('[data-open-line-details]').setAttribute('aria-expanded', 'false');
        selectedLine.classList.remove('is-selected');
        ['tracking', 'serials', 'expiry'].forEach(function (kind) {
          var field = trackingFields.querySelector('[data-line-' + kind + ']');
          if (field) selectedLine.querySelector('[data-line-fields]').appendChild(field);
        });
        selectedLine = null;
        trackingPanel.hidden = true;
        trackingPanel.style.display = 'none';
        workspaceColumns.classList.remove('has-tracking');
        workspaceColumns.appendChild(trackingPanel);
      }

      function productName(product, meta) {
        if (meta && meta.name) return meta.name;
        return product && product.value && product.selectedIndex >= 0
          ? product.options[product.selectedIndex].textContent.split(' · ')[0] : 'Choose a product';
      }

      function placeTrackingPanel() {
        if (!selectedLine) return;
        var useAside = getComputedStyle(workspaceColumns).getPropertyValue('--purchase-tracking-aside').trim() === '1';
        var host = useAside ? workspaceColumns : selectedLine.querySelector('[data-inline-tracking-host]');
        if (trackingPanel.parentNode === host) return;
        var focused = document.activeElement;
        host.appendChild(trackingPanel);
        if (trackingPanel.contains(focused)) focused.focus({ preventScroll: true });
      }

      function openLineDetails(line) {
        if (!trackingPanel) return;
        if (selectedLine === line) return;
        closeLineDetails();
        selectedLine = line;
        ['tracking', 'serials', 'expiry'].forEach(function (kind) {
          var field = line.querySelector('[data-line-' + kind + ']');
          if (field) trackingFields.appendChild(field);
        });
        line.querySelector('[data-open-line-details]').setAttribute('aria-expanded', 'true');
        line.classList.add('is-selected');
        trackingPanel.hidden = false;
        trackingPanel.style.display = 'flex';
        workspaceColumns.classList.add('has-tracking');
        placeTrackingPanel();
        syncLine(line);
        var error = trackingFields.querySelector('[role="alert"]');
        var focusField = error && error.parentNode.querySelector('input:not([type="hidden"]), textarea');
        if (!focusField) focusField = trackingFields.querySelector('input:not([type="hidden"]), textarea');
        if (focusField) focusField.focus();
      }

      purchaseForm.addEventListener('jims:serial-focus', function (event) {
        var prefix = event.target.name.replace(/-serial_numbers$/, '');
        var product = Array.from(purchaseForm.elements).find(function (field) { return field.name === prefix + '-product'; });
        if (product) openLineDetails(product.closest('[data-purchase-line]'));
      });

      if (trackingPanel) trackingPanel.querySelector('[data-close-line-details]').addEventListener('click', function () {
        var button = selectedLine && selectedLine.querySelector('[data-open-line-details]');
        closeLineDetails();
        if (button) button.focus();
      });

      function activeLines() {
        return Array.prototype.filter.call(formset.querySelectorAll("[data-purchase-line]"), function (line) {
          var deletion = line.querySelector("input[name$='-DELETE']");
          return !line.classList.contains("hidden") && !(deletion && deletion.checked);
        });
      }

      function syncDuplicateWarnings() {
        var counts = {};
        activeLines().forEach(function (line) {
          var select = line.querySelector("select[name$='-product']");
          if (select && select.value) counts[select.value] = (counts[select.value] || 0) + 1;
        });
        activeLines().forEach(function (line) {
          var select = line.querySelector("select[name$='-product']");
          var hint = line.querySelector("[data-product-hint]");
          if (select && select.value && counts[select.value] > 1 && hint) {
            var repeatedMeta = productMeta[select.value];
            hint.textContent = 'SKU: ' + (repeatedMeta ? repeatedMeta.sku : '—') + ' · Repeated product; check batch/expiry details.';
            hint.classList.add('is-duplicate');
          } else if (hint) {
            hint.classList.remove('is-duplicate');
            var meta = select && select.value ? productMeta[select.value] : null;
            hint.textContent = meta ? 'SKU: ' + meta.sku : '';
          }
        });
      }

      function enhanceProductSelect(select, line) {
        if (!select || select.dataset.remoteReady === "true" || !productSearchUrl) return;
        select.dataset.remoteReady = "true";
        select.hidden = true;
        // Tailwind's `block` utility on Django form widgets can override the
        // browser's default `[hidden]` rule. Keep the tenant-filtered select as
        // the submitted source of truth, but make it reliably non-visual once
        // the remote combobox has taken over the interaction.
        select.style.setProperty("display", "none", "important");
        select.setAttribute("aria-hidden", "true");
        select.tabIndex = -1;

        var wrapper = document.createElement("div");
        wrapper.className = "relative";
        var input = document.createElement("input");
        input.type = "search";
        input.autocomplete = "off";
        input.className = "block min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/30";
        input.placeholder = "Search name, SKU, brand or model…";
        input.setAttribute("aria-label", "Product search");
        input.setAttribute("role", "combobox");
        input.setAttribute("aria-autocomplete", "list");
        input.setAttribute("aria-expanded", "false");
        input.id = select.id + '-search';
        input.dataset.purchaseProductSearch = 'true';
        var list = document.createElement("div");
        list.className = "absolute z-40 mt-1 hidden max-h-64 w-full overflow-y-auto rounded-lg border border-slate-200 bg-white p-1 shadow-xl";
        list.setAttribute("role", "listbox");
        list.id = select.id + '-results';
        input.setAttribute('aria-controls', list.id);
        wrapper.appendChild(input);
        wrapper.appendChild(list);
        select.parentNode.insertBefore(wrapper, select);

        var selectedOption = select.options[select.selectedIndex];
        if (select.value && selectedOption) input.value = productName(select, productMeta[select.value]);
        var timer = null;
        var controller = null;

        function closeList() {
          list.classList.add("hidden");
          input.setAttribute("aria-expanded", "false");
        }

        function renderResults(results) {
          list.replaceChildren();
          if (!results.length) {
            var empty = document.createElement("p");
            empty.className = "px-3 py-2 text-sm text-slate-500";
            empty.textContent = "No matching stock products.";
            list.appendChild(empty);
          }
          results.forEach(function (result) {
            var button = document.createElement("button");
            button.type = "button";
            button.className = "block w-full rounded-md px-3 py-2 text-left hover:bg-slate-100 focus:bg-slate-100 focus:outline-none";
            button.setAttribute("role", "option");
            var title = document.createElement("span");
            title.className = "block text-sm font-semibold text-slate-900";
            title.textContent = result.name;
            var detail = document.createElement("span");
            detail.className = "block text-xs text-slate-500";
            detail.textContent = [result.sku || "No SKU", result.unit || "Unit", result.brand, result.model_number].filter(Boolean).join(" / ");
            button.appendChild(title);
            button.appendChild(detail);
            button.addEventListener("click", function () {
              var option = new Option(result.text, String(result.id), true, true);
              select.replaceChildren(new Option("Select a product", ""), option);
              productMeta[String(result.id)] = {
                name: result.name || result.text,
                sku: result.sku || "",
                base_unit: result.unit || "Unit",
                serialized: Boolean(result.serialized),
                expiry: Boolean(result.expiry),
                buying_price: result.buying_price,
                selling_price: result.selling_price,
                packaging_enabled: result.packaging_enabled, packaging_version: result.packaging_version, packaging_options: result.packaging_options
              };
              input.value = result.name || result.text;
              closeList();
              select.dispatchEvent(new Event("change", { bubbles: true }));
            });
            list.appendChild(button);
          });
          list.classList.remove("hidden");
          input.setAttribute("aria-expanded", "true");
        }

        function renderMessage(message, error) {
          list.replaceChildren();
          var status = document.createElement("p");
          status.className = "px-3 py-2 text-sm " + (error ? "text-rose-700" : "text-slate-500");
          status.textContent = message;
          list.appendChild(status);
          list.classList.remove("hidden");
          input.setAttribute("aria-expanded", "true");
        }

        function search() {
          if (controller) controller.abort();
          controller = new AbortController();
          renderMessage("Searching products…", false);
          var url = productSearchUrl + "?q=" + encodeURIComponent(input.value.trim());
          fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" }, signal: controller.signal })
            .then(function (response) {
              if (!response.ok) throw new Error("Product search failed");
              return response.json();
            })
            .then(function (payload) { renderResults(payload.results || []); })
            .catch(function (error) {
              if (error.name !== "AbortError") renderMessage("Products could not be loaded. Try again.", true);
            });
        }

        input.addEventListener("focus", search);
        input.addEventListener("input", function () {
          window.clearTimeout(timer);
          timer = window.setTimeout(search, 200);
        });
        input.addEventListener("keydown", function (event) {
          if (event.key === "Escape") closeList();
          if (event.key === "ArrowDown" && !list.classList.contains("hidden")) {
            event.preventDefault();
            var firstResult = list.querySelector("button[role='option']");
            if (firstResult) firstResult.focus();
          }
        });
        list.addEventListener("keydown", function (event) {
          var options = Array.prototype.slice.call(list.querySelectorAll("button[role='option']"));
          var index = options.indexOf(document.activeElement);
          if (event.key === "ArrowDown" && index > -1) {
            event.preventDefault();
            options[Math.min(index + 1, options.length - 1)].focus();
          } else if (event.key === "ArrowUp" && index > -1) {
            event.preventDefault();
            if (index === 0) input.focus(); else options[index - 1].focus();
          } else if (event.key === "Escape") {
            closeList();
            input.focus();
          }
        });
        document.addEventListener("click", function (event) {
          if (!wrapper.contains(event.target)) closeList();
        });
      }

      function syncLine(line) {
        var product = line.querySelector("select[name$='-product']");
        var meta = product ? productMeta[product.value] : null;
        ['tracking', 'serials', 'expiry'].forEach(function (kind) {
          var field = line.querySelector('[data-line-' + kind + ']') ||
            (selectedLine === line ? trackingFields.querySelector('[data-line-' + kind + ']') : null);
          if (field) field.classList.toggle('hidden', selectedLine !== line ||
            (kind === 'serials' && !(meta && meta.serialized) && !field.querySelector('[role="alert"]')) ||
            (kind === 'expiry' && !(meta && meta.expiry) && !field.querySelector('[role="alert"]')));
        });
        line.querySelector('.purchase-cell-product').classList.toggle('has-product', Boolean(product && product.value));
        var unit = line.querySelector("[data-product-unit]");
        if (unit) unit.textContent = meta ? meta.base_unit : '—';
        var quantity = line.querySelector("input[name$='-quantity']");
        var unitCost = line.querySelector("input[name$='-unit_cost']");
        var pack = line.querySelector('[name$="-purchase_packaging"]');
        var config = line.querySelector('[name$="-purchase_configuration"]');
        var packFields = line.querySelector('[data-purchase-unit-fields]');
        if (packFields) packFields.classList.toggle('hidden', !(meta && meta.packaging_enabled));
        if (pack && pack.dataset.product !== (product ? product.value : '')) {
          var changedProduct = pack.dataset.product != null && pack.dataset.product !== (product ? product.value : '');
          var previous = changedProduct ? '' : pack.value;
          pack.replaceChildren(new Option(meta ? meta.base_unit : 'Base unit', ''));
          ((meta && meta.packaging_options) || []).forEach(function (option) { pack.add(new Option(option.label, String(option.id))); });
          pack.value = previous;
          pack.dataset.product = product ? product.value : '';
          if (config && meta && (!config.value || changedProduct)) config.value = meta.packaging_version;
        }
        if (pack && !pack.dataset.bound) {
          pack.dataset.bound = '1';
          pack.addEventListener('change', function () { if (config && productMeta[product.value]) config.value = productMeta[product.value].packaging_version; if (unitCost) unitCost.value = ''; syncLine(line); });
        }
        if (quantity) { quantity.step = meta && meta.packaging_enabled ? '1' : '0.000001'; quantity.min = meta && meta.packaging_enabled ? '1' : '0.000001'; }
        var option = meta && (meta.packaging_options || []).find(function (row) { return pack && String(row.id) === pack.value; });
        var impact = line.querySelector('[data-base-impact]');
        if (impact) impact.textContent = meta && meta.packaging_enabled ?
          (quantity.value || '0') + ' x ' + (option ? number(option.factor) : 1) + ' = ' +
          (number(quantity.value) * (option ? number(option.factor) : 1)) + ' ' + meta.base_unit : '';
        if (unitCost) unitCost.setAttribute('aria-label', 'Cost per ' + (option ? option.label : (meta ? meta.base_unit : 'unit')));
        var priceHint = line.querySelector("[data-buying-price-hint]");
        if (priceHint) priceHint.textContent = purchaseBuyingHint(meta);
        var sellingHint = line.querySelector("[data-selling-price-hint]");
        if (sellingHint) sellingHint.textContent = meta && meta.selling_price != null
          ? 'per ' + (meta.base_unit || 'unit') : '';
        var total = line.querySelector("[data-line-total]");
        if (total) total.textContent = product && product.value
          ? tzsDisplayFormatter.format(number(quantity && quantity.value) * number(unitCost && unitCost.value)) : '—';
        var serials = fieldFor(line, 'serial_numbers');
        var expiry = fieldFor(line, 'expiry_date');
        var batch = fieldFor(line, 'batch_reference');
        var serialValues = serials ? serials.value.replace(/,/g, '\n').split(/\n/).map(function (part) { return part.trim(); }).filter(Boolean) : [];
        var count = serialValues.length;
        var needed = number(quantity && quantity.value);
        var uniqueSerials = new Set(serialValues.map(function (value) { return value.toUpperCase(); })).size === count;
        var serialsComplete = needed > 0 && Number.isInteger(needed) && count === needed && uniqueSerials;
        var incomplete = Boolean(meta && ((meta.serialized && !serialsComplete) || (meta.expiry && expiry && !expiry.value)));
        if (selectedLine === line) {
          trackingPanel.querySelector('[data-tracking-title]').textContent = 'Line ' + (activeLines().indexOf(line) + 1) + ' · Tracking details';
          trackingPanel.querySelector('[data-tracking-product]').textContent = productName(product, meta);
          trackingPanel.querySelector('[data-tracking-sku]').textContent = meta ? 'SKU: ' + meta.sku : '';
          trackingPanel.querySelector('[data-tracking-quantity]').textContent = (quantity.value || '—') + ' ' + (meta ? meta.base_unit : '');
          var status = trackingPanel.querySelector('[data-tracking-status]');
          status.textContent = meta && meta.serialized
            ? count + ' of ' + needed + ' serials entered' + (!uniqueSerials ? ' · Remove duplicates' : '')
            : meta && meta.expiry && expiry && !expiry.value ? 'Expiry required before receiving.' : '';
          status.classList.toggle('is-complete', Boolean(meta && meta.serialized && serialsComplete));
        }
        var detail = line.querySelector('[data-open-line-details]');
        if (detail) {
          detail.textContent = meta && meta.serialized ? 'Serials ' + count + '/' + needed :
            meta && meta.expiry ? (expiry && expiry.value ? 'Expiry set' : 'Expiry required') : batch && batch.value ? 'Batch set' : 'Add details';
          detail.setAttribute('aria-label', 'Tracking details for line ' + (activeLines().indexOf(line) + 1) + ': ' + detail.textContent);
          if (line.dataset.lineInvalid === 'true') {
            var hiddenError = line.querySelector('[data-line-tracking] [role="alert"], [data-line-serials] [role="alert"], [data-line-expiry] [role="alert"]') ||
              (selectedLine === line ? trackingFields.querySelector('[role="alert"]') : null);
            if (hiddenError) detail.textContent = 'Check details';
          }
          detail.classList.toggle('is-incomplete', incomplete || detail.textContent === 'Check details');
          detail.classList.toggle('is-complete', Boolean(meta && meta.serialized && serialsComplete));
        }
        syncDuplicateWarnings();
        syncSummary();
      }

      function syncSummary() {
        var allLines = activeLines();
        allLines.forEach(function (line, index) {
          line.querySelector('[data-line-number]').textContent = String(index + 1);
          var details = line.querySelector('[data-open-line-details]');
          details.setAttribute('aria-label', 'Tracking details for line ' + (index + 1) + ': ' +
            (details.textContent === '—' ? 'Add batch reference' : details.textContent));
        });
        if (selectedLine) trackingPanel.querySelector('[data-tracking-title]').textContent =
          'Line ' + (allLines.indexOf(selectedLine) + 1) + ' · Tracking details';
        var lines = allLines.filter(function (line) { var product = line.querySelector('select[name$="-product"]'); return product && product.value; });
        var count = document.querySelector('[data-purchase-line-count]');
        var estimated = document.querySelector('[data-purchase-estimated-total]');
        if (count) count.textContent = String(lines.length);
        if (estimated) estimated.textContent = tzsDisplayFormatter.format(lines.reduce(function (sum, line) {
          return sum + number(fieldFor(line, 'quantity').value) * number(fieldFor(line, 'unit_cost').value);
        }, 0));
      }

      function formatPurchaseCost(value) {
        return String(value).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
      }

      function purchaseBuyingHint(meta) {
        if (!meta || meta.buying_price == null) return '';
        var hint = 'Buying: TZS ' + formatPurchaseCost(meta.buying_price) + ' / ' + meta.base_unit;
        ((meta.packaging_enabled && meta.packaging_options) || []).forEach(function (option) {
          if (option.estimated_buying_cost != null) {
            hint += ' · Estimated: TZS ' + formatPurchaseCost(option.estimated_buying_cost) + ' / ' + option.label;
          }
        });
        return hint;
      }

      function applyBuyingPrice(line) {
        var product = line.querySelector("select[name$='-product']");
        var meta = product && productMeta[product.value];
        var cost = line.querySelector("input[name$='-unit_cost']");
        // Only an explicit product selection supplies a default. Loading a draft,
        // validation rerender, and edits to quantity/cost preserve entered values.
        if (cost) cost.value = meta && meta.buying_price != null ? formatPurchaseCost(meta.buying_price) : "";
        var sellingPrice = line.querySelector("input[name$='-standard_selling_price']");
        var sellingHint = line.querySelector("[data-selling-price-hint]");
        if (sellingPrice) sellingPrice.value = meta && meta.selling_price != null
          ? formatPurchaseCost(meta.selling_price) : '';
        if (sellingHint) sellingHint.textContent = meta && meta.selling_price != null
          ? 'per ' + (meta.base_unit || 'unit') : '';
      }

      function bindLine(line) {
        var product = line.querySelector("select[name$='-product']");
        enhanceProductSelect(product, line);
        if (product) product.addEventListener("change", function () { applyBuyingPrice(line); syncLine(line); });
        var details = line.querySelector('[data-open-line-details]');
        if (details) details.addEventListener('click', function () { openLineDetails(line); });
        line.querySelectorAll("input[name$='-quantity'], input[name$='-unit_cost']").forEach(function (input) {
          input.addEventListener("input", function () { syncLine(line); });
        });
        line.querySelectorAll('[name$="-batch_reference"], [name$="-expiry_date"], [name$="-serial_numbers"]').forEach(function (input) {
          input.addEventListener('input', function () { syncLine(line); });
        });
        var remove = line.querySelector("[data-remove-line]");
        if (remove) {
          remove.addEventListener("click", function () {
            if (selectedLine === line) closeLineDetails();
            var deletion = line.querySelector("input[name$='-DELETE']");
            if (deletion) deletion.checked = true;
            line.querySelectorAll("input, select, textarea").forEach(function (field) {
              if (field !== deletion && field.type !== 'hidden') field.disabled = true;
            });
            line.classList.add("hidden");
            syncDuplicateWarnings();
            syncSummary();
            purchaseForm.dispatchEvent(new Event('jims:serials-changed'));
          });
        }
        var existingDeletion = line.querySelector("input[name$='-DELETE']");
        if (existingDeletion && existingDeletion.checked) {
          line.classList.add('hidden');
          line.querySelectorAll('input, select, textarea').forEach(function (field) {
            if (field !== existingDeletion && field.type !== 'hidden') field.disabled = true;
          });
        }
        syncLine(line);
      }

      function appendLine(result) {
        var index = parseInt(totalForms.value, 10);
        var wrapper = document.createElement("div");
        wrapper.innerHTML = template.innerHTML.replace(/__prefix__/g, String(index)).trim();
        var line = wrapper.firstElementChild;
        if (result) {
          var select = line.querySelector("select[name$='-product']");
          select.replaceChildren(new Option("Select a product", ""), new Option(result.text, String(result.id), true, true));
          productMeta[String(result.id)] = {
            name: result.name || result.text,
            sku: result.sku || "",
            base_unit: result.unit || "Unit",
            serialized: Boolean(result.serialized),
            expiry: Boolean(result.expiry),
            buying_price: result.buying_price,
            selling_price: result.selling_price,
            packaging_enabled: result.packaging_enabled, packaging_version: result.packaging_version, packaging_options: result.packaging_options
          };
        }
        formset.appendChild(line);
        totalForms.value = String(index + 1);
        if (result) applyBuyingPrice(line);
        bindLine(line);
        return line;
      }

      formset.querySelectorAll("[data-purchase-line]").forEach(bindLine);
      var firstInvalid = formset.querySelector('[data-line-invalid="true"]');
      if (firstInvalid) {
        var trackingError = firstInvalid.querySelector('[data-line-tracking] [role="alert"], [data-line-serials] [role="alert"], [data-line-expiry] [role="alert"]');
        if (trackingError) openLineDetails(firstInvalid);
        firstInvalid.scrollIntoView({ block: 'center' });
      }
      if (window.ResizeObserver) new ResizeObserver(placeTrackingPanel).observe(workspaceColumns);
      else window.addEventListener('resize', placeTrackingPanel);
      if (addButton && totalForms && template) {
        addButton.addEventListener("click", function () {
          var line = appendLine(null);
          var first = line.querySelector("input[type='search'], input:not([type='hidden'])");
          if (first) first.focus();
        });
      }

      var createDialog = document.querySelector("[data-create-record-dialog]");
      var createFrame = createDialog && createDialog.querySelector("[data-create-record-frame]");
      var createTrigger = null;
      var createDirty = false;
      var createSaving = false;
      if (createDialog && createFrame && purchaseForm) {
        var createTitle = createDialog.querySelector("[data-create-record-title]");
        var createLoading = createDialog.querySelector("[data-create-record-loading]");
        var createClose = createDialog.querySelector("[data-close-create-record]");
        var createPanel = createDialog.querySelector("[data-create-record-panel]");
        var createStatus = purchaseForm.querySelector("[data-create-record-status]");
        var supplierSelect = document.getElementById("id_supplier");

        function remainingPurchaseRows() {
          var importField = purchaseForm.querySelector("[data-import-rows]");
          try {
            var imported = importField && importField.value ? JSON.parse(importField.value) : [];
            if (Array.isArray(imported)) return Math.max(0, 250 - Number(totalForms.value) - imported.length);
          } catch (error) { /* The draft can contain rejected import data. */ }
          return 0;
        }

        function closeCreateDialog(force) {
          if (!force && createSaving) return;
          if (!force && createDirty && !window.confirm("Discard the details entered in this form?")) return;
          try {
            createFrame.contentDocument.querySelectorAll("form[data-unsaved-form], form[data-purchase-modal]").forEach(function (form) {
              form.dispatchEvent(new Event("jims:discard"));
            });
          } catch (error) { /* The frame may still be loading. */ }
          createDialog.classList.add("hidden");
          createDialog.classList.remove("flex");
          document.body.classList.remove("overflow-hidden");
          createFrame.removeAttribute("src");
          createFrame.classList.add("hidden");
          createDirty = false;
          createSaving = createClose.disabled = false;
          if (createTrigger) createTrigger.focus();
          createTrigger = null;
        }

        document.querySelectorAll("[data-create-record-url]").forEach(function (trigger) {
          trigger.addEventListener("click", function (event) {
            event.preventDefault();
            var url = new URL(trigger.dataset.createRecordUrl, window.location.origin);
            var isProduct = trigger.dataset.createRecordKind === "product";
            createStatus.textContent = "";
            if (isProduct) {
              var remaining = remainingPurchaseRows();
              if (!remaining) {
                createStatus.textContent = "Check the imported rows and the 250-row purchase limit before creating products here.";
                return;
              }
              url.searchParams.set("remaining", String(remaining));
            }
            createTrigger = trigger;
            createDirty = false;
            createPanel.classList.toggle("purchase-create-products-panel", isProduct);
            createTitle.textContent = isProduct ? "Add products to purchase" : "New supplier";
            createLoading.classList.remove("hidden");
            createFrame.classList.add("hidden");
            createFrame.title = createTitle.textContent + " form";
            createDialog.classList.remove("hidden");
            createDialog.classList.add("flex");
            document.body.classList.add("overflow-hidden");
            createClose.focus();
            createFrame.src = url.href;
          });
        });
        createClose.addEventListener("click", function () { closeCreateDialog(false); });
        createDialog.addEventListener("click", function (event) {
          if (event.target === createDialog) closeCreateDialog(false);
        });
        createDialog.addEventListener("keydown", function (event) {
          if (event.key === "Escape") { event.preventDefault(); closeCreateDialog(false); return; }
          if (event.key !== "Tab") return;
          var elements = [createClose, createFrame].filter(function (node) { return !node.classList.contains("hidden"); });
          if (event.shiftKey && document.activeElement === elements[0]) { event.preventDefault(); elements[elements.length - 1].focus(); }
          else if (!event.shiftKey && document.activeElement === elements[elements.length - 1]) { event.preventDefault(); elements[0].focus(); }
        });
        window.addEventListener("message", function (event) {
          if (event.origin !== window.location.origin || event.source !== createFrame.contentWindow || !createTrigger || !event.data) return;
          var data = event.data;
          if (data.type === "jims-purchase-modal-close") {
            closeCreateDialog(false);
            return;
          }
          if (createTrigger.dataset.createRecordKind !== "product") return;
          if (data.type === "jims-purchase-products-dirty") createDirty = data.dirty;
          if (data.type === "jims-purchase-products-saving") createSaving = createClose.disabled = data.saving;
          if (data.type === "jims-purchase-products-created" && Array.isArray(data.products)) {
            var firstQuantity;
            var products = data.products.slice(0, remainingPurchaseRows());
            products.forEach(function (product) {
              var line = appendLine(product);
              if (!firstQuantity) firstQuantity = line.querySelector("input[name$='-quantity']");
            });
            if (products.length) purchaseForm.dispatchEvent(new Event("input", { bubbles: true }));
            var unavailable = data.unavailable_count + data.products.length - products.length;
            createStatus.textContent = products.length + (products.length === 1 ? " product added to this purchase." : " products added to this purchase.");
            if (unavailable) createStatus.textContent += " " + unavailable + " could not be added. Check the catalog and available purchase rows.";
            closeCreateDialog(true);
            if (firstQuantity) firstQuantity.focus();
          }
        });
        createFrame.addEventListener("load", function () {
          if (!createTrigger) return;
          var frameDocument;
          try { frameDocument = createFrame.contentDocument; } catch (error) { frameDocument = null; }
          if (!frameDocument) return;
          var marker = frameDocument.getElementById("purchase-modal-created");
          if (marker) {
            var created = JSON.parse(marker.textContent);
            if (created.kind === "supplier" && createTrigger.dataset.createRecordKind === "supplier" && supplierSelect) {
              supplierSelect.add(new Option(created.text, String(created.id), true, true));
              supplierSelect.value = String(created.id);
              supplierSelect.dispatchEvent(new Event("change", { bubbles: true }));
              closeCreateDialog(true);
            } else if (created.kind === "product" && createTrigger.dataset.createRecordKind === "product") {
              var line = appendLine(created);
              var quantity = line.querySelector("input[name$='-quantity']");
              closeCreateDialog(true);
              if (quantity) quantity.focus();
            }
            return;
          }
          createLoading.classList.add("hidden");
          createFrame.classList.remove("hidden");
          if (!frameDocument.querySelector("form[data-purchase-modal]")) {
            frameDocument.addEventListener("input", function () { createDirty = true; });
            frameDocument.addEventListener("change", function () { createDirty = true; });
          }
          frameDocument.addEventListener("keydown", function (event) {
            if (frameDocument.querySelector('dialog[open], [role="dialog"]:not([hidden]):not(.hidden)')) return;
            if (event.key === "Escape" && !event.defaultPrevented) {
              event.preventDefault();
              closeCreateDialog(false);
            }
            if (event.key !== "Tab") return;
            var focusable = Array.prototype.filter.call(
              frameDocument.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]'),
              function (node) { return node.tabIndex >= 0 && node.offsetParent !== null; }
            );
            if ((event.shiftKey && document.activeElement === createFrame && frameDocument.activeElement === focusable[0]) ||
                (!event.shiftKey && frameDocument.activeElement === focusable[focusable.length - 1])) {
              event.preventDefault();
              createClose.focus();
            }
          });
        });
      }

      var bulkDialog = document.querySelector("[data-bulk-product-dialog]");
      var openBulk = document.querySelector("[data-open-bulk-products]");
      if (bulkDialog && openBulk && totalForms && template && productSearchUrl) {
        var bulkSearch = bulkDialog.querySelector("[data-bulk-product-search]");
        var bulkResults = bulkDialog.querySelector("[data-bulk-product-results]");
        var bulkCount = bulkDialog.querySelector("[data-bulk-selected-count]");
        var addBulk = bulkDialog.querySelector("[data-add-bulk-products]");
        var clearBulk = bulkDialog.querySelector("[data-clear-bulk-products]");
        var closeBulk = bulkDialog.querySelector("[data-close-bulk-products]");
        var selectedBulk = new Map();
        var bulkTimer = null;
        var bulkController = null;

        function existingProductIds() {
          return new Set(activeLines().map(function (line) {
            var select = line.querySelector("select[name$='-product']");
            return select ? select.value : "";
          }).filter(Boolean));
        }

        function syncBulkCount() {
          bulkCount.textContent = String(selectedBulk.size);
          addBulk.disabled = selectedBulk.size === 0;
        }

        function renderBulk(results) {
          bulkResults.replaceChildren();
          var existing = existingProductIds();
          if (!results.length) {
            var empty = document.createElement("p");
            empty.className = "p-6 text-center text-sm text-slate-500";
            empty.textContent = "No matching stock products.";
            bulkResults.appendChild(empty);
          }
          results.forEach(function (result) {
            var label = document.createElement("label");
            label.className = "flex items-start gap-3 rounded-lg px-3 py-3 hover:bg-slate-50";
            var checkbox = document.createElement("input");
            checkbox.type = "checkbox";
            checkbox.className = "mt-1 h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500";
            checkbox.checked = selectedBulk.has(String(result.id));
            checkbox.disabled = existing.has(String(result.id));
            var copy = document.createElement("span");
            copy.className = "min-w-0 flex-1";
            var name = document.createElement("span");
            name.className = "block font-semibold text-slate-900";
            name.textContent = result.name;
            var detail = document.createElement("span");
            detail.className = "block text-xs text-slate-500";
            detail.textContent = [result.sku || "No SKU", result.unit || "Unit", result.brand, result.model_number].filter(Boolean).join(" / ");
            copy.appendChild(name);
            copy.appendChild(detail);
            label.appendChild(checkbox);
            label.appendChild(copy);
            checkbox.addEventListener("change", function () {
              if (checkbox.checked) selectedBulk.set(String(result.id), result);
              else selectedBulk.delete(String(result.id));
              syncBulkCount();
            });
            bulkResults.appendChild(label);
          });
        }

        function searchBulk() {
          if (bulkController) bulkController.abort();
          bulkController = new AbortController();
          bulkResults.innerHTML = '<p class="p-6 text-center text-sm text-slate-500">Searching products…</p>';
          fetch(productSearchUrl + "?q=" + encodeURIComponent(bulkSearch.value.trim()), { signal: bulkController.signal })
            .then(function (response) { if (!response.ok) throw new Error(); return response.json(); })
            .then(function (payload) { renderBulk(payload.results || []); })
            .catch(function (error) {
              if (error.name !== "AbortError") bulkResults.innerHTML = '<p class="p-6 text-center text-sm text-rose-700">Products could not be loaded. Try again.</p>';
            });
        }

        function closeBulkDialog() {
          bulkDialog.classList.add("hidden");
          bulkDialog.classList.remove("flex");
          document.body.classList.remove("overflow-hidden");
          openBulk.focus();
        }

        openBulk.addEventListener("click", function () {
          selectedBulk.clear();
          syncBulkCount();
          bulkDialog.classList.remove("hidden");
          bulkDialog.classList.add("flex");
          document.body.classList.add("overflow-hidden");
          bulkSearch.value = "";
          bulkSearch.focus();
          searchBulk();
        });
        closeBulk.addEventListener("click", closeBulkDialog);
        bulkDialog.addEventListener("click", function (event) { if (event.target === bulkDialog) closeBulkDialog(); });
        bulkDialog.addEventListener("keydown", function (event) {
          if (event.key !== "Tab") return;
          var focusable = Array.prototype.filter.call(
            bulkDialog.querySelectorAll("button:not([disabled]), input:not([disabled])"),
            function (element) { return element.offsetParent !== null; }
          );
          if (!focusable.length) return;
          var first = focusable[0];
          var last = focusable[focusable.length - 1];
          if (event.shiftKey && document.activeElement === first) {
            event.preventDefault(); last.focus();
          } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault(); first.focus();
          }
        });
        document.addEventListener("keydown", function (event) {
          if (event.key === "Escape" && !bulkDialog.classList.contains("hidden")) closeBulkDialog();
        });
        bulkSearch.addEventListener("input", function () {
          window.clearTimeout(bulkTimer);
          bulkTimer = window.setTimeout(searchBulk, 200);
        });
        clearBulk.addEventListener("click", function () {
          selectedBulk.clear();
          syncBulkCount();
          searchBulk();
        });
        addBulk.addEventListener("click", function () {
          var firstAdded = null;
          selectedBulk.forEach(function (result) {
            if (!existingProductIds().has(String(result.id))) {
              var addedLine = appendLine(result);
              if (!firstAdded) firstAdded = addedLine;
            }
          });
          closeBulkDialog();
          if (firstAdded) {
            var quantity = firstAdded.querySelector("input[name$='-quantity']");
            if (quantity) quantity.focus();
          }
        });
      }
    }

    var adjustment = document.querySelector("[data-stock-adjustment]");
    if (adjustment) {
      var stockNode = document.getElementById("stock-level-data");
      var stockLevels = stockNode ? JSON.parse(stockNode.textContent) : {};
      var productInput = document.getElementById("id_product");
      var quantityInput = document.getElementById("id_quantity");
      var currentOutput = document.querySelector("[data-current-stock]");
      var expectedOutput = document.querySelector("[data-expected-stock]");
      var warning = document.querySelector("[data-negative-warning]");

      function syncAdjustment() {
        var current = number(productInput && stockLevels[productInput.value]);
        var quantity = number(quantityInput && quantityInput.value);
        var direction = adjustment.querySelector("input[name='direction']:checked");
        var expected = current + (direction && direction.value === "decrease" ? -quantity : quantity);
        if (currentOutput) currentOutput.textContent = quantityFormatter.format(current);
        if (expectedOutput) expectedOutput.textContent = quantityFormatter.format(expected);
        if (warning) warning.classList.toggle("hidden", expected >= 0);
      }

      [productInput, quantityInput].forEach(function (input) {
        if (input) input.addEventListener("input", syncAdjustment);
        if (input) input.addEventListener("change", syncAdjustment);
      });
      adjustment.querySelectorAll("input[name='direction']").forEach(function (input) {
        input.addEventListener("change", syncAdjustment);
      });
      syncAdjustment();
    }

    var cart = document.querySelector("[data-cart-subtotal]");
    if (cart) {
      var discount = document.getElementById("id_discount_amount");
      var rate = document.getElementById("id_tax_rate");

      var syncCartTotals = function () {
        var subtotal = number(cart.dataset.cartSubtotal);
        var taxableSubtotal = number(cart.dataset.cartTaxableSubtotal);
        var discountValue = Math.min(Math.max(number(discount && discount.value), 0), subtotal);
        var rateValue = Math.max(number(rate && rate.value), 0);
        var taxableDiscount = subtotal > 0 ? discountValue * taxableSubtotal / subtotal : 0;
        var taxable = Math.max(taxableSubtotal - taxableDiscount, 0);
        var tax = Math.round((taxable * rateValue / 100) * 100) / 100;
        var discountOutput = document.querySelector("[data-live-discount]");
        var rateOutput = document.querySelector("[data-live-tax-rate]");
        var taxOutput = document.querySelector("[data-live-tax]");
        var totalOutput = document.querySelector("[data-live-total]");
        var paymentOutputs = document.querySelectorAll("[data-pos-payment-total], [data-pos-modal-total]");
        var cashFields = document.querySelector("[data-pos-cash-fields]");
        var cashReceived = document.querySelector("[data-pos-cash-received]");
        var paymentMethod = document.getElementById("id_payment_method");
        var changeWrap = document.querySelector("[data-pos-change-wrap]");
        var changeLabel = document.querySelector("[data-pos-change-label]");
        var changeDue = document.querySelector("[data-pos-change-due]");
        var total = taxable === 0 && taxableSubtotal === 0
          ? subtotal - discountValue
          : subtotal - discountValue + tax;
        if (discountOutput) discountOutput.textContent = "-" + tzsDisplayFormatter.format(discountValue);
        if (rateOutput) rateOutput.textContent = tzsDisplayFormatter.format(rateValue);
        if (taxOutput) taxOutput.textContent = tzsDisplayFormatter.format(tax);
        if (totalOutput) totalOutput.textContent = tzsDisplayFormatter.format(total);
        paymentOutputs.forEach(function (output) { output.textContent = tzsDisplayFormatter.format(total); });
        var isCash = paymentMethod && paymentMethod.value === "cash";
        if (cashFields) cashFields.hidden = !isCash;
        if (changeWrap && cashReceived && isCash && cashReceived.value !== "") {
          var difference = Math.round((number(cashReceived.value) - total) * 100) / 100;
          changeWrap.hidden = false;
          if (difference < 0) {
            if (changeLabel) changeLabel.textContent = "Cash short by";
            if (changeDue) changeDue.textContent = tzsDisplayFormatter.format(Math.abs(difference));
          } else {
            if (changeLabel) changeLabel.textContent = difference === 0 ? "No change due" : "Change to give";
            if (changeDue) changeDue.textContent = tzsDisplayFormatter.format(difference);
          }
        } else if (changeWrap) {
          changeWrap.hidden = true;
        }
      };

      if (discount) discount.addEventListener("input", syncCartTotals);
      if (rate) rate.addEventListener("input", syncCartTotals);
      var cashReceivedInput = document.querySelector("[data-pos-cash-received]");
      var paymentMethodInput = document.getElementById("id_payment_method");
      if (cashReceivedInput) {
        cashReceivedInput.addEventListener("input", syncCartTotals);
        cashReceivedInput.addEventListener("change", syncCartTotals);
      }
      if (paymentMethodInput) paymentMethodInput.addEventListener("change", syncCartTotals);
      syncCartTotals();
    }

    var pos = document.querySelector("[data-pos]");
    if (pos) {
      var formatter = new Intl.NumberFormat("en-TZ", { maximumFractionDigits: 2 });
      function catalogActionUrl(action) {
        var target = new URL(action, window.location.href);
        var filters = new URLSearchParams(window.location.search);
        ["q", "category"].forEach(function (name) {
          if (filters.has(name)) target.searchParams.set(name, filters.get(name));
        });
        return target.href;
      }
      var workspace = pos.querySelector(".pos-workspace");
      function measureWorkspace() {
        if (workspace) workspace.style.setProperty("--pos-workspace-top", workspace.getBoundingClientRect().top + "px");
      }
      measureWorkspace();
      window.addEventListener("resize", measureWorkspace);

      function selectDetailTab(name) {
        pos.querySelectorAll("[data-pos-detail-tab]").forEach(function (tab) {
          tab.setAttribute("aria-selected", String(tab.dataset.posDetailTab === name));
        });
        pos.querySelectorAll("[data-pos-detail-panel]").forEach(function (panel) {
          panel.hidden = panel.dataset.posDetailPanel !== name;
        });
      }
      var modal = pos.querySelector("[data-pos-edit-modal]");
      var modalReturnFocus = null;
      var modalControl = null;
      var modalFields = { notes: "notes", discount: "discount_amount", tax: "tax_rate", delivery: "shipping_address" };
      var modalCopy = {
        notes: { title: "Internal sale notes", description: "Record office handover details, such as who received a parcel and their phone number. Staff can view this note; it is excluded from customer printouts.", save: "Save internal note" },
        discount: { title: "Order discount", description: "Set the cart-wide discount amount in TZS.", save: "Save discount" },
        tax: { title: "Tax / VAT", description: "Set the VAT percentage for this sale.", save: "Save tax" },
        delivery: { title: "Delivery address", description: "Add an address for a walk-in sale, or leave it blank for collection.", save: "Save address" }
      };
      var savedModalValues = {};
      Object.keys(modalFields).forEach(function (name) {
        var field = document.getElementById("id_" + modalFields[name]);
        if (field) savedModalValues[name] = field.value;
      });

      function openPosModal(name, trigger) {
        if (!modal || !modalCopy[name]) return;
        if (trigger) modalReturnFocus = trigger;
        modalControl = name;
        modal.querySelector("[data-pos-modal-title]").textContent = modalCopy[name].title;
        modal.querySelector("[data-pos-modal-description]").textContent = modalCopy[name].description;
        modal.querySelector("[data-pos-modal-save]").textContent = modalCopy[name].save;
        modal.querySelectorAll("[data-pos-control-panel]").forEach(function (panel) {
          panel.hidden = panel.dataset.posControlPanel !== name;
        });
        var feedback = modal.querySelector("[data-pos-modal-feedback]");
        feedback.hidden = true;
        feedback.textContent = "";
        modal.hidden = false;
        document.body.classList.add("pos-modal-open");
        var field = document.getElementById("id_" + modalFields[name]);
        window.requestAnimationFrame(function () {
          if (field && !field.disabled) field.focus();
          else modal.querySelector("[data-pos-modal-save]").focus();
        });
      }

      function closePosModal(options) {
        options = options || {};
        if (!modal || modal.hidden || (detailsRequest && !options.force)) return;
        if (options.restore !== false && modalControl) {
          var field = document.getElementById("id_" + modalFields[modalControl]);
          if (field && Object.prototype.hasOwnProperty.call(savedModalValues, modalControl)) field.value = savedModalValues[modalControl];
        }
        if (cart) syncCartTotals();
        modal.hidden = true;
        document.body.classList.remove("pos-modal-open");
        modalControl = null;
        if (options.returnFocus !== false && modalReturnFocus && document.contains(modalReturnFocus)) modalReturnFocus.focus();
        modalReturnFocus = null;
      }

      function showModalFeedback(message) {
        if (!modal || modal.hidden) return;
        var feedback = modal.querySelector("[data-pos-modal-feedback]");
        feedback.textContent = message;
        feedback.hidden = false;
      }

      pos.addEventListener("click", function (event) {
        var tab = event.target.closest("[data-pos-detail-tab]");
        if (tab) selectDetailTab(tab.dataset.posDetailTab);
        var control = event.target.closest("[data-pos-control]");
        if (control) openPosModal(control.dataset.posControl, control);
        var lineDiscountToggle = event.target.closest("[data-pos-line-discount-toggle]");
        if (lineDiscountToggle) {
          var panel = document.getElementById(lineDiscountToggle.getAttribute("aria-controls"));
          if (panel) {
            var opening = panel.hidden;
            pos.querySelectorAll("[data-pos-line-discount-panel]").forEach(function (other) { other.hidden = true; });
            pos.querySelectorAll("[data-pos-line-discount-toggle]").forEach(function (other) { other.setAttribute("aria-expanded", "false"); });
            panel.hidden = !opening;
            lineDiscountToggle.setAttribute("aria-expanded", String(opening));
            if (opening) panel.querySelector("input[name='discount_amount']").focus();
          }
        }
        if (event.target.closest("[data-pos-modal-close]")) closePosModal();
      });
      if (modal) {
        modal.addEventListener("click", function (event) { if (event.target === modal) closePosModal(); });
        modal.addEventListener("keydown", function (event) {
          if (event.key === "Escape") { event.preventDefault(); closePosModal(); }
          if (event.key !== "Tab") return;
          var focusable = Array.prototype.filter.call(modal.querySelectorAll("button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), a[href]"), function (element) { return element.getClientRects().length > 0; });
          if (!focusable.length) return;
          if (event.shiftKey && document.activeElement === focusable[0]) { event.preventDefault(); focusable[focusable.length - 1].focus(); }
          else if (!event.shiftKey && document.activeElement === focusable[focusable.length - 1]) { event.preventDefault(); focusable[0].focus(); }
        });
        if (!modal.hidden) {
          var errorPanel = modal.querySelector("[data-pos-control-panel]:not([hidden])");
          if (errorPanel) openPosModal(errorPanel.dataset.posControlPanel, pos.querySelector('[data-pos-control="' + errorPanel.dataset.posControlPanel + '"]'));
        }
      }

      function showPosFeedback(message, level) {
        var feedback = pos.querySelector("[data-pos-feedback]");
        if (!feedback) return;
        feedback.textContent = message || "";
        feedback.className = "rounded-lg border px-3 py-2 text-sm";
        feedback.classList.add(level === "warning" ? "border-amber-200" : "border-emerald-200");
        feedback.classList.add(level === "warning" ? "bg-amber-50" : "bg-emerald-50");
        feedback.classList.add(level === "warning" ? "text-amber-900" : "text-emerald-900");
      }

      function updatePos(data) {
        var container = pos.querySelector("[data-pos-lines-container]");
        if (container) container.innerHTML = data.cart_html;
        var checkout = pos.querySelector("[data-pos-checkout-container]");
        if (checkout) checkout.innerHTML = data.checkout_html;
        pos.dataset.cartSubtotal = data.subtotal;
        pos.dataset.cartTaxableSubtotal = data.taxable_subtotal;
        var subtotal = pos.querySelector("[data-pos-subtotal]");
        var discountOutput = pos.querySelector("[data-live-discount]");
        var rateOutput = pos.querySelector("[data-live-tax-rate]");
        var taxOutput = pos.querySelector("[data-live-tax]");
        var totalOutput = pos.querySelector("[data-live-total]");
        var modalTotal = pos.querySelector("[data-pos-modal-total]");
        var cashReceived = pos.querySelector("[data-pos-cash-auto='true']");
        if (subtotal) subtotal.textContent = formatter.format(number(data.subtotal));
        if (discountOutput) discountOutput.textContent = "-" + formatter.format(number(data.discount));
        if (rateOutput) rateOutput.textContent = formatter.format(number(data.tax_rate));
        if (taxOutput) taxOutput.textContent = formatter.format(number(data.tax));
        if (totalOutput) totalOutput.textContent = formatter.format(number(data.grand_total));
        if (modalTotal) modalTotal.textContent = formatter.format(number(data.grand_total));
        if (cashReceived) cashReceived.value = number(data.grand_total).toFixed(2);
        pos.querySelectorAll("[data-pos-line-count], [data-pos-cart-count]").forEach(function (output) {
          output.textContent = data.line_count;
        });

        pos.querySelectorAll("[data-pos-product-card]").forEach(function (card) {
          var quote = (data.catalog_prices || {})[card.dataset.posProductCard];
          if (!quote) return;
          var quantity = card.querySelector("[data-pos-card-quantity]");
          var inCart = number(quote.quantity) > 0;
          quantity.classList.toggle("hidden", !inCart);
          quantity.querySelector("[data-pos-card-count]").textContent = quantityFormatter.format(number(quote.quantity));
          card.querySelector("[data-pos-card-price]").textContent = formatter.format(number(quote.price));
          var priceLabel = card.querySelector("[data-pos-card-price-label]");
          priceLabel.textContent = quote.label;
          priceLabel.hidden = quote.label === "Selling price" || quote.label === "Standard price";
          card.querySelector("[data-pos-price-warning]").hidden = quote.ready;
          var blocked = card.querySelector("[data-pos-price-blocked]");
          var action = card.querySelector("[data-pos-price-action]");
          var serialChoice = card.querySelector("[data-pos-serial-choice]");
          if (blocked) blocked.hidden = quote.ready;
          if (action) action.classList.toggle("hidden", !quote.ready);
          if (serialChoice) {
            if (quote.serial_url) serialChoice.href = quote.serial_url;
            else serialChoice.removeAttribute("href");
          }
        });
        syncCartTotals();
      }

      var cashReceivedInput = document.querySelector("[data-pos-cash-received]");
      if (cashReceivedInput) {
        cashReceivedInput.addEventListener("input", function () {
          cashReceivedInput.dataset.posCashAuto = "false";
          syncCartTotals();
        });
        cashReceivedInput.addEventListener("change", syncCartTotals);
      }
      var paymentMethodInput = document.getElementById("id_payment_method");
      if (paymentMethodInput) paymentMethodInput.addEventListener("change", syncCartTotals);

      var detailsForm = pos.querySelector("form[data-pos-details]");
      var detailsRequest;

      function setCheckoutPending(pending) {
        pos.querySelectorAll("[data-pos-checkout-container] button[type='submit']").forEach(function (button) {
          button.disabled = pending;
          button.setAttribute("aria-disabled", pending ? "true" : "false");
        });
        if (modal) modal.querySelectorAll("[data-pos-modal-save], [data-pos-modal-close]").forEach(function (button) { button.disabled = pending; });
      }

      function savePosDetails() {
        if (!detailsForm) return;
        setCheckoutPending(true);
        if (detailsRequest) return;
        detailsRequest = new AbortController();
        detailsForm.querySelectorAll("[data-pos-field-error]").forEach(function (node) { node.remove(); });
        detailsForm.querySelectorAll("[aria-invalid='true']").forEach(function (node) { node.removeAttribute("aria-invalid"); });
        var token = detailsForm.querySelector("input[name='csrfmiddlewaretoken']");
        fetch(catalogActionUrl(detailsForm.action || window.location.href), {
          method: "POST",
          body: new FormData(detailsForm),
          credentials: "same-origin",
          signal: detailsRequest.signal,
          headers: {
            "Accept": "application/json",
            "X-Requested-With": "XMLHttpRequest",
            "X-CSRFToken": token ? token.value : ""
          }
        }).then(function (response) {
          return response.json().then(function (data) { return { response: response, data: data }; });
        }).then(function (result) {
          if (result.data.redirect_url) {
            window.location.assign(result.data.redirect_url);
            return;
          }
          if (!result.response.ok) {
            if (result.data.cart_html) updatePos(result.data);
            var firstInvalid;
            var firstInvalidName;
            Object.keys(result.data.errors || {}).forEach(function (name) {
              var field = detailsForm.elements.namedItem(name);
              if (!field || !field.closest) return;
              var visibleField = document.getElementById(field.id + "-search") || field;
              var isFirst = !firstInvalid;
              if (isFirst) { firstInvalid = visibleField; firstInvalidName = name; }
              field.setAttribute("aria-invalid", "true");
              visibleField.setAttribute("aria-invalid", "true");
              var error = document.createElement("p");
              error.dataset.posFieldError = name;
              error.className = "text-sm text-rose-700";
              error.setAttribute("role", "alert");
              error.textContent = result.data.errors[name].map(function (item) { return item.message; }).join(" ");
              field.insertAdjacentElement("afterend", error);
            });
            if (firstInvalidName === "customer" || firstInvalidName === "walk_in_name" || firstInvalidName === "sale_pricing_category") {
              closePosModal({ force: true, restore: false, returnFocus: false });
              selectDetailTab("customer");
            } else {
              var controlName = { notes: "notes", discount_amount: "discount", tax_rate: "tax", shipping_address: "delivery" }[firstInvalidName];
              if (controlName) openPosModal(controlName, pos.querySelector('[data-pos-control="' + controlName + '"]'));
            }
            if (firstInvalid) firstInvalid.focus();
            showModalFeedback(result.data.message || "Sale details could not be saved.");
            showPosFeedback(result.data.message || "Sale details could not be saved.", "warning");
            return;
          }
          updatePos(result.data);
          Object.keys(modalFields).forEach(function (name) {
            var field = document.getElementById("id_" + modalFields[name]);
            if (field) savedModalValues[name] = field.value;
          });
          var notesButton = pos.querySelector('[data-pos-control="notes"]');
          if (notesButton) notesButton.textContent = savedModalValues.notes ? "Edit note" : "Notes";
          var addressSummary = pos.querySelector("[data-pos-address-summary]");
          if (addressSummary) addressSummary.textContent = savedModalValues.delivery || "No delivery address saved. Collection is assumed.";
          closePosModal({ force: true, restore: false });
          setCheckoutPending(false);
          showPosFeedback(result.data.message, result.data.level);
        }).catch(function (error) {
          if (error.name !== "AbortError") {
            showPosFeedback("Connection issue. Sale details were not saved; try again.", "warning");
            showModalFeedback("Connection issue. Your changes were not saved; try again.");
          }
        }).finally(function () {
          detailsRequest = null;
          setCheckoutPending(false);
        });
      }

      if (detailsForm) {
        detailsForm.addEventListener("submit", function (event) {
          if (event.submitter && event.submitter.matches("[data-pos-convert]")) {
            if (detailsRequest) event.preventDefault();
            return;
          }
          event.preventDefault();
          savePosDetails();
        });
      }

      pos.addEventListener("submit", function (event) {
        var form = event.target.closest("form[data-pos-line-discount-form]");
        if (!form) return;
        event.preventDefault();
        if (form.dataset.pending === "true") return;
        form.dataset.pending = "true";
        var button = form.querySelector("button[type='submit']");
        var error = form.closest("[data-pos-line-discount-panel]").querySelector("[data-pos-line-discount-error]");
        var token = form.querySelector("input[name='csrfmiddlewaretoken']");
        error.hidden = true;
        error.textContent = "";
        if (button) button.disabled = true;
        fetch(catalogActionUrl(form.action), {
          method: "POST", body: new FormData(form), credentials: "same-origin",
          headers: { "Accept": "application/json", "X-Requested-With": "XMLHttpRequest", "X-CSRFToken": token ? token.value : "" }
        }).then(function (response) {
          return response.json().then(function (data) { return { response: response, data: data }; });
        }).then(function (result) {
          if (!result.response.ok) {
            error.textContent = result.data.message || "Check the item discount and try again.";
            error.hidden = false;
            error.focus();
            return;
          }
          updatePos(result.data);
          showPosFeedback(result.data.message, result.data.level);
        }).catch(function () {
          error.textContent = "Connection issue. Item discount was not saved; try again.";
          error.hidden = false;
        }).finally(function () {
          form.dataset.pending = "false";
          if (button) button.disabled = false;
        });
      });

      var adjustPending = false;
      pos.addEventListener("submit", function (event) {
        var form = event.target.closest("form[data-pos-adjust]");
        if (!form) return;
        event.preventDefault();
        if (adjustPending) return;
        var button = form.querySelector("button");
        if (button && button.disabled) return;
        adjustPending = true;
        if (button) button.disabled = true;
        var token = form.querySelector("input[name='csrfmiddlewaretoken']");
        var quantityInput = form.querySelector("[data-pos-quantity]");
        var quantityError = quantityInput && document.getElementById(quantityInput.getAttribute("aria-describedby"));
        if (quantityError) {
          quantityError.hidden = true;
          quantityError.textContent = "";
          quantityInput.removeAttribute("aria-invalid");
        }
        fetch(catalogActionUrl(form.action), {
          method: "POST",
          body: new FormData(form),
          credentials: "same-origin",
          headers: {
            "Accept": "application/json",
            "X-Requested-With": "XMLHttpRequest",
            "X-CSRFToken": token ? token.value : ""
          }
        }).then(function (response) {
          return response.json().then(function (data) { return { response: response, data: data }; });
        }).then(function (result) {
          if (result.data.redirect_url) {
            window.location.assign(result.data.redirect_url);
            return;
          }
          if (!result.response.ok) {
            if (quantityError) {
              quantityError.textContent = result.data.message || "Check the quantity and try again.";
              quantityError.hidden = false;
              quantityInput.setAttribute("aria-invalid", "true");
              return;
            }
            if (result.data.cart_html) updatePos(result.data);
            showPosFeedback(result.data.message || "The cart could not be updated.", "warning");
            return;
          }
          var restoreQuantityFocus = quantityInput && document.activeElement === quantityInput;
          updatePos(result.data);
          if (restoreQuantityFocus) document.getElementById(quantityInput.id)?.focus();
          if (result.data.message) showPosFeedback(result.data.message, result.data.level);
        }).catch(function () {
          showPosFeedback("Connection issue. Your cart was not changed; try again.", "warning");
        }).finally(function () {
          adjustPending = false;
          if (button) button.disabled = false;
        });
      });
    }
  });
})();
