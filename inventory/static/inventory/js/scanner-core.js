/* Synchronous candidate capture. Only the host owns the list of entries. */
(function (root) {
  'use strict';

  const commonJS = typeof module !== 'undefined' && module.exports;
  const validation = commonJS ? require('./serial-validation.js') : root.JimsSerialValidation;
  const sources = ['keyboard', 'camera', 'paired-phone', 'manual'];
  const unsafe = /[,\x00-\x1f\x7f-\x9f\u2028\u2029]|[\ud800-\udfff]/u;

  // The standalone browser build may load before the form controller.
  function normalize(raw) {
    return validation ? validation.parse(raw)[0] : raw.trim().toUpperCase();
  }

  function result(code, data) {
    return Object.freeze({
      ok: code === 'SCANNER_ACTIVE' || code === 'CANDIDATE_ACCEPTED',
      code, ...data
    });
  }

  function snapshot(context) {
    if (!context || typeof context !== 'object' || Array.isArray(context)) return result('INVALID_CONTEXT');
    const {operation, lineKey, productId, revision, serialized, deleted, expectedQuantity, unbounded} = context;
    const ids = [operation, lineKey, productId];
    if (deleted || !ids.every(id => typeof id === 'string' && id.length <= 160 && id.trim()) ||
        !Number.isSafeInteger(revision) || revision < 0) return result('INVALID_CONTEXT');
    if (serialized !== true) return result('NOT_SERIALIZED');
    const unlimited = operation === 'lookup' && unbounded === true;
    if (!unlimited && (!Number.isSafeInteger(expectedQuantity) || expectedQuantity < 0)) {
      return result('INVALID_QUANTITY');
    }
    return {key: JSON.stringify([...ids, revision]), limit: unlimited ? Infinity : expectedQuantity};
  }

  function candidateData(input) {
    if (!input || typeof input !== 'object' || Array.isArray(input)) return result('INVALID_TYPE');
    const {value: raw, source, format = null} = input;
    if (typeof raw !== 'string') return result('INVALID_TYPE');
    if (!sources.includes(source) || (format !== null &&
        (typeof format !== 'string' || format.length > 80 || unsafe.test(format)))) return result('INVALID_INPUT');
    if (raw.length > 160) return result('TOO_LONG');
    if (unsafe.test(raw)) return result('INVALID_INPUT');
    const value = normalize(raw);
    if (!value) return result('EMPTY_INPUT');
    if (value.length > 160) return result('TOO_LONG');
    if (/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(value)) return result('REVIEW_REQUIRED');
    return {value, source, format};
  }

  function checkEntries(entries, value, limit) {
    if (!Array.isArray(entries) || entries.length > 1000) return result('INVALID_INPUT');
    for (const entry of entries) {
      if (typeof entry !== 'string' || entry.length > 160 || unsafe.test(entry)) return result('INVALID_INPUT');
      if (normalize(entry) === value) return result('DUPLICATE');
    }
    if (entries.length >= limit || entries.length === 1000) return result('LIMIT_REACHED');
  }

  function create(host = {}) {
    let state = 'IDLE';
    let key = null;
    let busy = false;
    let generation = 0;

    function transition(next) {
      if (state === 'DESTROYED') return;
      generation++;
      state = next;
      if (next !== 'ACTIVE') key = null;
      if (next === 'DESTROYED') host = null;
    }

    // Serialize activation, reads, insertion and feedback, including nested calls.
    function run(action) {
      if (state === 'DESTROYED') return result('SCANNER_DESTROYED');
      if (busy) return result('CALLBACK_REJECTED');
      busy = true;
      try {
        let outcome;
        try { outcome = action(); }
        catch (_) { outcome = result('CALLBACK_ERROR'); }
        try {
          const feedback = host?.announce?.(outcome);
          if (feedback instanceof Promise) feedback.catch(() => {});
        } catch (_) { /* Feedback cannot reverse a completed insertion. */ }
        return outcome;
      } finally {
        busy = false;
      }
    }

    function read(activating) {
      const before = generation;
      let current;
      try { current = snapshot(host.readContext()); }
      catch (_) { current = result('INVALID_CONTEXT'); }
      if (generation !== before) return result(state === 'DESTROYED' ? 'SCANNER_DESTROYED' : 'STALE_CONTEXT');
      if (current.code || (state === 'ACTIVE' && current.key !== key)) {
        transition('PAUSED');
        return current.code ? current : result('STALE_CONTEXT');
      }
      if (activating) {
        key = current.key;
        transition('ACTIVE');
        return result('SCANNER_ACTIVE');
      }
      return current;
    }

    function capture(input) {
      if (state !== 'ACTIVE') return result(state === 'PAUSED' ? 'SCANNER_PAUSED' : 'SCANNER_INACTIVE');
      const current = read(false);
      if (current.code) return current;
      const candidate = candidateData(input);
      if (candidate.code) return candidate;
      const failure = checkEntries(host.readEntries(), candidate.value, current.limit);
      if (failure) return failure;

      // Reader callbacks can invalidate the line or end this instance.
      if (state !== 'ACTIVE') return result(state === 'DESTROYED' ? 'SCANNER_DESTROYED' : 'STALE_CONTEXT');
      const fresh = read(false);
      if (fresh.code) return fresh;
      if (fresh.limit !== current.limit) {
        transition('PAUSED');
        return result('STALE_CONTEXT');
      }
      const accepted = host.onCandidate(Object.freeze({...candidate, contextKey: key}));
      if (accepted instanceof Promise) accepted.catch(() => {});
      return accepted === true
        ? result('CANDIDATE_ACCEPTED', {value: candidate.value, source: candidate.source})
        : result('CALLBACK_REJECTED');
    }

    return Object.freeze({
      start: () => run(() => read(true)),
      ingest: input => run(() => capture(input)),
      getState: () => state,
      pause: () => transition('PAUSED'),
      reset: () => transition('IDLE'),
      destroy: () => transition('DESTROYED')
    });
  }

  const api = Object.freeze({create});
  if (commonJS) module.exports = api;
  else root.JimsScanner = api;
})(globalThis);
