# Cart lifecycle and controlled cleanup

## Operational contract

Active is every accessible draft, including Stale. Stale is a computed subset,
not a database status: `updated_at <= now - 7 days`. Converted and Abandoned are
history, not completed sales. Lists default to Active and paginate 25 rows by
`-updated_at, -pk`. Counts and owner options use the same authorized base scope
before search/date/owner filters. Search covers ID, customer/walk-in identity and
linked quotation/invoice number. Date filters mean last activity, inclusive local
calendar dates in Django's current timezone. Invalid dates fail closed with an
error. Filters persist across pages and tabs.

Canonical `sales_documents.create` is required at HTTP entry points. Owners see
their own carts; `finance.sales.view_all` permits tenant-wide cart visibility and
restoration (the existing non-delegable Admin/Manager permission). Linked document
access is also checked for own-scope rows before exposing document numbers in
search or counts. No permission aliases or grants change. The existing trusted
conversion service contract remains available to internal callers; it now also
checks actor ownership or canonical tenant-wide access. HTTP callers always pass
through canonical authorization first. Platform support-session restrictions
remain owned by the existing tenant middleware.

`updated_at` is meaningful activity: saved cart detail changes, item changes,
serial selection changes and explicit restoration. Merely opening a cart and
posting unchanged details do not touch it. Child save/delete receivers update
only draft parents. Parent row locks precede all HTTP cart mutations and child
model saves/deletes, checkout and maintenance. Django admin exposes carts for
inspection only; writes use the operational workflows. Conversion retries do not
save submitted cart details after conversion. Converted line/product snapshots
remain visible even when a product becomes inactive.

Start sale is CSRF-protected POST that returns a signed, actor/tenant-bound workspace
URL without creating a Cart or creation audit. Workspace reload, search and opening
or cancelling the first serial picker are read-only. Tokens expire after 24 hours.
The first valid item/customer/details save creates the draft and that change in one
transaction. Invalid, unsupported and unchanged empty submissions leave no draft.

First writes lock the stable actor row before looking up an append-only
`inventory.cart.materialized` audit event (`CartWorkspace`, workspace nonce). The
existing organization/object-type/object-ID audit index serves this bounded lookup.
The event contains the canonical cart ID; replay of an initial request or a second
tab with the same token opens that cart without applying the first mutation twice.
Different tokens intentionally represent separate sales. Missing/deleted original
carts fail closed rather than recreating history. The event is part of the same
transaction as draft/items/creation/activity audits. No new schema is needed.

The legacy trusted internal `CartService.start` remains compatible for internal
callers; normal HTTP Start sale no longer invokes it. Its empty-draft reuse remains
limited to the same tenant and owner and inactivity strictly under 24 hours.
Whitespace-only text is empty; selected customer, nonblank walk-in/address/notes,
nonzero discount/tax, non-default pricing category, lines, converted timestamp,
quotation, invoice, prior abandonment/restoration metadata or reverse InventorySale
linkage all make a cart ineligible. Restored history is therefore never considered
an accidental empty cart.
Multiple meaningful customer carts remain separate.

## Creator, editor and completion attribution

`Created by` is the cart's original `created_by`, not an assignee or its current
editor. Normal cart writes never replace this identity. All item add/edit/serial
replacement, quantity increase/decrease, removal, item discount, saved detail and
repricing changes go through CartService and append a parent `inventory.cart.updated`
event with actor, membership ID, kind and before/after values. Reads and unchanged
detail saves create no edit attribution. Creation events also identify the initiating
workspace action and username snapshot; workspace tokens/session cookies are not
stored in those audit payloads. These establish account attribution, not proof of
the physical person using that account.

Lists retain the existing authorized scope and `owner` filter parameter for
compatibility, but label it Created by. Last updated by comes from the latest
known content/state audit; missing historical actors show Unknown. Completed by
comes from the completed sale receipt's cashier. These are bounded subqueries,
not per-row application queries or a historical backfill. Existing creation and
line audit entries remain append-only. Historical creators and records are not reassigned or reconstructed.

Checkout actions share one row, compact height and typography on desktop/mobile.
Primary color distinguishes payment; quotations remain available independently.

Coverage: `inventory.tests_cart_workspace`, existing lifecycle/financial/checkout
contracts, and optional isolated `inventory.browser_cart_workspace` Edge checks.

Manual abandonment is audited, draft-only, scoped and stock-neutral, with actor,
timestamp and an optional bounded reason. Restoration is an explicit audited
manager POST and preserves lines, quantities, serial selections and metadata.
Abandonment history metadata is retained after restoration. Last activity resets
on restoration. Existing checkout validation still applies; restored carts also
reject inactive products, changed prices and unavailable quantities/serials with
an actionable review message before conversion. Restoration itself never silently
reprices items. Intentional item/details edits continue the established pricing
policy and display the saved prices for review.

## Direct cart payment

The cart builder collects payment method, optional payment reference and (for
cash only) the amount handed to the cashier.
`cart_checkout` requires canonical sales creation and payment registration permissions
and the existing tenant/owner cart scope. The server saves validated draft details,
converts to the internal invoice and records its full total using the current local
payment date in one transaction. Client-supplied payment amounts/dates are ignored.
The user is redirected directly to `billing:receipt_print`
(`/billing/receipt/<receipt_id>/print/`), including successful retries. The invoice remains the internal
billing and inventory link. No schema or historical record changes are required.

For cash checkout, the form additionally accepts the amount physically handed to
the cashier. The cart builder shows an advisory live change/shortfall calculation
against its current total. Checkout revalidates the submitted cash amount against
the final server-created invoice total inside the existing atomic workflow; a
short payment creates no invoice, receipt or stock movement. The invoice and
receipt still record only the amount due. Cash received and change are deliberately
not persisted, included in audit/payment history, or shown on receipt preview or
reprint. Non-cash payment methods do not require or use a cash amount. This feature
does not add split tender or cash-drawer reconciliation.

The cart row lock serializes retries, including cash payments without references.
A completed paid cart returns its existing receipt without saving submitted fields.
Stock/serial, pricing, reference and payment failures roll back the entire checkout
and render bound forms on the cart. Draft saves and quotations do not require payment
fields. Staff without payment permission retain the invoice-only action. Existing
standalone invoice payment workflows remain supported. Regression coverage lives in
`inventory.tests_cart_checkout` alongside existing billing/inventory contracts.

## Migrations and compatibility

### Repeated product additions

A draft cart retains one line per product and selling-unit identity. A standard
product has one line. An activated packaging product can have one base-unit line
and separate lines for each package definition. Add item adds the submitted
quantity and additional serials or physical allocations to the matching line.
Edit sets the full quantity and replaces that line's selections. A serial already
on that line, a piece quantity already used elsewhere in the cart, or an edit
that collides with another line's identity fails safely.

The add page links directly to existing lines. The edit page shows the saved
quantity and asks for the new total. The physical-piece review displays the
required and entered base quantities, and the server reports any mismatch.
Suggest pieces previews an eligible selection using opened/returned pieces first
where appropriate. For an add, the suggestion accounts for all current cart
allocations. For an edit, it can reuse the current line's allocations. The
preview preserves the entered quantity, requires a separate save, and does
not create a draft, write allocations or reserve stock. Full packages still
require intact eligible pieces. Reloading the edit screen after a configuration
change allows the operator to review and submit against the current version.

`CartService.save_line` checks permission and visible tenant/owner scope, locks
the draft parent before looking up the existing line, and validates the submitted
and combined values with the existing stock, serial, pricing and discount policy.
Combined quantity determines the effective pricing tier. Existing discounts are
preserved and authorized additional discounts are additive. Line persistence,
serial replacement, final discount authorization and the audit event are atomic.
Draft selections do not reserve stock; payment continues to revalidate stock and
serial availability. No stock balances, unit states or movements change here.
No migration or historical data rewrite is required.

Regression coverage: `inventory.tests_cart_line_merge`, including simultaneous
first additions against PostgreSQL, and `inventory.tests_packaging_sales` for
quantity edits, additional cuts and stock-neutral suggestions. The transaction and lock design follows
[Django 5.2 transactions](https://docs.djangoproject.com/en/5.2/topics/db/transactions/)
and [row locking](https://docs.djangoproject.com/en/5.2/ref/models/querysets/#select-for-update).

0014 adds nullable abandoned/restored timestamps and protected actor references,
and a bounded abandonment reason. Existing lifecycle timestamps remain NULL;
unknown history is never inferred from deployment time. No new index is needed:
the tenant/status/updated_at index serves the operational filters.

0015 corrects only draft `updated_at` values older than an already recorded child
line `updated_at`, using that actual timestamp. It does not invent activity or
change lifecycle status. Removed historical lines cannot be reconstructed;
review dry-run results before the first apply. Neither migration deletes or
abandons records. Both old and new application versions can read the additive
schema; pause cart writes during the rollout and run migrations before enabling
the new application. The activity reconciliation also checks the current parent
timestamp before updating it, preserving newer recorded parent activity. Roll back the
application first. Reverting inventory to 0013 removes the new lifecycle metadata
and requires a backup if that metadata is needed; the timestamp reconciliation's
reverse is deliberately a no-op to preserve known activity.

## Cleanup command

Run from the repository root after deploying the reviewed source and migrations:

```bash
docker compose exec -T web python manage.py cleanup_carts --tenant TENANT_SLUG --batch-size 500
docker compose exec -T web python manage.py cleanup_carts --tenant TENANT_SLUG --batch-size 500 --apply
```

Omit `--tenant` only for an intentional all-tenant maintenance run. Tenant selectors
are exact slugs. Batch size is bounded to 1..5000 candidates. The default is
strictly dry-run. Output includes cart IDs, outcomes, skip reasons and
examined/eligible/deleted/abandoned/skipped counts; it excludes customer identity,
notes and amounts. `next_after_id=N` means repeat with `--after-id N` to continue;
0 means the scan is finished. Continue dry-run review through all batches before
first apply; an apply run must start again at 0. Never reuse a dry-run cursor as
the starting point for the apply pass.

All cutoffs use one timezone-aware `now` per run. A genuinely empty draft is
eligible at exactly 24 hours. A meaningful draft is eligible for abandonment at
exactly 30 days. Converted/abandoned records are never selected. Each candidate
is locked and its current status, activity, emptiness and business linkage are
rechecked inside its own transaction; stale selection cannot override an edit or
conversion committed before the lock is acquired. An editor arriving after a
cleanup transition fails closed against the new state. Unexpected draft links
(including a reverse sale or converted timestamp) are skipped for review. No
stock, serial stock-unit state, billing or payment record is changed.

Cart reverse relations were inspected: lines cascade and InventorySale protects.
Deletion requires no lines and no sale; quotation/invoice references also exclude
the cart. AuditLog stores scalar object identifiers, so deleting an eligible empty
cart preserves its append-only audit events. Every deletion/automatic abandonment
adds an audit event with policy metadata and no unnecessary personal data.
Abandoned history is never automatically hard-deleted. Broader retention is outside
this feature's scope.

## Reviewed rollout and daily scheduling

No existing scheduler is configured in this repository. No Celery/Redis service is
needed. Do not install a timer until backup, complete dry-run review and an explicit
first apply have been completed. The running Compose image does not bind-mount
application source; rebuild/recreate through your normal deployment process before
using `exec`. No live schedule or cleanup was activated during implementation.

1. Take and verify a PostgreSQL backup using your established backup/restore
   process (including audit tables); keep it outside the application container.
2. Deploy the reviewed build and run `docker compose exec -T web python manage.py
   migrate`. Review both migrations and dry-run every batch, including
   `business_link_review` findings, before applying anything.
3. Explicitly run the apply command through all batches. Check counts and audits;
   inspect retained linked/converted/abandoned samples and stock/billing totals.
4. Only then install one daily host task.

For a Linux Docker host, save this script as
`/usr/local/sbin/jims-cleanup-carts` (substitute the real deployment directory):

```sh
#!/bin/sh
set -eu
cd /srv/jims
cursor=0
while :; do
  result=$(docker compose exec -T web python manage.py cleanup_carts --apply --batch-size 500 --after-id "$cursor")
  printf '%s\n' "$result"
  next=$(printf '%s\n' "$result" | sed -n 's/^next_after_id=\([0-9][0-9]*\).*/\1/p')
  case "$next" in ''|*[!0-9]*) echo 'Invalid cleanup cursor' >&2; exit 1;; esac
  [ "$next" -eq 0 ] && break
  [ "$next" -gt "$cursor" ] || exit 1
  cursor=$next
done
```

Install it with owner-controlled permissions, then add one host crontab entry for
the deployment account that has Docker access (03:15 in the host timezone):

```cron
15 3 * * * /usr/bin/flock -n /var/lock/jims-cleanup.lock /usr/local/sbin/jims-cleanup-carts >> /var/log/jims-cleanup.log 2>&1
```

Ensure that account can write the lock/log paths, configure log rotation, and set
the host timezone intentionally (for example Africa/Dar_es_Salaam). The loop uses
bounded batches and advances past skipped candidates, so linked drafts cannot
starve later candidates. `flock` prevents overlap on that host; database row locks
keep the command safe if another maintenance run overlaps elsewhere. On Windows
Docker Desktop, keep manual execution until an equivalent single daily scheduled
host task is separately reviewed. Disable the host task before rollback.

## Verification

`inventory.tests_cart_lifecycle` covers cutoffs, visibility/counts/search,
conservative emptiness, pagination, CSRF, activity, immutability, restoration,
cleanup dry-run/apply/idempotency and PostgreSQL edit/convert/start concurrency.
The existing inventory, pricing and walk-in regressions remain required, followed
by Django checks, migration drift and the full suite. Optional browser checks must
use synthetic data and an isolated test database; never create screenshots by
mutating live carts.
