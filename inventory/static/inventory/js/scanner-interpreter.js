/* Offline, deliberately limited serial capture policy. No inventory authority. */
(function (root) {
  'use strict';

  const rawLimit = 512;
  const gs = '\x1d';
  const retail = new Map([['EAN_8',8], ['EAN_13',13], ['UPC_A',12], ['UPC_E',8]]);
  const labels = new Map([
    ['MODEL','MODEL_NUMBER'], ['MODEL NO','MODEL_NUMBER'], ['SKU','PRODUCT_BARCODE'],
    ['P/N','PART_NUMBER'], ['PART NUMBER','PART_NUMBER'], ['LOT','LOT_NUMBER'],
    ['LOT NUMBER','LOT_NUMBER'], ['BATCH','BATCH_NUMBER'], ['MATERIAL CODE','MATERIAL_CODE'],
    ['MAC','MAC_ADDRESS'], ['MAC ADDRESS','MAC_ADDRESS'], ['ETH MAC','MAC_ADDRESS'],
    ['EAN','PRODUCT_BARCODE'], ['GTIN','PRODUCT_BARCODE'], ['UPC','PRODUCT_BARCODE']
  ]);
  const reject = (classification, reason) => ({decision:'REJECT', classification, reason, candidate:null});
  const review = (classification, reason, candidate) => ({decision:'REVIEW_REQUIRED', classification, reason, candidate});
  const accept = (classification, reason, candidate) => ({decision:'ACCEPT_CANDIDATE', classification, reason, candidate});

  function validGTIN(value) {
    if (typeof value !== 'string' || ![8,12,13,14].includes(value.length) || !/^\d+$/.test(value)) return false;
    let sum = 0;
    for (let i = value.length - 1; i >= 0; i--) {
      sum += (value.charCodeAt(i) - 48) * ((value.length - i) % 2 ? 1 : 3);
    }
    return sum % 10 === 0;
  }

  function expiry(value) {
    if (!/^\d{6}$/.test(value)) return false;
    const month = Number(value.slice(2,4));
    const day = Number(value.slice(4));
    const february = Number(value.slice(0,2)) % 4 ? 28 : 29;
    return day <= [31,february,31,30,31,30,31,31,30,31,30,31][month-1];
  }

  // Consume from a known boundary only. Require 01 first and 21 last.
  function parseGS1(text, human) {
    const fields = new Map();
    const invalid = reject('UNSUPPORTED_GS1','INVALID_GS1');
    let pos = 0;
    while (pos < text.length) {
      if (fields.size >= 4) return invalid;
      if (human && (text[pos] !== '(' || text[pos+3] !== ')')) return invalid;
      const ai = text.slice(pos + Number(human), pos + Number(human) + 2);
      pos += human ? 4 : 2;
      if (fields.has(ai) || (!fields.size && ai !== '01') || fields.has('21')) return invalid;
      let data;
      if (ai === '01' || ai === '17') {
        const width = ai === '01' ? 14 : 6;
        data = text.slice(pos, pos + width);
        if (data.length !== width || (ai === '01' ? !validGTIN(data) || /^0+$/.test(data) : !expiry(data))) return invalid;
        pos += width;
      } else if (ai === '10' || ai === '21') {
        const end = text.indexOf(human ? '(' : gs, pos);
        data = text.slice(pos, end < 0 ? text.length : end);
        if (!/^[a-zA-Z0-9._+/-]{1,20}$/.test(data)) return invalid;
        pos = end < 0 ? text.length : end + Number(!human);
        if (end >= 0 && pos === text.length) return invalid;
      } else return invalid;
      fields.set(ai, data);
    }
    if (!fields.has('01')) return invalid;
    return fields.has('21') ? accept('GS1_SERIAL','GS1_AI_21',fields.get('21'))
      : reject('GS1_WITHOUT_SERIAL','NO_AI_21');
  }

  function classify(payload) {
    const {value, format = null, context = {}} = payload;
    if (typeof value !== 'string' || !context || typeof context !== 'object' ||
        (format !== null && (typeof format !== 'string' || format.length > 64))) return reject('INVALID','INVALID_INPUT');
    if (value.length > rawLimit) return reject('INVALID','RAW_TOO_LONG');
    if (/[\x00-\x1c\x1e-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]/u.test(value)) return reject('INVALID','CONTROL');
    const text = value.trim();
    const kind = (format || '').toUpperCase().replace(/-/g,'_')
      .replace(/^EAN(8|13)$/, 'EAN_$1').replace(/^UPC([AE])$/, 'UPC_$1');
    if (!text || (context.expectedIdentity && context.expectedIdentity !== 'serial')) return reject('INVALID','INVALID_INPUT');
    if (/[<>{}"|;=,\\]|^\[|^(?:WIFI:|BEGIN:VCARD|MECARD:)/i.test(text)) return reject('INVALID','STRUCTURED_DATA');
    if (/^(?:https?|javascript|data|file|mailto):/i.test(text)) return reject('URL','URL_OR_SCHEME');
    const aim = /^\](?:C1|d2)/.test(text);
    const human = text.startsWith('(');
    const structured = aim || human || text.includes(gs) || kind === 'GS1_128' || kind === 'GS1_DATA_MATRIX';
    if (retail.has(kind)) {
      return reject('PRODUCT_BARCODE', kind !== 'UPC_E' && text.length === retail.get(kind) && validGTIN(text)
        ? 'RETAIL_FORMAT' : 'INVALID_OR_UNSUPPORTED_RETAIL');
    }
    let candidate = text;
    let classification = 'PLAIN_SERIAL', reason = 'PLAIN_SERIAL_CANDIDATE';
    if (structured) {
      if (text !== value) return reject('UNSUPPORTED_GS1','INVALID_GS1');
      const parsed = parseGS1(aim ? text.slice(3) : text, human);
      if (!parsed.candidate) return parsed;
      ({candidate, classification, reason} = parsed);
    } else {
      if (/[\]()]/.test(text)) return reject('INVALID','UNSUPPORTED_STRUCTURE');
      const prefix = /^(?:S\/?N|SERIAL NO|SERIAL NUMBER) *: */i.exec(text);
      if (prefix) {
        candidate = text.slice(prefix[0].length);
        classification = 'PREFIXED_SERIAL';
        reason = 'EXPLICIT_SERIAL';
      }
    }
    if (!candidate || candidate.length > 160 || candidate.toUpperCase().length > 160) return reject('INVALID','SERIAL_LENGTH');
    const upper = candidate.toUpperCase();
    const colon = upper.indexOf(':');
    const label = colon < 0 ? null : labels.get(upper.slice(0,colon).trim());
    if (label) return reject(label,'NON_SERIAL_LABEL');
    if (/^(?:[0-9a-f]{2}([:-]))(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}$|^[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}$/i.test(candidate)) {
      return reject('MAC_ADDRESS','MAC_NOT_SERIAL');
    }
    if (/^(?:[a-z][a-z0-9+.-]*:|www\.)|\/\//i.test(candidate)) return reject('URL','URL_OR_SCHEME');
    if (colon >= 0 || candidate.includes('[')) return reject('INVALID','MULTIPLE_FIELDS');
    const known = [context.model,context.sku,context.partNumber,context.gtin];
    if (known.some(id => typeof id === 'string' && id.length <= rawLimit && id.trim().toUpperCase() === upper)) {
      return review('PRODUCT_BARCODE','KNOWN_PRODUCT_ID',candidate);
    }
    if (/^0+$/.test(candidate)) return review('AMBIGUOUS','ALL_ZERO',candidate);
    if (validGTIN(candidate)) return review('POSSIBLE_GTIN','VALID_GTIN_CHECKSUM',candidate);
    if (/^[0-9a-f]{12}$/i.test(candidate)) return review('AMBIGUOUS','COMPACT_MAC',candidate);
    if (classification !== 'GS1_SERIAL' && /^01\d{14}(?:10|17|21)/.test(candidate)) {
      return reject('UNSUPPORTED_GS1','MISSING_GS1_EVIDENCE');
    }
    if (classification === 'PLAIN_SERIAL' && /^(?:01\d{14}|21)/.test(candidate)) {
      return review('AMBIGUOUS','UNMARKED_AI',candidate);
    }
    if (classification === 'PLAIN_SERIAL' && ['QR_CODE','DATA_MATRIX'].includes(kind)) {
      return review('AMBIGUOUS','UNVERIFIED_2D',candidate);
    }
    return accept(classification,reason,candidate);
  }

  function interpret(payload) {
    try { return Object.freeze(classify(payload)); }
    catch (_) { return reject('INVALID','INVALID_INPUT'); }
  }

  // Pair this facade with exactly one core using the same readContext callback.
  function bind(options) {
    const {scanner, readContext} = options;
    const interpreter = Object.hasOwn(options, 'interpreter') ? options.interpreter : api;
    let pending = null, busy = false, closed = false, activeKey;
    const failure = code => ({ok:false, code});
    function guarded(action) {
      if (closed) return failure('SCANNER_DESTROYED');
      if (busy) return failure('SCANNER_BUSY');
      busy = true;
      try { return action(); }
      catch (_) { return failure('INTERPRETER_ERROR'); }
      finally { busy = false; }
    }
    function identity(c) {
      return c && JSON.stringify([c.operation,c.lineKey,c.productId,c.revision,c.serialized,c.deleted,
        c.model,c.sku,c.partNumber,c.gtin,c.expectedIdentity]);
    }
    function ingest(input) {
      return guarded(() => {
        if (pending) {
          if (pending.key !== identity(readContext())) pending.stale = true;
          return failure('REVIEW_PENDING');
        }
        if (scanner.getState() !== 'ACTIVE') return failure('SCANNER_INACTIVE');
        const context = readContext();
        const key = identity(context);
        if (key !== activeKey) {
          scanner.pause();
          return failure('STALE_CONTEXT');
        }
        const {value, source, format} = input;
        const result = interpreter.interpret({value,source,format,context});
        const info = {classification:result.classification, reason:result.reason};
        if (result.decision === 'REJECT') return {...failure('REJECT'), ...info};
        if (typeof result.candidate !== 'string') return failure('INTERPRETER_ERROR');
        const scan = {value:result.candidate, source, format};
        if (result.decision === 'REVIEW_REQUIRED') {
          pending = {key,scan};
          return {...failure('REVIEW_REQUIRED'), ...info, candidate:scan.value};
        }
        if (result.decision !== 'ACCEPT_CANDIDATE') return failure('INTERPRETER_ERROR');
        return {...info, ...scanner.ingest(scan)};
      });
    }
    function confirm() {
      return guarded(() => {
        const review = pending;
        pending = null;
        if (!review) return failure('NO_REVIEW');
        if (review.stale || identity(readContext()) !== review.key) return failure('STALE_CONTEXT');
        return scanner.ingest(review.scan);
      });
    }
    function discard() { pending = null; }
    return Object.freeze({
      ingest, confirm, discard, rawLimit,
      start: () => guarded(() => {
        const key = identity(readContext());
        if (pending && pending.key !== key) pending.stale = true;
        const result = scanner.start();
        if (result.ok) activeKey = key;
        return result;
      }),
      getState: () => closed ? 'DESTROYED' : scanner.getState(),
      pause: () => scanner.pause(),
      reset() { discard(); if (!closed) scanner.reset(); },
      destroy() { discard(); closed = true; scanner.pause(); }
    });
  }

  const api = Object.freeze({interpret,validGTIN,bind});
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.JimsBarcodeInterpreter = api;
})(globalThis);
