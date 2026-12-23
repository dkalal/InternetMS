# Business rule reconciliation

The M2A candidate retains the office cable model. Main expected the meter SKU to be emptied between openings. Office checks the requested continuous length against individually tracked rolls under locks. An adequate roll supplies the sale. An authorized opening can create a new roll when existing pieces cannot supply the request and a sealed box is available. The old remainder and its valuation stay on its original roll. InventoryService posts paired movements atomically. Idempotency, tenant locks and the inventory.open_box permission remain in place.

The allocation service validates positive whole lengths and exact totals for agreed pieces. Payment rechecks physical availability. Existing document line details preserve the piece breakdown. The office form uses independent box and meter SKUs and existing pricing. None of those services or templates changed in M2A.

Main exposes the historical new-unit successor workflow. Office removed its route and uses linked SKUs plus guarded edits. Preserve archived migration definitions and references. Do not enable replacement or transfer stock until lifecycle rules for open carts, purchases, quotations, invoices, linked products and concurrent posting are approved. The canonical inventory balance and serial record now independently lock a unit edit, even when Product counters are stale. Unused products may still edit compatible units. No schema changes.

Preflight proposed an image-only release and Gunicorn access logging without URLs or query strings. Preserve that privacy policy for a future rollout. Current deployment untouched.

|Area|Main versus office|M2A decision and evidence|
|---|---|---|
|Customers, sites, internet profiles and financial history|Inherited customer and billing modules|Retained from office ancestry. Check customers and billing suites.|
|Packages, subscriptions, renewals, monthly payments and balances|Inherited subscription and accounting flows|Retained. No model or billing service edits.|
|Quotations, invoices, receipts, partial payments and cash received|Office carries cash and cable split additions|Keep office schema, valuation and document snapshots.|
|Categories, product create/edit, images, catalogue and SKU|Office compact product form and POS catalogue differ|Preserve M2 source and scanner interaction fixes.|
|Units and serials|Main replacement flow differs|Retain office routes and reject unit mutation on canonical stock or serial history.|
|Purchases, supplier management, import and paste|Scanner Phase 1D adds interaction fixes|Retain same-unit purchase contract and existing validation.|
|Valuation, movements, adjustments and reports|Office tracks box and cable assets|Keep movement cost and permission boundaries.|
|POS cart lifecycle, restoration, walk-in and shipping|Older identity and shipping branches include historical equivalents|Keep office implementation and existing checkout tests.|
|Minimum and wholesale prices|Office packaging and cable rules extend main|Retain cost floor and approved SKU pricing.|
|Box opening, cables and multi-piece allocation|Office extends main empty-meter workflow|Keep office allocation, new opening, traceability and payment-time checks.|
|Assignments, technician reports, payouts and records|Office includes additional migrations|Preserve schema and authorization.|
|Financial visibility, RBAC, isolation and audit|Inherited guards with office roles|Keep service boundaries and scoped lookups.|
|Scanner foundation and browser fixture|Scanner commits merged during M2|Retain inactive assets and isolated fixture.|
