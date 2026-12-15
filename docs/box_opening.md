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
  quantity to an empty meter balance. Two stock movements display the same opening reference in
  Movement History. The operation records the actor, posting time, and acquisition value.
- The sealed SKU's weighted-average acquisition cost transfers with the box. The meter balance
  stores a six-decimal unit cost. Paid sales allocate the source box cost proportionally and
  include the remaining cent value in the final cut. The existing price floor still applies.
- Linked SKUs sell in whole quantities. Direct purchases and positive adjustments cannot add
  meters to the linked SKU. An authorized stock adjustment can write down an unusable
  whole-meter remainder. Once the meter balance reaches zero, stock can be replenished by the
  next opening. An opened box stays in the meter SKU.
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
existing rule. Once the remaining meters are sold, the next opening adds
meters through the normal workflow.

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
receive ten boxes, open one for 305 m, sell 285 m, confirm another opening is rejected, sell
the last 20 m, then open another box. Repeat the original confirmation and confirm it only
posts once. Verify the movement pair and sales valuation.

Once openings exist, keep a schema-compatible build and preserve the ledger. Disabling new
writes during a rollback keeps the posted movements and cost provenance available to the
corrected build.
