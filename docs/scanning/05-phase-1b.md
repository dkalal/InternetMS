# Phase 1B • Keyboard scanner adapter

The inactive adapter in inventory/static/inventory/js/scanner-keyboard.js transports
ordinary USB or Bluetooth keyboard input to the existing scanner-core.js.
inventory/js_tests/scanner-keyboard.test.cjs tests the adapter and inventory/browser_scanner.py
contains an isolated Playwright fixture. This document is the fourth addition.
There is no production include, route, hardware API, storage or network dependency.

## Local trial

From the repository root with the existing Playwright environment and Edge, run

```powershell
.\.venv\Scripts\python.exe -B inventory/browser_scanner.py --demo
```

Append --tab for Enter plus Tab. Set Quantity before clicking Start / resume.
Use synthetic labels only. The page is in memory. Complete uses the current
focused value. Stop discards the temporary input. Close the window to exit.
The form records native submit events and prevents navigation. No Django server
or database is involved.

Minimal host example after loading the two scripts in order

```html
<button id="start" type="button">Start / resume</button>
<label>Serial <input data-scanner-input type="text" autocomplete="off"
  autocapitalize="off" spellcheck="false"></label>
<button id="stop" type="button">Stop</button>
<output role="status"></output>
<script>
const entries = [];
const scanner = JimsScanner.create({
  readContext: () => ({operation:'purchase', lineKey:'demo', productId:'127',
    revision:1, serialized:true, expectedQuantity:10}),
  readEntries: () => entries,
  onCandidate: ({value}) => { entries.push(value); return true; }
});
const keyboard = JimsKeyboardScanner.create({
  scanner, input:document.querySelector('[data-scanner-input]'),
  announce: result => document.querySelector('output').textContent = result.code
});
document.querySelector('#start').onclick = keyboard.start;
document.querySelector('#stop').onclick = keyboard.pause;
</script>
```

## Binding and lifecycle

Supply one initially empty, explicitly marked, unnamed text input per core. No
maxlength, number, password or business field. Provide a visible label, focus
ring, Start and Stop controls and polite live status. The adapter leaves these
attributes to the host. Creation rejects unsafe configuration or duplicate
ownership. It attaches local guards immediately to prevent even inactive Enter
from submitting. No capture until start() or resume() validates the core and
focuses the element. Repeated start preserves the current buffer when active.
Only drive the bound core through this adapter. The consumer owns synchronous
insertion and current entries. Use one feedback channel to avoid double speech.

pause() clears partial text and pauses. reset() also resets the core to IDLE.
destroy() disconnects observation, removes listeners, blurs and releases the
binding, leaving the external core reusable. Remove or disable the dedicated
input when destroying its panel because normal native Enter resumes immediately.
Use independent cores for separate lines. Increment revision and pause before
changing context. The core rechecks identity at ingestion. No server validation,
quantity changes, posting or pricing operations occur here.

## Input and recovery

- terminators defaults to ['Enter']. ['Tab'] and ['Enter','Tab'] are supported.
  Enter stays guarded even in Tab-only mode. Only keydown completes keyboard
  suffixes. Numpad Enter works when reported as Enter. Raw CR/LF/CRLF suffixes
  arriving via beforeinput are consumed before text-input sanitization.
  Empty repeated suffixes cannot redeliver. Tab with text completes only when
  configured. Empty Tab, Shift+Tab and default Tab navigate. Escape pauses and
  returns focus to the trigger if available. Preserve native editing, clipboard
  shortcuts and composition. Parent capture-phase handlers must exclude this
  input because they run before its guard.
- complete() handles suffix-free devices while input owns focus. Keep pointer
  focus on the field using mousedown.preventDefault on the Complete button.
  Keyboard users can use Enter. Single paste is manual input. Multi-line paste,
  ambiguous partial appends from clipboard and drops require review. Commas
  reach core rejection. Do not use this input for bulk import.
- A completed candidate is sent once as {value, source:'keyboard', format:null}.
  The temporary value clears before delivery. Core feedback includes DUPLICATE,
  LIMIT_REACHED on the next distinct excess scan, STALE_CONTEXT, INVALID_QUANTITY,
  TOO_LONG, REVIEW_REQUIRED and callback errors. Local acceptance means only
  that the consumer accepted the candidate. Preserve entries, show the reason
  and invite correction or rescanning. Display progress from consumer state.
  Leave focus alone after acceptance. Overlength typing pauses so the trailing
  characters cannot become a second serial. Never truncate to 160.
- Translate codes to visible text and live announcements. FOCUS_LOST,
  INPUT_UNAVAILABLE, SCANNER_PAUSED, SCANNER_RESET and INTERRUPTED_INPUT indicate
  recovery actions. A discarded flag reports partial loss on stop. After blur,
  hidden page, window blur, modal focus transfer, removal, disable or read-only,
  check the line, explicitly resume and rescan from the beginning. Pause from
  the host before showing an overlay that does not move focus.
- No timers. As an additional safeguard, a gap over five seconds after editing
  invalidates a following ordinary append or keyboard suffix. Manual completion
  is explicit. HID cannot tell a scanner from a typist, detect disconnects or
  distinguish two adjacent fragments with no observable boundary. Pause/reset
  on known interruption. A scanner can type into another focused field or app.
  Use a single Enter suffix and verify focus before pulling the trigger.

## Hardware qualification pending

1. USB: connect in keyboard HID mode and match the OS keyboard layout. Configure
   Enter. Check 0000123456, ABC/12345 and TEST-00001 in a neutral editor first.
2. Bluetooth: pair in keyboard mode, confirm layout and suffix, repeat the editor
   check. In the demo verify repeated capture. Interrupt the connection during
   a partial scan, pause, reconnect, explicitly resume and rescan the whole label.
3. For both devices run a single and ten continuous scans. Try duplicate, numeric,
   alphanumeric, leading zeros, incorrect product barcode, quantity overflow,
   repeated suffix, price focus, Escape, Stop, partial reset and resume. Confirm
   zero accidental submissions and compare captured text to verified payloads.
   Product codes can pass as plain text until classification is implemented.
   Record model, firmware, layout, browser and suffix. No physical device was tested.

## Cost and rollback

Each binding uses fixed listeners and one observer checking input attributes and
document child-list changes for removal. It does no whole-page traversal and
retains no candidate history. Core duplicate checking scales with entries.
The Node workload reached 10, 50, 100, 200, 500 and 1,000 deliveries with constant
listener counts, then rejected 100 repeats. These are synthetic checks.
Rollback removes these four additions and leaves Phase 1A intact.

## Phase 1C contract

Before host insertion add conservative interpretation with tests for EAN/GTIN
checksums, GS1 AI 21 with variable field separators and AI 01 product context,
MAC patterns, URL rejection, ambiguous numeric labels and manufacturer-specific
exceptions supported by verified samples. Preserve original text for review,
zeros, punctuation and existing core normalization. Use the same interpretation
for camera decoder output later. The transcribed labels are transport examples
only. No manufacturer payload, product ownership or inventory availability is
established by a scan.

## Verification • 22 December 2026

Root feature/office-pos-product-refinements at 3fa928702226417bb0ce40e6410c99fd3f57a8de.
Node 24.19.0 final runs, all passed with zero skips.

|Command|Passed / found|Duration|
|---|---:|---:|
|node --test inventory/js_tests/scanner-core.test.cjs before|14/14|100.2357 ms|
|node --test inventory/js_tests/scanner-core.test.cjs after|14/14|104.265 ms|
|node --test inventory/js_tests/scanner-keyboard.test.cjs|11/11|237.4518 ms|
|node --test inventory/js_tests/*.cjs|35/35|253.2637 ms|
|.\.venv\Scripts\python.exe -B inventory/browser_scanner.py -v|5/5|3.647 s|

Edge 159.0.4402.72 headless Playwright keyboard emulation. Ten accepted, zero
submits including duplicate, limit, empty Enter and stale revision. Native
price Enter worked. After destruction native Enter and explicit Submit each
incremented the counter. Modal interruption, removal, disabled/read-only,
Tab exits, manual completion, Escape and oversize recovery passed. Clipboard
used a cancellable synthetic ClipboardEvent with DataTransfer in Edge, leaving
the real OS clipboard untouched. Playwright-managed Chromium, Firefox and
WebKit executables were absent. Five unrelated Phase 0 Edge errors remain
deferred to 1D. No claims about the eaebede office worktrees.

Django 5.2.19, isolated PostgreSQL 16 tmpfs, four workers. Backend checks ran
alongside the inactive JS implementation. No system issues or migration drift.
Focused 176/176 passed in 117.185 s and full 1,041/1,041 passed in 359.124 s
with zero failures, errors or skips. Exit 0. Removed temporary project.

```powershell
docker compose -p scanner1bdec22 -f compose.packaging-test.yml up -d --wait db
docker compose -p scanner1bdec22 -f compose.packaging-test.yml run --rm --no-deps -e PYTHONDONTWRITEBYTECODE=1 web sh -ec 'python -m django --version; python manage.py check; python manage.py makemigrations --check --dry-run; python manage.py test inventory.tests_serial_validation inventory.tests_purchase_contract inventory.tests_box_opening inventory.tests products --keepdb --parallel 4; python manage.py test --keepdb --parallel 4'
docker compose -p scanner1bdec22 -f compose.packaging-test.yml down
```
