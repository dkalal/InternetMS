# Phase 1C • Offline barcode interpretation

22 December 2026, root feature/office-pos-product-refinements, 3fa928702226417bb0ce40e6410c99fd3f57a8de.
The opt-in path is HID → scanner-keyboard.js → scanner-interpreter.js → unchanged
scanner-core.js → synthetic consumer. No production includes, endpoints, network,
storage, logging, permissions, inventory or price mutations. The browser fixture
uses textContent. Core acceptance is local. Existing Django tenant validation,
receipt permission, transaction and uniqueness constraints remain authoritative.

## Contract

CommonJS require or browser JimsBarcodeInterpreter exports validGTIN(string),
interpret({value, source, format, context}) and bind({scanner, readContext}).
Interpret assumes explicit serial capture. Optional context.expectedIdentity
must be serial if supplied. Metadata never authorizes a scan. Candidate case is
preserved until core trim and uppercase. Results carry decision, classification,
reason and candidate (null for REJECT). Localize codes in the host.

```js
const session = JimsBarcodeInterpreter.bind({scanner:core, readContext});
const adapter = JimsKeyboardScanner.create({scanner:session, input, announce});
adapter.start();
```

Use the same readContext for core and wrapper. Drive lifecycle through adapter.
One pending candidate per instance blocks subsequent input with REVIEW_PENDING.
Use session.discard() to rescan. Explicit Confirm may resume after focus loss,
then call session.confirm() once. It consumes pending state even if insertion
fails. Confirmation rechecks operation, product, temporary line, revision,
serialization, deletion and supplied identifiers. Core rechecks current quantity,
duplicates and context. Increment revision on every product/line change even
when reverting. Discard on context switches. Pause preserves review for keyboard
navigation. Reset and destruction clear it. Dispose adapter then session. A
missing or throwing configured interpreter fails closed. An unwrapped core
retains Phase 1B behavior. No new global handlers or retained scan history.

## Decision order and examples

Bound raw text to 512 UTF-16 units in interpreted mode. Standalone keyboard still
uses 160. Reject controls except GS inside GS1, unpaired surrogates, document
markers, mixed fields and URLs. Retail metadata EAN_8, EAN_13, UPC_A and UPC_E
blocks automatic insertion even with invalid digits. UPC-E expansion unsupported.
Next parse explicit GS1, then anchored SN:, S/N:, SERIAL NO: or SERIAL NUMBER:
once. Reject nested labels, schemes and unsafe extracted content. SN000 and SN-
remain intact. Check explicit nonserial labels and formatted MAC, then exact
case-insensitive model, sku, partNumber and gtin context. Check all-zero values,
checksums, compact hex, AI-like and unknown 2D data before plain fallback.
CODE_128 and CODE_39 convey no serial guarantee. Unknown format follows text
policy. GS1 AI 21 also passes product, MAC and numeric ambiguity checks.

|Input|Metadata|Classification|Decision|Candidate|Reason|
|---|---|---|---|---|---|
|K86826532|Hikvision|PLAIN_SERIAL|Accept|K86826532|PLAIN_SERIAL_CANDIDATE|
|HMS0BP5XH4C|MikroTik|PLAIN_SERIAL|Accept|HMS0BP5XH4C|PLAIN_SERIAL_CANDIDATE|
|0000123456|none|PLAIN_SERIAL|Accept|0000123456|PLAIN_SERIAL_CANDIDATE|
|4752224007148|none|POSSIBLE_GTIN|Review|4752224007148|VALID_GTIN_CHECKSUM|
|6941264038580|none|POSSIBLE_GTIN|Review|6941264038580|VALID_GTIN_CHECKSUM|
|6941264038580|EAN_13|PRODUCT_BARCODE|Reject|—|RETAIL_FORMAT|
|38:32:7A:04:87:74|none|MAC_ADDRESS|Reject|—|MAC_NOT_SERIAL|
|38327A048774|none|AMBIGUOUS|Review|38327A048774|COMPACT_MAC|
|SN:K86826532|none|PREFIXED_SERIAL|Accept|K86826532|EXPLICIT_SERIAL|
|MODEL:RB5009UG+S+IN|none|MODEL_NUMBER|Reject|—|NON_SERIAL_LABEL|
|RB5009UG+S+IN|matching model|PRODUCT_BARCODE|Review|RB5009UG+S+IN|KNOWN_PRODUCT_ID|
|LOT:15753125|none|LOT_NUMBER|Reject|—|NON_SERIAL_LABEL|
|MATERIAL CODE:300512640|none|MATERIAL_CODE|Reject|—|NON_SERIAL_LABEL|
|P/N:1.0.01.23.13172.0010|Dahua|PART_NUMBER|Reject|—|NON_SERIAL_LABEL|
|S/N:DH-SYNTHETIC|synthetic|PREFIXED_SERIAL|Accept|DH-SYNTHETIC|EXPLICIT_SERIAL|
|(01)09506000134352(21)ABC123|none|GS1_SERIAL|Accept|ABC123|GS1_AI_21|
|(01)09506000134352|none|GS1_WITHOUT_SERIAL|Reject|—|NO_AI_21|
|https://example.com|none|URL|Reject|—|URL_OR_SCHEME|

Accept means ACCEPT_CANDIDATE, Review means REVIEW_REQUIRED. Unlabelled lot,
material or model values can resemble serials. Never infer brand from these
visually transcribed examples. No original symbol payload has been verified.

## Standards and limits

[GS1 General Specifications 26.0](https://ref.gs1.org/standards/genspecs/)
and [GS1 syntax dictionary](https://github.com/gs1/gs1-syntax-dictionary/blob/main/gs1-syntax-dictionary.txt)
inform this narrower application policy. For GTIN-8/12/13/14 validate strings
right to left, check digit weight 1 then alternating 3 and 1, sum divisible
by 10. This does not verify allocation, prefix registration or product ownership.
See [GS1 check digit calculation](https://ref.gs1.org/standards/genspecs/10.0.0/#page=410).

- Require [01](https://ref.gs1.org/ai/01) first, exactly 14 digits with checksum,
  excluding all zeros. Optional [17](https://ref.gs1.org/ai/17) is YYMMDD with
  month/day bounds, DD 00 allowed and two-digit leap-year approximation.
  [10](https://ref.gs1.org/ai/10) lot and [21](https://ref.gs1.org/ai/21)
  serial use 1–20 characters. Restrict both to ASCII letters, digits, dot,
  underscore, plus, slash and hyphen, a subset of GS1 X. Require 21 last.
  Four elements maximum, each once. Unknown, malformed and incomplete
  content rejects. Never apply lot or expiry to inventory.
- Accept parenthesized notation or element strings with ]C1, ]d2, GS1_128,
  GS1_DATA_MATRIX or actual ASCII GS (U+001D). See [DataMatrix guidance](https://www.gs1.org/sites/default/files/docs/barcodes/GS1_DataMatrix_Guideline.pdf).
  A non-final variable field needs a separator. Never search within lot data
  for 21. Without a separator, a final lot stays a lot. A legal-looking suffix
  inside a final variable serial cannot be distinguished from serial data.
  No separator substitutions, general Digital Link, full GS1 or arbitrary QR
  parsing. Reject unmarked 01 + 14 digits + supported AI structure. Review
  other AI-like strings without extraction. Final JIMS serial cap remains 160.

## Demo, verification and rollback

Run from the root. Use synthetic examples above, set product/model and quantity,
Start, scan with Enter, inspect classification and remaining count. Discard a
product code, confirm only an independently known numeric serial. Clear session
between products. For hardware record scanner mode, layout, suffix and AIM
setting. Compare known test symbols in a neutral editor, specifically checking
GS character 29, before trying USB and Bluetooth HID. A scanner may transform or
omit FNC1. Verify leading zeros, consecutive scans, duplicate, review, price
focus and submit counter. No physical hardware or camera was tested.

```powershell
.\.venv\Scripts\python.exe -B inventory/browser_scanner.py --demo --interpret
.\.venv\Scripts\python.exe -B inventory/browser_scanner.py --demo
```

|Command|Passed / found|Time|
|---|---:|---:|
|node --test inventory/js_tests/*.cjs before|35/35|219.9238 ms|
|node --test inventory/js_tests/scanner-core.test.cjs|14/14|124.5402 ms|
|node --test inventory/js_tests/scanner-keyboard.test.cjs|11/11|222.4991 ms|
|node --test inventory/js_tests/scanner-interpreter.test.cjs|11/11|126.7307 ms|
|node --test inventory/js_tests/*.cjs after|46/46|334.3925 ms|
|.\.venv\Scripts\python.exe -B inventory/browser_scanner.py before|5/5|4.142 s|
|.\.venv\Scripts\python.exe -B inventory/browser_scanner.py -v after|7/7|6.311 s|

Node 24.19.0. Intermediate interpreter 10/10 (208.2977 ms), Edge 7/7
(6.223 s). Mixed classifications with assertions for 1, 10, 100, 500 and
1,000 inputs took 0.329, 0.295, 0.553, 3.528 and 6.696 ms. Single synthetic
run, no hardware throughput or heap claims. Edge 159.0.4402.72 accepted
K86826532, HMS0BP5XH4C, HIK202600001 and 0001 in sequence with zero scanner
submits, then one intentional submit. Playwright insert_text preserved GS.
Separate confirmation test rejected stale and replayed confirmation and
accepted 6941264038580 explicitly followed by 0000123456.

Rollback removes only the new interpreter, tests and this file and reverses
the opt-in changes in scanner-keyboard.js and browser_scanner.py. Preserve
uncommitted Phase 1A/B files. No migration, data or deployment step.

## Phase 1D contract

Reproduce the five Phase 0 Edge errors separately. Inspect purchase import and
paste, product modal, computed hidden dialog styles, pointer interception,
stock adjustment combobox overlap, drawer stacking and focus return. Compare
Tailwind CDN available and unavailable. Verify fixes with original browser
tests, scanner regressions and PostgreSQL gates. Assess compatibility with
eaebede before office use. No 1D changes or office verification here.

## Django regression record

Django 5.2.19 on isolated PostgreSQL 16 tmpfs ran alongside the inactive
JavaScript changes. No system issues or migration drift. Focused 179/179
in 122.200 s and full 1,041/1,041 in 361.557 s, exit 0. All reported runs
had zero failures and skips. Box opening and transition tests cover the
available root workflows. Separate cable pieces worktrees were excluded.

```powershell
docker compose -p scanner1cdec22 -f compose.packaging-test.yml up -d --wait db
docker compose -p scanner1cdec22 -f compose.packaging-test.yml run --rm --no-deps -e PYTHONDONTWRITEBYTECODE=1 web sh -ec 'python -m django --version; python manage.py check; python manage.py makemigrations --check --dry-run; python manage.py test inventory.tests_serial_validation inventory.tests_purchase_contract inventory.tests_box_opening inventory.tests_box_opening_transition inventory.tests products --keepdb --parallel 4; python manage.py test --keepdb --parallel 4'
docker compose -p scanner1cdec22 -f compose.packaging-test.yml down
```

GO for separate Phase 1D browser investigation. Physical labels and office
deployment remain unverified.
