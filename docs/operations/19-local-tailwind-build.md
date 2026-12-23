# Local CSS and release verification

## Build and update

The original unversioned Play CDN redirected to 3.4.17 in Edge and curl.
Use the [v3 CLI](https://v3.tailwindcss.com/docs/installation) with that
exact version. The project already runs Node tests and had no CSS compiler.
[Locked npm installation](https://docs.npmjs.com/cli/v11/commands/npm-ci/)
gives Windows and Linux a shared dependency graph and integrity checks.
A standalone executable would need per-platform checksums. A separate
[Docker stage](https://docs.docker.com/build/building/multi-stage/) would
add a base image and registry dependencies to office rebuilds. Instead,
review and commit the generated CSS with its source. CI recompiles and
compares bytes without overwriting the working copy.

Run from the repository root with a supported Node LTS (CI uses 22).
PowerShell 5.1 can call npm.cmd directly. On Linux use npm.

```powershell
npm.cmd ci --ignore-scripts
npm.cmd run css:build
npm.cmd run css:check
# Optional foreground development watcher
npm.cmd run css:watch
```

To upgrade, review release notes, pin the new exact version using npm
install -D --save-exact --ignore-scripts, inspect every lockfile change,
reinstall with ci, rebuild and repeat visual, browser and release checks.
Do not refresh browser data or change compiler major implicitly.

## Asset inventory

| Resource | Delivery |
| --- | --- |
| Preflight and utilities | frontend/input.css and frontend/tailwind.config.cjs produce inventory/static/inventory/css/jims-tailwind.css |
| Theme | One build config carries brand shades, accent, support, surfaces, text, border, panel radius and both shadows. Default v3 screens, spacing, dark mode, typography, animation and reset. No plugins or global important. |
| Components | Existing app CSS, template styles and inline rules. The old injected style came last in document.styleSheets. Keep the local link after extra_css. |
| Interaction | Local app scripts including validation, money, purchase import, navigation and product workspace. Scanner assets remain inactive outside their existing fixtures. |
| Icons and fonts | Inline SVG includes and system font stacks. Empty data favicon avoids an implicit missing request. No external font or icon downloads. |
| Links | WhatsApp and office navigation remain user-initiated links. SVG namespace URIs are identifiers. Historical browser cache hooks and documentation URLs are outside page delivery. |

[Content discovery](https://v3.tailwindcss.com/docs/content-configuration)
covers shared and app HTML, static JS and application Python including
internetservices/tailwind.py. Extend the app list when adding an app.
Keep complete utility literals in conditional branches and classList calls.
Examples include amber warnings, emerald success, rose validation,
disabled cursors, focus rings, hidden and flex dialogs and responsive
navigation. No safelist is needed. Do not construct utility fragments from
business values. Keep test fixtures, generated CSS, media and evidence
outside the content roots.

## Verification

Use a disposable checkout with synthetic settings, a test-only database,
an empty local STATIC_ROOT and Edge with requirements-test.txt installed.
Never inherit a live DATABASE_URL. Browser tests write private screenshots.
Check the exit code of each command before continuing.

```powershell
python manage.py findstatic inventory/css/jims-tailwind.css
python manage.py collectstatic --noinput
python manage.py test inventory.browser_local_styles inventory.browser_offline --keepdb
python manage.py test inventory.browser_cart_workspace products.browser_workspace inventory.browser_cable_rolls inventory.browser_purchase_import inventory.browser_purchase_actions inventory.browser_serial_validation inventory.browser_offline inventory.browser_scanner --keepdb
python manage.py test work_reports.browser_assignments billing.browser_document_flow inventory.browser_cart_checkout inventory.browser_entry_tables customers.browser_balance_summary --keepdb
```

The first command group for browser tests explicitly intercepts public
requests. For the wider suite use a loopback-only browser network or a
dead HTTP proxy with loopback bypass. Confirm blocking on an unchanged
baseline. Repeat with normal networking and DNS failure for the CDN alone.
Use fresh contexts and repeat GET navigation in the same context before
interaction. Playwright routing disables HTTP cache, so use proxy controls
for cache probes. Confirm actual cache hits independently with WhiteNoise.

M2A lost border-box sizing on the full-width padded .jims-workspace and
the body reset. Cart customer layout, checkout, disabled picker, meter entry
and product editing failed document width checks. Widths included 1496 at
1440 and 414 at 390. Product creation waited for the missing sans family.
Local Preflight and utilities restored the six original tests. The original
31 tests passed with public access blocked, including seven scanner tests.
Compare synthetic screenshots, stock and price visibility, action alignment,
drawer focus, keyboard operation and document width. Keep screenshots
and network logs private. The new navigation check covers 19 widths.

## Release and recovery

Build only from a clean committed export. In PowerShell avoid binary pipes.

```powershell
$rev = git rev-parse HEAD
$dir = Join-Path $env:TEMP "jims-$rev"
New-Item -ItemType Directory -Path $dir -ErrorAction Stop
git archive --format=tar -o "$dir.tar" HEAD
tar -xf "$dir.tar" -C $dir
docker build --label "org.opencontainers.image.revision=$rev" -t "jims-1e-candidate:git-$($rev.Substring(0,12))" $dir
```

Docker copies the reviewed stylesheet before [collectstatic](https://docs.djangoproject.com/en/5.2/ref/contrib/staticfiles/).
Build inputs and node_modules stay outside the runtime. With DEBUG off
verify [WhiteNoise](https://whitenoise.readthedocs.io/en/stable/django.html)
manifest entries, content hashes, compression and immutable response headers.
Check Gunicorn health, readiness, login and local assets on an internal
network. A CSS change must produce a new hashed URL.

Keep the validated image and its predecessor, bundles, Python 3.13 slim
base digest, PostgreSQL 16 test image, Docker layers, Debian indexes and
packages (PostgreSQL client, Pango, HarfBuzz and dependencies), pinned
Python wheels plus pip, Node installers and npm cache for each target.
Keep browser installers separately. Test npm ci --offline --ignore-scripts
and css:check in a fresh export. A network-disabled Docker probe failed
at apt. Retain a verified local package mirror and wheelhouse before any
cache removal. A warm cache cannot establish an air-gapped cold rebuild.

Rollback by selecting the preserved previous image with its matching
manifest and assets. It requires CDN connectivity for full styling.
No schema rollback is needed. Before M2B review history for confidential
material, rerun CI, verify independent restoration and obtain publication
approval. No publication, cleanup or deployment is implied.
