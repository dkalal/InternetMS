# Box opening between two SKUs

Create two physical, quantity-tracked products with different base units and independent selling
prices. Use the Box unit for the sealed product and the Meter unit for the product sold by
length. Under **Inventory → Stock → Box opening**, find the sealed SKU and choose
**Link a meter SKU**. The same setup is available from **Product Detail** and **Edit product**,
including before stock is received. Search the business catalog by name or SKU. Products that
cannot be selected show the reason. Select the meter SKU and enter the whole number of meters per box.
The meter SKU must start empty. The pair and factor are fixed once linked. Products with
active sales packaging, serial tracking, or expiry tracking are ineligible.

Receive purchases under the box SKU. Use **Open one box** from Stock, either linked product's
detail page, or Cart Builder.
The confirmation shows both resulting quantities. Sales and Administrator/Manager memberships
can post the opening. Configuration requires product update, inventory adjustment and cost
permissions. Super Administrator access follows the audited support policy. The opening page
shows quantities and keeps cost data in the inventory ledger.

The Cart Builder shows sealed boxes and meters ready to sell on either product card.
Sell an intact box with **Add box**. A user with stock-opening permission can use
**Open one box** from either card when the meter balance is zero and a sealed box is available.
Stock is checked again on the server when an opening or sale posts.

## Posting

- The server verifies both SKUs belong to the active tenant. It locks their product rows by ID,
  checks the confirmed opening version and verifies live stock. Requests are idempotent.
- A committed opening decreases sealed stock by exactly one box and adds the configured meter
  quantity as a new identified continuous roll, preserving all existing roll remainders. Two stock movements display the same opening reference in
  Movement History. The operation records the actor, posting time, and acquisition value.
- The sealed SKU's weighted-average acquisition cost transfers with the box. The meter balance
  stores a six-decimal unit cost. Paid sales allocate the source box cost proportionally and
  include the remaining cent value in the final cut. The existing price floor still applies.
- Linked SKUs sell in whole quantities. Direct purchases and positive adjustments cannot add
  meters to the linked SKU. An authorized stock adjustment can write down an unusable
  whole-meter remainder only through a separately reviewed roll reconciliation. Generic meter
  write-downs are blocked to preserve SKU/roll equality. An opened box stays in the meter SKU.
- The action has no effect on invoices, receipts, procurement totals, payments, or tax.

## Transition existing container-tracked stock

The maintenance command `transition_box_opening` can reclassify a previously
activated meter SKU with intact boxes of one verified size and at most one
opened remainder from that size. An authorized stock and product manager
supplies the tenant, operator, existing meter SKU, active package reference,
current packaging version, counted quantities, request UUID and reconciliation
reason. Review every draft purchase, cart and billing document beforehand.
The command can abandon explicitly listed carts containing only the meter
SKU, retaining their line snapshots and releasing provisional selections.
Active purchase and billing documents must be resolved through their own
workflows.

The transaction creates a box SKU with the package unit and configured prices,
retains the open quantity and meter prices under the existing SKU, and
disables the old packaging workflow for that SKU. The existing containers are
closed with their original labels, source relations and posted allocations
retained. A `BOX-TRANSFER-<rule id>` reference links both movements and the
audit records the original container IDs. The transfer uses the same
weighted-average value on both legs, including reconciliation of both SKUs'
reported cent totals. Repeating the same authorized request returns the
existing rule. Under the continuous-roll extension, a preserved packaging remainder
is not inferred to be a Box Opening roll: count and reviewed reconciliation are
required before further meter sale/opening writes. Original container provenance
and posted allocations remain available for that review.

Rehearse against a private restored database and verify both balances, value,
draft snapshots and posted sales before applying during a brief writer
pause. Before the first post-transition sale, a recovery must reinstate the
prior stock representation through a separately reviewed correction or
restore a verified pre-transition backup with writers paused. Once new
transactions exist, use an audited forward correction. Physical returns
against pre-transition container allocations require a separate review.

## Rollout

Apply additive migration `inventory.0024_box_opening`. It creates empty rule and opening
tables and adds a nullable reference on existing movements. Existing product and transaction
data are retained. Activate by linking only the intended pair. Confirm the scenario on staging:
receive ten boxes, open one for 305 m, sell 300 m, confirm opening a new box for 10 m,
sell 10 m, verify remainders 5 and 295, then sell 4 m from the 5 m roll. Repeat the original confirmation and confirm it only
posts once. Verify the movement pair and sales valuation.

Once openings exist, keep a schema-compatible build and preserve the ledger. Disabling new
writes during a rollback keeps the posted movements and cost provenance available to the
corrected build.


## Continuous single-piece cable contract (2026-12-15)

This user-approved extension supersedes the empty-meter-only opening and latest-opening
cost shortcut above. Preserve both SKU identities and existing posted history. Every new
Box Opening owns exactly one CableRoll with UUID identity. The immutable opening supplies
initial meters, transferred cost, actor and timestamp; the roll records remaining meters
and unrecognized cost. InventorySaleLine stores the supplying roll without changing the
billing line or historical document snapshots.

All linked quantities are whole meters/boxes. Each product's aggregate demand in a sale
must fit a single roll unless the customer explicitly accepts multiple pieces.
For a continuous cut, suggest the opened roll with the smallest sufficient remainder,
then lowest ID. For multiple cuts, the POS records each requested length. Payment
allocates the longest cuts first to the smallest remaining roll that fits, then
lowest ID. A roll can supply several cuts when it has enough length. Every cut
comes from one roll. Draft previews reserve nothing; posting recomputes the plan
under locks. If the plan cannot be allocated, payment fails without consuming stock.
The invoice and receipt show each length, and the sale stores each cut's source
and cost. The nullable provenance of historical sales is preserved; migrations
add empty piece lists for existing records.

When none fits, an opening-authorized
member explicitly confirms the required length, bounded by box capacity. A fitting
existing roll prevents a new opening. Preserve every old remainder. Opening posts stock
only; successful paid sale posting authorizes the physical cut. Failed payment cuts
nothing and rolls back roll, stock, cost, receipt and payment mutations.

Lock the financial aggregate, products by ID, balances, then rolls by ID. Opening locks
both SKU products before balances and rolls. The product locks serialize simultaneous
sales and openings. Opening tenant/request-key uniqueness plus payload checking and the
existing receipt payment reference/sale completion guards prevent duplicate posting.
A repeated paid request must carry the original payment reference.

Cost comes from the supplying roll. Each cut recognizes the difference between rounded
remaining values; final depletion recognizes the remaining currency cents and clears the
six-decimal residual. The meter balance average is recomputed from unrecognized roll
value and total meters. Existing strict price floors remain; the actual roll acquisition
rate is an additional floor. Opening does not rewrite prior cost or movements.

### Additive migration and release gate

`inventory.0025_continuous_cable_rolls` adds CableRoll, nullable sale provenance and
nullable confirmed opening length. Migration backfills only the current nonzero balance
when the latest immutable Box Opening has exactly the correct two tenant-scoped movement
legs, starts at an empty meter balance, and every subsequent movement is a whole-meter
posted sale with matching running quantity and a saved sale-cost record. It checks current
balance and both legacy stock fields. Earlier posted sales keep a null roll link. No
historical stock, movement, payment or financial amount is rewritten. Unsupported or
ambiguous balances, including packaging-transition remainders, are left untouched and
fail closed for new meter sales/openings.

Run `python manage.py audit_cable_rolls --fail-on-drift` privately after migration. It is
an explicitly unscoped, read-only operator command, reports tenant/rule/SKU IDs, SKU and
roll totals, longest piece and COUNT_REQUIRED. Count and review discrepancies before
release; this change does not invent reconciliation provenance or apply stock corrections.
Zero mismatches is a release gate, not evidence of a physical stock count.

Migration execution requires a writer pause and verified backup/restore rehearsal in the
separately approved release. A populated schema cannot be reversed: rollback retains schema
and provenance with a compatible read-only/write-disabled build. Do not reverse populated
schema or run an older empty-meter writer after activation. No production deployment is
authorized here. Office template overlays and uncommitted work require separate integration
review before release; the implementation worktree starts from committed 049525e.

Unused-schema rollback is allowed only when no roll, sale-roll link or new confirmed-length
record exists. Populated provenance blocks reversal with IrreversibleError; no historical
rolls are deleted to make a rollback pass. Existing schema-preservation tests retain their gates.
