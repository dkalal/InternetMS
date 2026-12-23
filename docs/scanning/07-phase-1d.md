# Phase 1D | Browser stabilization and office compatibility

22 December 2026. Branch `feature/office-pos-product-refinements` started at
`5c0eaa5dbaaee30956c0088ec3d94328bc20b2a6` (scanner 1A through 1C).
Only local presentation and optional browser tests changed. The follow-up
instruction authorizes committing and pushing this phase. No deployment,
office edits, schema changes or production scanner activation.

## Reproduction and evidence

Windows, Python 3.14.5, Django 5.2.19, Playwright 1.64.0, headless Microsoft
Edge 159.0.4402.72, synthetic authenticated tenants via StaticLiveServerTestCase.
The default sandbox denied the CDN request (ERR_NETWORK_ACCESS_DENIED).
Explicitly aborting public requests produced the same interception with
ERR_FAILED. The standard Playwright actionability timeout was 30 seconds.
The five isolated runs below each exited 1. Grouped, five errors in 196.617s.
The three original modules together had five errors in ten tests (232.209s).
These are test runner durations excluding setup.

| Original failure | Cause and observed evidence | Local fix | Isolated result before / after (seconds) |
| --- | --- | --- | --- |
| Stock increase/decrease serial rules | Product input covered the increase radio. Listbox was closed | Include padding and borders in grid control widths | error 44.850 / pass 5.688 |
| Catalogue grid and product creation | Import layer covered More. After that fix the closed tablet sidebar also intercepted New product | Hide inactive states locally and constrain embedded form | error 43.194 / pass 5.732 |
| Category and unit prefill | File upload surface took the More click before the editor opened | Scope hidden state to purchase workspace | error 44.064 / pass 6.563 |
| Desktop/mobile keyboard import | Same fixed layer blocked entry to the workflow | Hide closed dialog and inactive steps, contain dimensions | error 43.104 / pass 10.219 |
| Seven-column mapping | Same interception before any mapping code ran | Same local visibility and sizing rules | error 43.800 / pass 6.867 |

At 1440 x 1000 the baseline CSS from Git gave a product input at (312,483)
sized 232 x 48, static, content-box. elementsFromPoint at the radio center
returned id_product-search before id_direction_0. The portalled listbox
was display none, fixed at z-index 55 with zero area. The corrected input
is 174 x 36 at (304,475), border-box. The radio now wins the hit test.
The input's transition did not explain persistent overlap.

The import element is a div with role dialog, aria-modal true and a hidden
**class**, without a native hidden attribute or inert state. Offline it
computed to block, fixed, visible, opacity 1, pointer-events auto, z-index
70, no transform or animation, 1440 x 1000 at (0,0). The upload input
and label won the hit test above the native summary. After correction it
computes to none with zero area and the summary receives the hit.
The purchase toolbar itself was enabled. At 768px the mobile navigation
was fixed over the page because JS toggles the class while the local rule
only selected the HTML attribute. The desktop sticky navigation remains.

Temporary synthetic screenshots covered stock, More, catalogue, nested
category, desktop and mobile mapping, import list/editor and 200 rows.
Before/after inspection used the four original stylesheets read from
Git through Django's static finder and then the working files. No click
bypass, retry policy, injected test styles or timeout changes were used
for the corrected workflows. Offline screenshots still show unstyled
fonts, navigation actions and spacing. A visible skip link and duplicated
navigation controls illustrate the remaining utility dependency.

## Files and risks

| File | Change and reason | Regression exposure |
| --- | --- | --- |
| inventory/static/inventory/css/entry-tables.css | Supply missing border-box and page margins on stock and purchase pages | Field dimensions and responsive wrapping |
| inventory/static/inventory/css/jims-ui.css | Match the sidebar class below 1024px as well as the attribute | Shared mobile navigation, including POS |
| inventory/static/inventory/css/purchase-workspace.css | Make closed states independent of the CDN. Supply flex sizing, scrolling and backdrop for creation and bulk selection | Dialog stacking, available space and import layout |
| products/static/products/workspace.css | Contain the embedded grid within the iframe | Embedded catalogue sizing |
| inventory/browser_serial_validation.py | Remove style injection and forced native selections. Use visible search controls | Coupled to actual accessible UI |
| inventory/browser_purchase_actions.py | Remove test-only visibility CSS | Exposes missing asset regressions |
| inventory/browser_offline.py | Add three real Edge checks restricted to the live server | Requires Edge and Playwright, optional module |
| docs/scanning/07-phase-1d.md | Record evidence, limitations and integration gates | Review against the release image before use |

The tests use 1920x1080, 1366x768, 1280x720, 1024x768, 768x1024,
390x844 and 360x800. They check document width and hit targets,
selection with arrows and Enter, Escape, outside clicks and both radios.
More opens from the keyboard. Tab stays within the active import dialog.
Escape restores focus to the opener and body overflow. Reopening preserves
paste input. The template URL is checked. Creation cancellation returns
focus, and a two-product selection preserves quantity, cost and serials
through import cancellation and drawer reopening without creating a purchase.
The existing tests exercise nested category creation, prices, validation,
bulk changes, serial duplicates, mapping and save/receive boundaries.
No screen reader or physical scanner test was performed.

## Running the checks

Run from the repository in a development virtualenv with Edge installed.
Use a temporary SQLite file for the test database. Shared in-memory SQLite
produced a savepoint race and HTTP 500 during an intermediate concurrent
live-server run (one failure and eleven errors including subtests). A
dedicated file gives each thread its own connection. A separate early
run with the first CSS fix still failed in the catalogue at mobile width.
Individual diagnostic runs used Django's fast model schema setup. The
repeated regression runs use migrations. Optional imports normally write
screenshots under .backups/purchase-import. Redirect screenshot output
to a fresh temporary directory when preserving existing captures.

```python
# Run as a local Python script from the repository root.
import os, tempfile, django
os.environ.update(DJANGO_SETTINGS_MODULE='internetservices.settings',
                  DATABASE_URL='', DJANGO_DEBUG='1')
from django.conf import settings
from django.core.management import call_command
from playwright.sync_api import BrowserContext, Page
from pathlib import Path

with tempfile.TemporaryDirectory() as temp:
    settings.DATABASES = {'default': {
        'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:',
        'OPTIONS': {'transaction_mode': 'IMMEDIATE'},
        'TEST': {'NAME': temp + '/test.sqlite3'}}}
    django.setup()
    original = BrowserContext.new_page
    def local(context):
        page = original(context)
        page.route('**/*', lambda r: r.continue_()
                   if r.request.url.startswith('http://localhost:') else r.abort())
        return page
    BrowserContext.new_page = local  # omit this line for online checks
    capture = Page.screenshot
    def screenshot(page, *args, **kwargs):
        if kwargs.get('path'):
            kwargs['path'] = str(Path(temp) / Path(kwargs['path']).name)
        return capture(page, *args, **kwargs)
    Page.screenshot = screenshot
    modules = ['inventory.browser_serial_validation',
               'inventory.browser_purchase_actions',
               'inventory.browser_purchase_import', 'inventory.browser_offline']
    for run in range(3):
        call_command('test', *modules, keepdb=True)
```

For the original revision omit browser_offline. For individual checks
replace modules with one label below. Use all five for the grouped run.

```text
inventory.browser_serial_validation.SerialFeedbackBrowserChecks.test_stock_increase_and_decrease_have_different_existing_serial_rules
inventory.browser_purchase_actions.PurchaseProductModalBrowserChecks.test_catalog_grid_validates_and_adds_products_to_open_purchase
inventory.browser_purchase_import.PurchaseImportBrowserChecks.test_category_selection_prefills_active_allowed_unit_in_editor_and_bulk
inventory.browser_purchase_import.PurchaseImportBrowserChecks.test_desktop_mobile_resolution_and_keyboard
inventory.browser_purchase_import.PurchaseImportBrowserChecks.test_seven_column_source_mapping_desktop_mobile_and_application
```

## Verification log

* Original styles from Git with live CDN and the strengthened tests passed
  5/5 in 27.688s. The corrected version passed online 5/5 in 37.309s.
  The network trace showed the redirect and a 200 for 3.4.17 and local
  tailwind-config.js. The unversioned script is shared via templates/base.html.
* With public networking blocked the corrected group passed in 36.403s
  and three consecutive runs passed 5/5 in 26.538, 28.960 and 34.963s.
  The only expected failed public request was the blocked CDN. HTTP 400s
  from product creation and row preview accompanied deliberate invalid
  price and mapping inputs. No unhandled page exceptions in the passing runs.
* A broader 13-test run passed in 73.818s and then hit a SQLite write
  lock during the separate purchase submission test (one failure and one
  error in 111.391s). This was an HTTP 500 during save, outside the five
  original clicks. Use transaction_mode IMMEDIATE in the temporary test
  settings to serialize SQLite writers before read-to-write upgrades.
  No production connection settings or action timeouts changed.
* Final offline run with IMMEDIATE passed all 13 tests three times
  consecutively in 51.763, 56.149 and 54.286s, exit 0.
* Node commands `node --test inventory/js_tests/scanner-core.test.cjs`,
  `node --test inventory/js_tests/scanner-keyboard.test.cjs`,
  `node --test inventory/js_tests/scanner-interpreter.test.cjs` and
  `node --test inventory/js_tests/*.cjs` exited 0 with 14, 11, 11 and 46
  successes respectively. `python -B inventory/browser_scanner.py -v`
  passed all 7 in 4.893s. These checks cover the existing isolated
  scanner including keyboard, focus, duplicate, GS1 and quantity handling.
* PostgreSQL 16 in a dedicated internal Compose network, synthetic
  database on tmpfs, Django 5.2.19. Commands ran in sequence with
  shell fail-fast. Check had zero issues, migration check reported no
  changes, migrate --plan succeeded on the empty database. No existing
  database was migrated. Focused 348/348 in 172.754s. Full suite
  1041/1041 in 503.793s. All five commands exited 0. The test project
  was removed after verification.

```sh
docker compose -p scanner1ddec22 -f compose.packaging-test.yml up -d --wait db
docker compose -p scanner1ddec22 -f compose.packaging-test.yml run --rm --no-deps -e PYTHONDONTWRITEBYTECODE=1 web sh -ec '
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --plan
python manage.py test inventory.tests_serial_validation inventory.tests_purchase_contract inventory.tests_box_opening inventory.tests_box_opening_transition inventory.tests_purchase_workspace inventory.tests_purchase_mixed_import inventory.tests products billing --keepdb --parallel 4
python manage.py test --keepdb --parallel 4'
docker compose -p scanner1ddec22 -f compose.packaging-test.yml down
```

## Phase 1E proposal | Local Tailwind build and offline readiness

The repository has runtime configuration and Python class strings in
internetservices/tailwind.py. There is no pinned local Tailwind compiler
or generated utility bundle. The CDN URL currently redirects to 3.4.17.
Blocking it removes Preflight and utilities such as hidden, flex, inset,
sizing, spacing and responsive classes. The local CSS covers the tested
controls. It cannot guarantee offline parity across 148 direct base template
extensions and their includes.

1. Pin compatible 3.4.17 build tooling and a dependency lock. Translate
   inventory/static/inventory/js/tailwind-config.js design tokens and
   breakpoints into a build config. Preserve existing CSS order.
2. Scan all templates/**/*.html, app templates, Python forms/widgets,
   internetservices/tailwind.py and static JS. Audit class construction,
   including inventory-ui.js, jims-ui.js, purchase-import.js, money-inputs.js
   and users' team-access.js. Enumerate runtime states and responsive, focus,
   status color and arbitrary-value variants where literal discovery fails.
3. Compile minified CSS in a Docker build stage before collectstatic.
   Verify hashed paths, WhiteNoise compression and a clean build with
   no runtime public requests. Record raw, gzip and Brotli sizes and compare
   with the current runtime output before setting a budget. The generated
   size is unknown until content scanning and safelist evaluation.
4. Compare connected and disconnected screenshots for the shell, POS,
   catalogue, purchase, import, tracking, stock, billing, permission
   variants and mobile. Check Preflight changes, keyboard navigation and
   cache invalidation. Remove the CDN only after acceptance, retain the
   previous image and repeat PostgreSQL and browser checks.

## Release evidence

| Reference | Resolved revision | Unique changes since common ancestor |
| --- | --- | --- |
| feature/office-pos-product-refinements before 1D | 5c0eaa5dbaaee30956c0088ec3d94328bc20b2a6 | Isolated scanner code, tests, demo and contracts |
| integration/continuous-cable-office-20261216 | eaebede97aa3730e761f55af3205ff7bdcc09eed | Cable rolls, POS instructions and agreed pieces |
| release/cable-pieces-20261217 | eaebede97aa3730e761f55af3205ff7bdcc09eed | Same committed history |
| Common ancestor | 3fa928702226417bb0ce40e6410c99fd3f57a8de | POS and product refinements |

Git merge-base, worktree list, left/right count (1/4) and path comparison
showed four office-only commits:

* a24a95fc712dd6eea963a5abe8bd834c96c11cd6 continuous rolls
* 7e70dc4ec247ee655be4e264bc50ff6608cc4c78 integration merge
* 8220349e3166e4f70cc5ed59759eeea5296211d3 Swahili guidance
* eaebede97aa3730e761f55af3205ff7bdcc09eed multiple cable pieces

No committed path overlap with scanner or 1D changes. Office modifies
inventory and billing models, services, forms, views and tests, POS cart,
box and print templates and rehearsal tooling. It adds inventory 0025
and 0026 and billing 0039. Scanner alone lacks those features and
migrations. Base, purchase grid/import/tracking, stock template, serial
validation, shared JS/CSS, Tailwind config, product workspace and main
Dockerfile have no office-branch delta from the ancestor. Product media
was neither copied nor inspected. The integration worktree also has local
browser_cable_rolls.py and box_opening_confirm.html edits excluded here.

A disposable local clone checked out detached eaebede, merged 5c0eaa5
with --no-commit --no-ff and applied the 1D changes. No textual conflict.
The first isolated run lacked the staticfiles manifest. After running
collectstatic in a fresh clone (183 files copied and 877 post-processed),
system and migration checks passed. SQLite ran 66 tests in 59.260s, including the three offline checks.
59 passed and seven row-lock tests required has_select_for_update.
A separate clean rehearsal on PostgreSQL 16 ran all 63 backend tests
including those seven in 22.590s, exit 0. The labels were inventory.tests_cable_rolls,
inventory.tests_box_opening, inventory.tests_box_opening_transition,
inventory.tests_purchase_workspace and inventory.tests_serial_validation.
The synthetic Compose project scanner1dmerged22 was removed.

Read-only Docker inspection confirmed the web container used
`jims-continuous-cable:compact-catalogue-layout-20261219`, image
`sha256:fe632dbb934057626696047d3e868dbf165892a238fc1f635426cbc77ad3ad4a`.
Its revision label points to eaebede. An older handover describes a
different tag and digest. A disposable read-only container with no network
or office volumes compared 70 source hashes with Git across inventory and
product static files and templates, base and selected services/forms/views.
67 matched. Three differed:

* inventory/static/inventory/css/jims-ui.css includes layout changes
  outside the 1D sidebar lines. Lines 616 through 648 matched.
* inventory/static/inventory/js/inventory-ui.js differs near line 1167.
* templates/inventory/cart_detail.html differs across the catalogue.

No actual deployed workflow was exercised. These differences mean a clean
Git merge cannot establish deployed compatibility. The mounted filesystem,
compiled assets, data and any further image deltas remain unverified.

## Decision and rollback

* **Browser stabilization — GO** for the five targeted interactions.
* **Offline frontend — CONDITIONAL GO** for these controls with a reachable
  Django server. App-wide offline parity requires Phase 1E.
* **Office release — NO-GO** until the deployed catalogue deltas and
  uncommitted office work are reconciled and tested on the release base.
* **Phase 2A — CONDITIONAL GO** for isolated development after agreeing
  the integration base and offline asset gate. No production activation.

Continuing on the scanner branch alone is simple but risks losing cable
features if shipped. Prefer a future integration branch from verified
office source. First capture image-only changes in reviewed source, then
apply scanner and 1D commits, retain the office migration chain and build
a reconciled candidate. Compare POS, box opening, multiple pieces, billing,
stock, serials, procurement and image assets on synthetic PostgreSQL.
Rehearse rollback to the prior immutable image with compatible schema.
No release branch was changed.

Tenant scoping, authentication, RBAC, price visibility rules, stock
posting, adjustment rules, billing, audit history and cable logic remain
unchanged. CSS visibility never grants access. Existing Compose changes,
handover files, worktrees and ZIP are outside the commit.

To roll back only 1D after publication, use a fresh clone of the feature
branch, identify the exact commit with
`git log -1 --format=%H -- docs/scanning/07-phase-1d.md` and inspect it
with `git show --stat <sha>`. Run `git revert --no-edit <sha>` there.
If conflicted, `git revert --abort` leaves the original tree intact.
Retest and submit the revert for review. No history rewrite, database
reversal or changes to the office worktrees are needed.
