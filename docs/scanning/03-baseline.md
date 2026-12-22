# H. Regression evidence • 21 December 2026

Windows checkout, Docker Compose synthetic project only. Reviewed compose.packaging-test.yml before starting. Internal verification network, no published database port, fresh tmpfs postgres:16-alpine, isolated db hostname and separate Django test database. Existing jims-packaging-test:phase1 image with root source mounted, Django 5.2.19. No office database connection or live migration status check. Reproduction equivalent to the combined shell invocation below. Use fresh project names for repeat runs.

```powershell
docker compose -p scanphase0dec21 -f compose.packaging-test.yml up -d --wait db
docker compose -p scanphase0dec21 -f compose.packaging-test.yml run --rm --no-deps -e PYTHONDONTWRITEBYTECODE=1 web sh -ec 'python -m django --version; python manage.py check; python manage.py makemigrations --check --dry-run; python manage.py migrate --plan | grep "^inventory"; python manage.py test inventory.tests_serial_validation inventory.tests_purchase_contract inventory.tests_box_opening --keepdb; python manage.py test --keepdb'
docker compose -p scanphase0dec21 -f compose.packaging-test.yml down
node --test inventory/js_tests/*.cjs
```

- System check 0 issues, 0 silenced. No changes detected. Plan filtered to inventory on empty db showed 0001_initial through 0024_box_opening, including both packaging foundation migrations. No migration created. Test database setup exercised migrations.
- Focused summary repeated in scanphase0focus21 after truncated console output. 29 discovered, 29 passed, 0 failed/errors/skipped, 17.668 s. Node 10 discovered, 10 passed, 0 failed/skipped/cancelled, 207.2145 ms.
- Full suite result below. Includes default Django test discovery across products, inventory, billing, users and other applications. Optional browser_* modules require explicit labels.

## Browser evidence

Local .venv Django 5.2.19, Playwright headless Edge, forced in-memory SQLite before django.setup(), debug on and database URL cleared. This exercises browser behavior only. Exact runner:

```powershell
$env:DATABASE_URL=''; $env:DJANGO_DEBUG='1'; $env:PYTHONDONTWRITEBYTECODE='1'; .\.venv\Scripts\python.exe -c "import os; os.environ['DJANGO_SETTINGS_MODULE']='internetservices.settings'; from django.conf import settings; settings.DATABASES={'default':{'ENGINE':'django.db.backends.sqlite3','NAME':':memory:'}}; from django.core.management import call_command; import django; django.setup(); call_command('test','inventory.browser_serial_validation','inventory.browser_purchase_actions','inventory.browser_purchase_import',keepdb=True)"
```

10 discovered, 5 passed, 0 assertion failures, 5 errors, 0 skipped in 229.451 s. All five were 30 s Playwright timeouts on existing code. No scanner runtime changes. No evidence these are production failures. Other optional browser modules, physical scanners and real phones were not exercised.

|Module|Test suffix after test_|Observation|
|---|---|---|
|inventory.browser_serial_validation|stock_increase_and_decrease_have_different_existing_serial_rules|Increase radio click intercepted by id_product-search combobox on isolated retry|
|inventory.browser_purchase_actions|catalog_grid_validates_and_adds_products_to_open_purchase|.purchase-more summary click timeout|
|inventory.browser_purchase_import|category_selection_prefills_active_allowed_unit_in_editor_and_bulk|Same selector. Retry showed purchase-import hidden dialog intercepting pointer events|
|inventory.browser_purchase_import|desktop_mobile_resolution_and_keyboard|Same selector timeout|
|inventory.browser_purchase_import|seven_column_source_mapping_desktop_mobile_and_application|Same selector timeout|

Repeated stock and category tests together, 2 errors in 75.190 s. Stock alone, 1 error in 40.908 s. Both targets exist in templates. Investigate computed styles, CDN utility availability and overlays in a separate fix. No injected workaround, forced pass or test change. Block drawer rollout until green.

## Synthetic measurements

Node performance.now(), 30 calls to existing serial-validation.js duplicates per size with one value per row, unique, all equal or alternating empty. Milliseconds per call, noisy single runs. Rapid simulation of 1,000 successive appends to one string plus a full duplicates pass per append took 105.7085 ms total. No hardware events, DOM or rendering included.

Separate scanphase0perf21 tmpfs project, same Compose file, web python manage.py shell via stdin. Checked PostgreSQL db target before synthetic migrate. Initial harness lacked client, failed before measurements and was discarded. Fresh project used LiveSerialCheckTests with Client and setUp, one tenant match plus synthetic misses, five authenticated check calls per size with CaptureQueriesContext. Asserted 200 and exact conflict list. Median elapsed includes Django middleware, excludes network. Last call per size counted nine SQL statements. Tiny stock table, concurrent suite running, no production extrapolation.

|Rows or serials|Unique ms|Repeated ms|Mixed ms|Endpoint median ms|
|---:|---:|---:|---:|---:|
|1|0.009|0.004|0.012|7.02|
|10|0.008|0.424|0.007|6.88|
|50|0.080|0.267|0.083|11.35|
|100|0.054|0.516|0.036|8.64|
|200|0.301|1.397|0.070|6.11|
|500|0.220|2.773|0.191|7.75|
|1000|0.257|5.181|0.346|9.20|

The Map pass scales with tokens plus sorting duplicate labels. Repeated large error strings, form-wide FormData copies, per-control rendering and per-unit stock inserts need separate profiling. No N+1 trend here for read-only check. No measured posting, heap, bundle, DOM or concurrent operator results.

Purchase import caps are 200 rows, 100,000 text characters, 250,000 file bytes and 10,000 source rows. Django defaults observed locally are 1,000 formset max (no explicit validate_max here), 1,000 request fields and 2,621,440 memory bytes for request data excluding file content. Many fields per row can exhaust limits well before 1,000 rows. A 1,000-value check can exceed the JSON field cap. Count characters after encoding. Never silently truncate or split a receipt.

Proposed gates at all seven sizes, including mixed lines, 10 scans/s, duplicate storms, five simultaneous operators, delayed/out-of-order responses and simultaneous competing writes. Aim for local p95 under 50 ms, endpoint LAN p95 under 300 ms excluding debounce, no growing query count for lookup, at most one active validation per form, no camera bytes on ordinary pages and under 15 KiB compressed foundation. Profile long tasks, retained nodes after 100 drawer switches, heap and SQL on representative data. Test exact limits and one over. Require zero silent loss, duplicate postings, unauthorized reads or accidental submits. Rerun PostgreSQL TransactionTestCase races with distinct connections and real Edge/Android/iOS before enabling affected phases.

## Full result and disposition

python manage.py test --keepdb completed with exit 0. Found and ran 1,041 tests in 1,020.852 seconds. 1,041 passed, 0 failures, 0 errors, 0 skipped. No changes to tests. Reported SKU benchmarks for 200 products were 3,806 persistence queries in 1.856 s and 5,025 workspace queries in 4.171 s, one initialization scan each. These are not scanner measurements. Temporary projects scanphase0dec21, scanphase0focus21 and scanphase0perf21 were taken down.

Conditional go for separately authorized isolated phase 1 only. Before integration identify the intended release tree and repeat this baseline there. Resolve the Edge failures before drawer rollout. Require representative manufacturer label samples before accepting ambiguous formats. Case-sensitive identity would need separate business approval and migration analysis. No change to canonical identity is assumed.
