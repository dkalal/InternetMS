# E and I. Security review and risk register

Severity and likelihood are prospective judgments (C critical, H high, M medium, L low). Current mitigations refer to root source. Proposed controls and tests are release conditions.

ActiveOrganizationMiddleware and TenantMembership establish scope. Use users.permissions codes, _scope, scoped querysets, ownership and audited support access on every request. Verify role grants at request time. PURCHASES_CREATE (purchases.create) is delegable. PURCHASE_CONFIRM aliases finance.purchases.view, distinct from creation. STOCK_ADJUST aliases inventory.adjust and is absent from the delegable list. Invoice selection uses BILLING_CREATE and document checks. Preserve separate cost visibility. Never populate phone views from full purchase/search responses.

Highest priority discrepancy is boundary placement. stock_adjust scopes its request, but InventoryService.adjust_stock starts with reason validation and locking without its own actor permission check. Do not add alternate callers. Require explicit authorization review before phase 5. This is a defense-in-depth gap, no demonstrated unauthorized HTTP write. Existing serial_check uses login, POST, CSRF middleware, never_cache and scoped supplied-value conflicts. No dedicated throttle seen there. Cap body bytes before parsing, rate-limit by member, tenant and context with bounded retries and 429 feedback. Return indistinguishable missing/foreign results. Render only textContent. No raw scans, session values, QR challenges or costs in logs. Keep ordinary audit events and add minimal pairing lifecycle, denied and expiry events.

|Risk and workflow|Severity / likelihood|Current protection|Required control|Phase and proof|
|---|---|---|---|---|
|Cross-tenant serial oracle, lookup|C/M|Scoped existing_serials|Recheck membership, uniform response|2/5 two tenants, same string and foreign IDs|
|Unauthorized adjustment|C/M|View permission|No direct service entry from scanner|5 Sales and Technician denial, authorized manager success|
|Duplicate sale, POS|C/M|Payment locks and sold constraint|Recheck after stale picks|6 two PostgreSQL sessions, one receipt|
|Duplicate receiving|C/M|Confirmation lock, unique key|Handle late conflicts atomically|2 concurrent drafts and replay, one movement|
|Valuation drift, receipt/sale|C/L|Cost snapshots and floors|No price/quantity writes|2/6 compare movements, discounts and rollback|
|Unauthorized pairing|C/M|Login only, no pairing yet|One-use token, same user, desktop consent|4 foreign device and simultaneous redemption|
|Cost exposure, sales|H/M|Separate finance grants|Minimal projection, redact logs|4/6 inspect denied responses and logs|
|Hostile QR, browser|H/M|Live feedback uses textContent|No HTML, navigation or eval|1 inert markup and URL fixtures|
|Enter submits draft|H/H|Submit lock limits repeats|Dedicated capture only|1 rapid HID Enter, zero submits|
|Misinterpreted label, receiving|H/H|Only string validation|Context and ambiguity review|1/3 mixed symbologies and broken GS1|
|GTIN as serial|H/H|No semantic check|Review identity, require valid AI 21 for GS1 serial|1/3 GTIN-only and numeric serial|
|MAC as serial|H/M|No semantic check|Review without stripping|1 MAC and dual-label samples|
|Stale purchase line|H/H|Deleted controls excluded|Revision and invalidation|2/4 change product, quantity, refresh and delete|
|Repeated phone events|H/H|Final uniqueness only|Sequence, ack and event ID|4 dropped ack and replay|
|Expired phone session|H/M|Django login expiry only|Short TTL and revocation|4 fake clock, logout and tenant switch|
|Network loss during capture|H/H|Live unavailable message|Keep field, pause phone, retry|2/4 offline and reordered replies|
|Form regression|H/H|Dirty warning and validation|One original control|2 Edge all actions, no JS/manual path|
|Paste regression|H/H|Preview and replay|Exclude unapplied editor|2 paste, XLSX and deleted row tests|
|POS regression|H/M|Cart selection and price checks|Existing service only|6 restore, merge, wholesale and partial-payment denial|
|Packaging regression|H/M|Eligibility and separate box operation|No action on untracked or packaged lines|2 mixed UTP receipt and box tests on target branch|
|Untrusted local certificate|H/H|Production TLS settings|Managed root and renewal|3 real phones, expired cert denial|
|Repeat camera frames|M/H|Local duplicate feedback|Require label exit before rearming|3 stationary label and rapid replacement|
|Browser incompatibility|M/H|Manual input|Capability probes and fallback|3 Android/iOS camera denied, unsupported formats|
|Decoder maintenance|H/M|No new dependency|Pin, audit, replaceable adapter|3/8 license, advisory and update review|
|Offline assets|M/H|Local JS, Tailwind CDN dependency|Local decoder and critical styling|3/8 disconnect WAN, retain LAN|
|Validation overload|H/M|Debounce and field bounds|Rate and payload budgets|2 concurrent operator load, query counts|

### High priority receiving boundary

inventory/views.py purchase_confirm checks PURCHASE_CONFIRM on POST before calling InventoryService.confirm_purchase. In the service, the explicit permission recheck is conditional on commercial unit_factor lines. Ordinary lines depend on the caller. The service locks by PK using unscoped() before checking tenant and supplier identity. This is a defense-in-depth and foreign-row contention concern. No unauthorized receipt demonstrated. Keep scanning entirely out of this call path. Before any new mutation entry point, separately review tenant-filtered locking, actor checks and denied ordinary/commercial service tests. Also exercise simultaneous unique violations and excessive length because the view catches domain errors and does not explicitly map database exceptions.
