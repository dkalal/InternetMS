# Phase 1A scanner core

Implemented in the repository root on feature/office-pos-product-refinements at
3fa928702226417bb0ce40e6410c99fd3f57a8de. The separate office worktrees remain at
other revisions. This implementation is inactive and does not certify those releases.

New files are scanner-core.js, scanner-core.test.cjs and this document. Existing
Phase 0 files, Docker edits, handover files and worktrees remain untouched.

## API and consumer contract

Browser export is JimsScanner. CommonJS exports create. Import needs no DOM.
create({readContext, readEntries, onCandidate, announce}) returns start(), pause(),
reset(), destroy(), ingest(candidate) and getState(). Initial state is IDLE.
start validates and enters ACTIVE, pause enters PAUSED, reset returns to IDLE,
destroy permanently enters DESTROYED and releases callbacks. None clears entries.
Lifecycle transitions are synchronous. start returns structured feedback. Other
lifecycle methods return undefined. Repeated calls are safe.

Context requires nonempty bounded string operation, lineKey and productId, a
nonnegative safe integer revision and serialized true. deleted invalidates it.
Only lookup with unbounded true omits expectedQuantity. All other contexts require
a nonnegative safe integer quantity, including zero. Quantity changes without a
revision change apply at the next scan. Identity or revision changes pause and
require explicit start. Increases never happen automatically. Client context has
no authorization value.

readEntries returns a fresh array of strings containing individual existing
serials for the active context. Maximum 1,000 entries, each at most 160 JS code
units. Split manual textarea text with the existing parser in the future host.
This core does not count other lines toward this line's quantity. Cross-line
checks remain the existing controller's responsibility. Invalid or duplicate
manual entries still consume capacity. A malformed snapshot (including a combined
comma or newline list in one entry) blocks insertion. At 1,000 entries the host
must supply a new bounded snapshot before adding any more, even for lookup.
Counts never indicate server verification.
Entries are read on every ingestion and never mutated by the core. Removing an
entry permits rescanning. There is no hidden serial history.

Candidate is {value, source, format?}. value must be a string. Sources are keyboard,
camera, paired-phone or manual. Optional format is a string up to 80 code units.
Unknown properties are ignored and never copied. The consumer receives a frozen
{value, source, format, contextKey}. It must synchronously insert exactly once into
its authoritative entries and return literal true. false or any other value is
rejection. Exceptions yield CALLBACK_ERROR without exception details. Promise
returns are unsupported and rejected, with native rejection consumed. Async code
can still cause external side effects, so consumers must not use async callbacks.
The core cannot reverse a callback that inserts and then throws or returns false.
ReadEntries must reflect any actual insertion even after such failures.

Reentrant ingestion is rejected while readers, insertion or acceptance feedback
run. Context is reread immediately before delivery. Announcement exceptions are
contained and nested announcements suppressed. Callbacks should not perform
lifecycle changes during acceptance. A completed synchronous insertion remains
accepted even if its callback pauses or destroys the scanner.

## Validation and feedback

Single candidates reject comma, C0/C1 controls and line separators before trimming.
Raw and normalized length are bounded at 160 JS code units. trim().toUpperCase()
preserves punctuation, internal spaces and leading zeros. Node and browser hosts
with JimsSerialValidation loaded reuse its public parse function. A standalone
browser without that module uses the two string operations directly to avoid
registering the form controller. Tests compare this fallback against parse.
The array contains just one line, so a direct membership check avoids creating
cross-line duplicate messages. Existing form validation stays authoritative.
Only SCANNER_ACTIVE and CANDIDATE_ACCEPTED return ok true. The former reports
activation only. Malformed Unicode with unpaired surrogates fails closed.

JS and Python differ on Unicode trimming and length, and uppercase can expand.
No composition normalization or arbitrary prefix removal is introduced. JS bounds
are conservative for astral characters. GS1, MAC, GTIN and manufacturer parsing
are Phase 1C. A scheme-like prefix or // returns REVIEW_REQUIRED, including MAC
forms with a leading letter. This conservative review rule does not classify
numeric labels as invalid or claim manufacturer barcode payload verification.

Results contain ok and code. Successful acceptance additionally includes canonical
value and source. Codes implemented are CANDIDATE_ACCEPTED, SCANNER_ACTIVE,
EMPTY_INPUT, INVALID_INPUT, INVALID_TYPE, TOO_LONG, INVALID_CONTEXT,
STALE_CONTEXT, NOT_SERIALIZED, INVALID_QUANTITY, DUPLICATE, LIMIT_REACHED,
SCANNER_INACTIVE, SCANNER_PAUSED, SCANNER_DESTROYED, CALLBACK_REJECTED,
CALLBACK_ERROR and REVIEW_REQUIRED. Optional announce receives the same immutable
structured result. Presentation and translation belong to the host.

A captured candidate is raw adapter input. Local acceptance means the synchronous
consumer accepted a bounded, context-matching value absent from its current list.
Server validation and confirmed inventory remain separate existing operations.

## Runnable synthetic example

Run from the repository root with Node.

```javascript
const {create} = require('./inventory/static/inventory/js/scanner-core.js');
const entries = [];
const context = {operation:'purchase',lineKey:'temporary-1',productId:'127',
  revision:1,serialized:true,expectedQuantity:2};
const scanner = create({readContext:()=>context,readEntries:()=>entries,
  onCandidate:c=>{entries.push(c.value);return true;}});
scanner.start();
scanner.ingest({value:'0000123456',source:'manual'}); // CANDIDATE_ACCEPTED
scanner.ingest({value:'0000123456',source:'manual'}); // DUPLICATE
scanner.ingest({value:'K86826532',source:'manual'});  // CANDIDATE_ACCEPTED
scanner.ingest({value:'HMS0BP5XH4C',source:'manual'}); // LIMIT_REACHED
context.revision++;
scanner.ingest({value:'OTHER',source:'manual'}); // STALE_CONTEXT
scanner.destroy();
```

## Security, complexity and rollback

Core accesses no network, DOM, cookies, storage, database, stock or financial data.
No timers or keyboard handlers. Platform-denial VM test verifies browser export
and creation without browser facilities. No production template includes or
runtime consumers reference the asset. Consumer callbacks remain trusted code
and retain responsibility for authorization, escaping and server validation.

Each scan checks O(n) bounded entries and O(length) strings, with constant retained
state. No array mutation or event history. Tests exercise 1 through 1,000 entries,
frozen snapshots and 1,000 repeated attempts without timing assertions. Actual
scanner devices, DOM rendering and concurrent operators remain unmeasured.

Rollback removes these three inactive files. No migrations, dependencies, data or
deployment operations are required.

## Phase 1B contract

Add a dedicated unnamed capture input and keyboard adapter using this core.
Explicit arm/pause, Enter terminator default, configurable Tab terminator with
normal Tab navigation otherwise, ignore composition and repeated keys, pause on
blur or hidden page and modal changes. Escape restores trigger focus. Never
intercept document-wide typing. Consume terminators only in capture mode to
prevent form submission. Preserve paste/manual workflows and labels, status
announcements and visible focus. Browser tests must prove no accidental submit,
USB/Bluetooth HID behavior, teardown and accessible keyboard navigation. No
production purchase activation belongs to Phase 1B. Browser stabilization remains
Phase 1D and purchasing integration Phase 2.

Conditional go for separately authorized Phase 1B, subject to the verification
results recorded below. Five pre-existing optional Edge errors remain deferred
and are described in 03-baseline.md. They were not rerun or changed here.

## Verification on 2026-12-21

Node 24.19.0 on Windows. Final runs had zero failures and zero skips.

|Command|Passed / discovered|Duration|
|---|---:|---:|
|node --test inventory/js_tests/scanner-core.test.cjs|14/14|92.2132 ms|
|node --test inventory/js_tests/*.cjs|24/24|169.7213 ms|

Earlier development runs also passed (focused 7, 9, 10 then 14 and combined 17, 19, 20 then 24).
The example above produced acceptance, duplicate, acceptance, limit and stale context in order.
A synthetic Node run averaging 100 last-entry duplicate checks at each of 1, 10, 50,
100, 200, 500 and 1,000 entries measured 0.009, 0.019, 0.025, 0.103, 0.066, 0.184
and 0.265 ms per check respectively before the final lifecycle generation guard.
These figures exclude real hardware and UI latency.

Standalone Compose project scanner1averify used internal networking and tmpfs
PostgreSQL 16 with Django 5.2.19. The initial serial run logged 105/105 in
172.382 s and 1,041/1,041 in 976.498 s with OK, but its interrupted wrapper
returned 1. The independent repeat below exited 0. System checks reported
zero issues and migration detection reported no changes.

```powershell
docker compose -p scanner1averify -f compose.packaging-test.yml up -d --wait db
docker compose -p scanner1averify -f compose.packaging-test.yml run --rm --no-deps -e PYTHONDONTWRITEBYTECODE=1 web sh -ec 'python -m django --version; python manage.py check; python manage.py makemigrations --check --dry-run; python manage.py test inventory.tests_serial_validation inventory.tests_purchase_contract inventory.tests_box_opening products --keepdb --parallel 4; python manage.py test --keepdb --parallel 4'
docker compose -p scanner1averify -f compose.packaging-test.yml down
```

Focused 105/105 passed in 108.527 s. Full suite 1,041/1,041 passed in 355.213 s.
Both had zero errors, failures and skips. The full count matches Phase 0.
The repeat ran alongside final JavaScript-only refinements. Node tests ran
after those edits. No templates or other static scripts reference this module.
The temporary database and network were removed.
