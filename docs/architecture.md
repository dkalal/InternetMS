# Architecture

## Current Shape

This is a modular Django monolith. That is the right structure for the current product size because the domains share one database, one authentication model, one tenant context, and one set of templates.

The repository root is the project boundary. The virtual environment is no longer the project boundary.

## Runtime Boundary

```text
Browser
  -> internetservices.urls
  -> ActiveOrganizationMiddleware
  -> app urls/views
  -> permission + tenant policy checks
  -> forms/services/models
  -> SQLite for simple local development or PostgreSQL via DATABASE_URL
```

`users.middleware.ActiveOrganizationMiddleware` establishes tenant/organization context for requests. `TenantMembership` is the authoritative relationship used by request-time RBAC. Apps that store tenant-owned data must keep tenancy explicit in models, forms, querysets, services, audit events, and tests.

## App Responsibilities

`internetservices` owns Django settings, root URL routing, ASGI/WSGI entrypoints, and global context processors.

`main_app` owns the role-aware post-login workspace landing.

`users` owns authentication, organizations, active tenant selection, memberships, permission grants, and audited support access.

`customers` owns customer records, customer documents, customer lifecycle state, and customer-facing query rules.

`services` owns internet service packages.

`products` owns product catalog records, categories, tenant units of measure, and pricing tiers.

Product/service SKU identity is allocated only at persistence by the shared
products creation service and a durable tenant counter. The
[SKU allocation contract](sku_sequence_contract.md) defines normalization,
historical compatibility, retries, entry points and deployment/backfill steps.

`billing` owns billing documents, billing line items, numbering, printable templates, receipts, and PDF-related behavior.

Cart-to-receipt financial snapshots, draft line/serial identity and serialized
quotation conversion follow the [document flow contract](document_flow_audit_2026-11-04.md).

`audit` owns append-only audit records and audit metadata.

`inventory` owns suppliers, purchases, balances, stock movements, serialized units, carts, imports, and inventory reports.

`custom_fields` owns tenant-defined fields and values for supported domain records.

`messaging` owns message templates, previews, and delivery workflows.

`work_reports` owns technician work reports, approval transitions, manual Technician payment acknowledgements, and immutable report/payment history. It does not own billing, payroll, accounting, or money movement.

`work_reports` also owns self-managed Technician payout destination accounts for
manual bank-transfer acknowledgements. Full account numbers are encrypted with
a separate rotatable secret key ring; payment history stores only bank name and
last four digits. The destination selection is not a transfer integration.

`templates` owns shared templates and cross-app UI fragments.

`integrations` owns authenticated read-only export APIs used by external systems, including the customer sync contract for AssetMS consumers.

## Development Invariants

Run all Django commands from the repository root:

```powershell
.\.venv\Scripts\python.exe manage.py <command>
```

Do not put application code, templates, media, or databases under `.venv`.

Do not import across apps for convenience if the dependency is really a domain action. Prefer a small service function in the owning app.

Keep migrations committed with their app. Never edit old migrations after they have been applied outside your machine.

Treat tenant identity as server-established state. Do not filter tenant-owned data using a tenant ID accepted directly from request data. Require an active membership, use tenant-scoped managers/querysets, and test cross-tenant denial paths.

Permission codes in `users.permissions` are the stable authorization contract. Views and services should fail closed with `require_permission`; templates may hide unavailable actions, but UI visibility is never an authorization boundary.

Sales members retain ownership-scoped access to quotations and draft invoices.
For debt collection, members with the baseline payment-recording permission can
view tenant-scoped invoices they created or are responsible for, plus non-draft
invoices created by an Administrator / Manager and their receipts. They can
record payments on eligible invoices through the existing atomic billing
service. This collection scope does not grant access to other sales members'
invoices, drafts owned by other members, quotations, tenant-wide finance
reports, reversals, or cross-tenant documents.
The customer detail billing timeline and subscription periods use this same
document scope, so collection access remains consistent across the worklist and
customer account page.

Invitation and password pages render through a standalone account-access layout, independent of any authenticated workspace shell. When a browser already has a different signed-in account, invitation acceptance requires an explicit POST sign-out in that browser before password setup; sessions on other devices remain independent. New invitees sign in with their own credentials after setup, and tenant membership permissions are enforced on every protected request.

Account-access pages use an origin-only referrer policy. It keeps invitation bearer-token paths out of outbound `Referer` headers while allowing browsers to send their real `Origin` on form POSTs for Django's CSRF check. Do not use a page-wide `no-referrer` policy on these HTML forms or permit `Origin: null` in CSRF settings.

Super Administrator access to tenant data requires an explicit support session with a reason. Preserve the audit trail when extending this workflow.

### Inventory boundaries

The approved optional packaging extension follows the
[product packaging contract](product_packaging_contract.md). It defines separate
commercial and base quantities, physical divisible containers, payment-time
posting and a gated phased rollout. Until its implementation gates pass, the
same-unit workflow below remains the only enabled path. Legacy package columns
remain preservation-only throughout the extension.

`products.Product` remains the shared product/service catalog and `billing.BillingDocument` remains the only quotation, invoice, and receipt system. The `inventory` app owns suppliers, purchases, balances, immutable movements, serial units, carts, sale-cost records, reports, imports, and inventory APIs.

All balance mutations go through `InventoryService` under `transaction.atomic()` with row locks. `BillingService.create_receipt_from_invoice()` locks the invoice and invokes inventory completion in the same transaction only for catalog/inventory sales. This makes retries idempotent and prevents negative stock or double-selling serialized units.

Each product has one selected sales/stock unit. Its buying price, purchase quantity, purchase unit cost, stock balance, and selling prices all refer to that same unit. Purchasing in packages and converting into smaller stock units is intentionally deferred and is not an active workflow.

[Box opening](box_opening.md) is a separate inventory operation for a tenant-configured pair of SKUs. It posts one sealed box out and the configured whole meters in after receiving, while preserving both SKUs' stock units and purchase history. Each opening creates an identified
continuous CableRoll. A paid sale uses one smallest sufficient roll per product by default.
The optional customer-agreed cable pieces extension records each whole length explicitly;
each cut must fit one roll and its source and cost are saved on the sale. It never silently
splits a continuous request. The service preserves
other remainders, and snapshots the supplying roll and its cost on InventorySaleLine.
SKU meter quantity equals roll remainders; unproven legacy balances block new writes pending
reviewed counting/reconciliation. See the continuous-piece contract in box_opening.md.

Cart Builder uses one sales unit per SKU by default. The older single-SKU
commercial-unit and piece picker is disabled. Existing drafts with those items
retain their saved quantities and prices and require item removal before conversion.

Weighted-average inventory cost remains active for ordinary same-unit purchases at six-decimal precision and is the authoritative future-sale cost floor whenever positive movement-backed stock exists; otherwise the product buying price is used. Product-linked quotations, invoices, POS carts, APIs, discounts, and payment completion all enforce net pre-tax unit revenue strictly greater than that floor. Tax is excluded from the comparison, equality is prohibited, and receiving higher-cost stock remains allowed even when it creates a visible pricing warning. Confirmed financial and inventory records remain immutable. Package conversion may only return in a separately approved phase with an explicit historical-data migration plan.

The catalog permits sales/stock unit edits before a product acquires stock, purchase, cart, billing, or packaging history. After that, the catalog form, model validation, and admin protect the original unit. Products and audit records created by the retired unit replacement workflow remain part of the tenant's history. The read-only `audit_product_units` command reports historical billing snapshots whose unit differs from the current product identity and can fail a deployment gate with `--fail-on-drift`.

The product pricing form shows the current cost floor to staff with stock-cost viewing permission. Its buying price may differ from the movement-backed weighted average; editing that default does not rewrite inventory cost. Selling tiers at or below the floor are rejected, and cost amounts are not disclosed to staff without the cost-view permission.

Keep uploaded media and generated files out of source control. Use `.gitignore` for local artifacts and a real object store for production uploads when deploying.

## Production Notes

Use environment variables for secrets and host configuration:

```text
DJANGO_SECRET_KEY
TECHNICIAN_PAYOUT_ACCOUNT_ENCRYPTION_KEYS
DJANGO_DEBUG
DJANGO_ALLOWED_HOSTS
EMAIL_HOST_USER
EMAIL_HOST_PASSWORD
DEFAULT_FROM_EMAIL
```

The settings include WhiteNoise static-file support. For production, run:

```powershell
.\.venv\Scripts\python.exe manage.py collectstatic
```

Use PostgreSQL for production rather than SQLite. `DATABASE_URL` is parsed by Django settings and production connections are reused with a finite connection age.

The application enables secure cookies, HTTPS redirect, proxy TLS handling, HSTS, MIME sniffing protection, and frame denial when debug mode is disabled. HSTS preload remains opt-in because enabling it is a long-lived operational commitment.

Filesystem media storage is suitable for a single persistent instance only. Use durable object storage before scaling across ephemeral or multiple application instances.

## Integration Contract

The customer sync contract is intentionally read-only and token-authenticated.

Base rule:

- Do not point consumers at a UI route such as `/customers`
- Do point them at the host root, then append the API path

Supported customer endpoints:

- `GET /api/integrations/customers/`
- `GET /api/customers/` as a compatibility alias

Payload note:

- `uuid` is the stable machine identifier for linking and updates
- `display_label` is the human-friendly label for dropdowns and tables
- The consumer UI should render `display_label` and keep `uuid` as the selected value

Deployment note:

- In Docker, `localhost` inside a container refers to that same container, not the other service
- Use the compose service name or network alias when the consumer runs in a different container

Cart activity, scoped active/history lists, restoration, and maintenance follow [the cart lifecycle contract](cart_lifecycle.md). Cleanup is explicit maintenance with dry-run by default, never an HTTP list side effect.

Exact-ID sample handover maintenance follows [the handover cleanup contract and runbook](handover_cleanup_runbook.md).
Its signed, tenant/support-authorized offline plans are the narrow maintenance
exception for explicitly approved sample inventory/POS history. Ordinary financial
and inventory immutability remains in force. Registered-customer billing and
internet subscription data are protected; customer cleanup uses a separate,
dependency-blocking policy. Apply requires a database-wide write-quiescence window,
verified backup/restore evidence and complete revalidation under PostgreSQL locks.
Explicitly classified sample billing and the all-products-zero postcondition use
the [v2 classified maintenance contract](handover_classified_cleanup_contract_v2.md).
These are distinct offline operations; default inventory cleanup still blocks
registered-customer and mixed billing, and normal financial immutability is unchanged.

Inventory report selection, date boundaries, purchase totals, stock valuation,
export and currency semantics follow [the inventory reports contract](inventory_reports_audit_2026-10-24.md).

Search scope, valuation provenance, historical loss review and the reporting workspace follow [the reporting follow-up contract](inventory_reports_followup_2026-10-24.md).


### Completed optional packaging extension

[Phase 4](product_packaging_phase4.md) delivered explicit product configuration and count mapping, independent commercial prices, payment-time physical allocation, physical returns and wastage, and base/container reporting. Cart Builder commercial sales are now suspended under the [product packaging contract](product_packaging_contract.md). Other commercial workflows require audited activation. Legacy import templates reject opted-in stock entries, and the explicit commercial workbook creates stock-neutral drafts. Commercial snapshots preserve the original transaction values and base stock units. [Rollout and rollback](product_packaging_rollout.md) requires separate production authorization and verified private backup/restore evidence.
