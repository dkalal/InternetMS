# Box opening between two SKUs

Create two physical, quantity-tracked products with different base units and independent selling
prices. Use the Box unit for the sealed product and the Meter unit for the product sold by
length. In **Edit product** on the box SKU, choose **Link a meter SKU** and enter the destination
SKU and the whole number of meters per box. The meter SKU must start empty. The first version
supports a fixed pair and factor. Products with active sales packaging, serial tracking, or
expiry tracking are ineligible.

Receive purchases under the box SKU. Use **Open one box** from the box product or Cart Builder.
The confirmation shows both resulting quantities. Sales and Administrator/Manager memberships
can post the opening. Configuration requires product update, inventory adjustment and cost
permissions. Super Administrator access follows the audited support policy. The opening page
shows quantities and keeps cost data in the inventory ledger.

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
