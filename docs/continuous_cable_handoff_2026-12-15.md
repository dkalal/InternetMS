# Continuous Box/Meter cable handoff ? 2026-12-15

Implementation worktree: `.worktrees/box-meter-continuous`, branch
`feature/box-meter-continuous`, committed base `049525ed5fc2987f940e593592f65f70eb7f9b4a`.
Changes remain uncommitted. No push or deployment is included.

## Scope and compatibility

Preserve both SKUs. A new immutable Box Opening supplies one UUID CableRoll's
origin, original meters, acquisition value, actor and timestamp. Remaining meters/value
are mutable only through stock services. Payment uses one smallest sufficient roll for
the product's aggregate invoice demand, snapshots the supplying roll on InventorySaleLine,
and preserves all other pieces. SKU meter totals are checked against all roll remainders.
Draft previews reserve nothing and explicitly defer cutting until successful paid posting.

The source runtime was inspected read-only: the office image tag is
`js-internetservices-web:pos-card-without-hint`, OCI revision label `aefc078`,
with a local POS overlay. That commit is an ancestor of the implementation base.
Normalized SHA-256 checks confirm the running box-opening service and inventory models
match aefc078. The running inventory sale service additionally carries an early linked-SKU
whole-quantity guard, verified by a read-only source diff. That guard is explicitly retained
in this implementation and covered by a pre-link fractional-invoice regression.
The office working tree contains unrelated uncommitted source, templates and private
files. They were preserved. This worktree deliberately starts from committed source;
reconcile the office overlays during the separate release review, especially Cart Builder
and product forms. Do not copy this worktree wholesale over office work.

## Changed files

- `inventory/models.py`: CableRoll identity/remainder, immutable origin checks, optional
  opening length and protected sale-line provenance with tenant/product validation.
- `inventory/cable_rolls.py`: authorization, checked roll totals, deterministic single-piece
  choice, original-roll cost and final cent rounding.
- `inventory/box_opening.py`: additive opening, explicit required length when remainders
  exist, atomic ordered locks, preserved pieces and matching retry payloads.
- `inventory/services.py`: atomic paid sale integration, aggregate demand, roll cost,
  stock synchronization and rejection of generic linked-meter write-downs.
- `inventory/box_opening_views.py`, `inventory/views.py` and three POS/opening templates:
  confirmed length, whole-meter input, suggested roll, total and longest piece.
- `inventory/migrations/0025_continuous_cable_rolls.py`: additive schema and conservative
  current-balance-only data migration; historical financial and movement rows unchanged.
- `inventory/management/commands/audit_cable_rolls.py`: explicitly all-tenant read-only
  operator reconciliation, with a failing `--fail-on-drift` gate.
- `inventory/tests_cable_rolls.py`, `inventory/tests_box_opening_transition.py`,
  `inventory/browser_cable_rolls.py`: acceptance, cost, rollback, permissions, tenants,
  concurrent requests, backfill, rejected ambiguous provenance and real Edge verification.
- `tools/verify_cable_roll_upgrade.py`, `compose.cable-browser-test.yml`: isolated synthetic
  upgrade/browser verification helpers.
- `docs/architecture.md`, `docs/box_opening.md`: updated invariant and release contract.

## Verification environment and commands

Use the existing dependency image `jims-packaging-test:phase1`, repository Compose web
service and a worktree bind mount. PostgreSQL 16 runs in distinct synthetic Compose
projects with tmpfs database storage. Office containers, volumes and environment files
are never used for tests. The optional browser override publishes its database only to
`127.0.0.1:55491`; Windows Edge uses the existing local venv and Playwright.

Equivalent reproducible command prefix from this worktree:

```powershell
docker compose -p jims-continuous-cable-test -f compose.packaging-test.yml up -d --wait db
# Append each Django command to this prefix:
docker compose -p jims-continuous-cable-test -f compose.packaging-test.yml run --rm --no-deps web python manage.py
```

Required commands:

```text
check
makemigrations --check --dry-run
test inventory.tests_cable_rolls inventory.tests_box_opening inventory.tests_box_opening_transition --keepdb
test --keepdb
shell -c "exec(open('tools/verify_cable_roll_upgrade.py').read())"
```

Browser target: `inventory.browser_cable_rolls.CableRollBrowserChecks --keepdb` with the
isolated browser PostgreSQL URL and synthetic Django settings. Pair
`compose.packaging-test.yml` with `compose.cable-browser-test.yml` under a separate
Compose project. Never combine either verification file with office Compose.

Verification results are recorded below after completion. Private raw logs stay ignored
in the implementation worktree (`.cable-*.log`) and are not intended for publication.

## Security, preservation and release

New writes recheck active actor/tenant membership and stable permissions server-side.
Box opening retains audited support authorization; the roll sale service also rejects
unaudited Super Administrator calls. Tenant-scoped products/balances and protected
provenance prevent foreign roll injection. Product locks serialize the stock boundary;
rolls and balance updates, receipt/payment and sale snapshots commit atomically.
Opening request UUIDs and existing receipt payment references make retries safe.
Costs remain hidden from POS users lacking financial access. No frontend choice is an
authorization boundary. No secrets or private office data were added to the source diff.

Migration 0025 has not been applied to the office database. A private, explicit PostgreSQL
READ ONLY preflight inspected existing Box Opening provenance; its results are in the
ignored `.cable-office-preflight.log`, without copying office rows into this branch.
The final release must repeat `audit_cable_rolls --fail-on-drift` after migration and
resolve every COUNT_REQUIRED through physical counting and reviewed reconciliation.
The migration neither invents legacy roll provenance nor changes posted sales.

Generic meter adjustments and unproven packaging-transition remainders fail closed.
An audited physical roll count/correction workflow is outside this sale/opening extension;
no automatic inventory correction or fake historical opening is included. Existing
packaging transition tests now explicitly verify this preservation barrier.

Production deployment, writer pause, verified backup/restore, office-overlay integration
and activation remain separate approved release work. Migration reversal is blocked once roll provenance or new confirmation data exists;
only the unused additive schema may be reversed safely: retain the additive schema and history and use a compatible write-disabled
build during rollback. A previous empty-meter writer is unsafe after multi-roll use.

Recommended commit: one cohesive inventory feature commit including schema, services,
UI, contract and tests. No unrelated office work should be staged.

Unused-schema rollback is allowed only when no roll, sale-roll link or new confirmed-length
record exists. Populated provenance blocks reversal with IrreversibleError; no historical
rolls are deleted to make a rollback pass. Existing schema-preservation tests retain their gates.

## Validation observations

An early serial full-suite attempt exposed an empty-schema reversal compatibility issue:
existing preservation tests migrate back through unused features. Unconditional
irreversibility left other apps partially downgraded in the synthetic test database.
Those diagnostic runs were interrupted. The fix permits reversal only when the roll
extension has no provenance or confirmed-length records. No posted history is removed.
The unchanged repository migration preservation tests plus the new populated-reversal
barrier now pass in the focused gate (39 tests, 296.317 seconds).

Final check: no Django issues. Final drift validation: no changes detected.
Final Edge acceptance: 1 test passed in 7.834 seconds. Final old-schema upgrade rehearsal:
0024 -> 0025 passed, with original posted movement snapshots unchanged.
Read-only synthetic roll audit: count_required=0. Whitespace validation: git diff --check
passed. The final full-suite result is appended after completion.

Final release source fingerprint (16 changed Python/template/Compose files; documents
excluded): SHA-256 of the sorted per-file SHA-256 manifest is
`982590836cf086ed4be56edf6ea399021e4570fb0f859588ff0df993b78935c9`.
The ignored `.cable-source-manifest.log` contains the individual hashes.

After preserving the source-verified runtime quantity guard, the final focused modules
passed 34 tests in 17.946 seconds. The preceding full run (before that final guard/test
integration) passed 1,056 tests in 421.924 seconds. A final full run with the complete
source fingerprint above is the release verification result to use below.

## Final release verification result

All commands completed successfully with exit code 0 against isolated PostgreSQL 16.

| Gate | Actual command/result |
| --- | --- |
| Django check | `python manage.py check` ? no issues (0 silenced) |
| Migration drift | `python manage.py makemigrations --check --dry-run` ? no changes detected |
| Domain + existing migration preservation regressions | `python manage.py test inventory.test_packaging_migrations products.test_migrations inventory.tests_cable_rolls inventory.tests_box_opening inventory.tests_box_opening_transition --keepdb` ? 39 passed in 296.317 s |
| Final release guard + domain regressions | `python manage.py test inventory.tests_cable_rolls inventory.tests_box_opening inventory.tests_box_opening_transition --keepdb` ? 34 passed in 17.946 s |
| Complete final-source suite | `python manage.py test --keepdb --noinput --parallel 4` ? **1,057 passed in 411.947 s**, no failures, errors or skips |
| Final Edge acceptance | `python manage.py test inventory.browser_cable_rolls.CableRollBrowserChecks --keepdb` ? 1 passed in 7.834 s |
| Actual schema upgrade rehearsal | `python manage.py shell -c "exec(open('tools/verify_cable_roll_upgrade.py').read())"` ? 0024 -> 0025 PASS; posted movement snapshots unchanged |
| Synthetic reconciliation | `python manage.py audit_cable_rolls --fail-on-drift` ? count_required=0 |
| Patch whitespace | `git diff --check` ? passed |

The final full command used the Compose web service with project
`jims-continuous-cable-browser`, files `compose.packaging-test.yml` and
`compose.cable-browser-test.yml`. The final source fingerprint above remains unchanged.
Raw result: `.cable-full-release.log`. The COUNT_REQUIRED=1 output inside focused/full
logs belongs to the deliberately inconsistent synthetic test fixture; the read-only
operator audit itself passed with zero differences.

Acceptance verified: 305 -> sell 300 -> remainder 5 -> explicitly open another box for
10 -> sell 10 -> remainders [5, 295] -> sell 4 from the 5 roll -> [1, 295]. Further tests
cover no split despite sufficient aggregate stock, different roll acquisition costs,
final depletion rounding, simultaneous sales, duplicate openings/payments, denied roles,
inactive actors, unaudited support and foreign tenants, verified backfill and ambiguous
ledger refusal. Test runtimes are removed after verification; ignored logs remain private.

Ready for source review. No commit/push, office migration or production deployment
was performed. Count/correction tooling for ambiguous legacy rolls, office overlay
integration and an approved production release remain intentionally separate work.
