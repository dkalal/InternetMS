/* Dedicated keyboard-wedge input. The caller owns the core and the business data. */
(function (root) {
  'use strict';

  const owners = new WeakSet();
  const status = code => ({ok: false, code});

  function create({scanner, input, terminators = ['Enter'], announce} = {}) {
    const doc = input?.ownerDocument;
    const win = doc?.defaultView;
    function dedicated() {
      return input?.tagName === 'INPUT' && input.type === 'text' && !input.name &&
        input.hasAttribute('data-scanner-input') && !input.hasAttribute('maxlength');
    }
    if (!win || !dedicated() || input.value) throw new TypeError('Expected an empty dedicated text input');
    if (!['start','pause','reset','ingest','getState'].every(k => typeof scanner?.[k] === 'function')) {
      throw new TypeError('Expected a scanner core');
    }
    if (!Array.isArray(terminators) || !terminators.length ||
        !terminators.every(k => k === 'Enter' || k === 'Tab')) throw new TypeError('Invalid terminators');
    if (owners.has(input) || owners.has(scanner)) throw new Error('Scanner or input already bound');
    const keys = new Set(terminators);
    const transportLimit = scanner.rawLimit === 512 ? scanner.rawLimit : 160;
    const listeners = [];
    let active = false, destroyed = false, composing = false, busy = false;
    let trigger, lastEdit, announcing = false;

    function report(result) {
      if (announcing || destroyed) return result;
      announcing = true;
      try {
        const feedback = announce?.(result);
        if (feedback instanceof Promise) feedback.catch(() => {});
      } catch (_) { /* A feedback failure must never retry delivery. */ }
      finally { announcing = false; }
      return result;
    }

    function usable() {
      return dedicated() && input.isConnected && input.ownerDocument === doc &&
        !input.matches(':disabled') && !input.readOnly && !doc.hidden;
    }

    function stop(code, reset = false) {
      if (destroyed) return status('ADAPTER_DESTROYED');
      const discarded = dedicated() && !!input.value;
      if (discarded) input.value = '';
      composing = active = false;
      lastEdit = undefined;
      if (reset) scanner.reset();
      else if (scanner.getState() === 'ACTIVE') scanner.pause();
      return report({...status(code), discarded});
    }

    function ownsFocus() {
      return active && usable() && doc.activeElement === input && scanner.getState() === 'ACTIVE';
    }

    function start() {
      if (destroyed) return status('ADAPTER_DESTROYED');
      if (busy || announcing) return status('ADAPTER_BUSY');
      if (!usable()) return stop('INPUT_UNAVAILABLE');
      busy = true;
      try {
        if (active && !ownsFocus()) return stop('FOCUS_LOST');
        if (!active) {
          trigger = doc.activeElement === input ? null : doc.activeElement;
          input.value = '';
        }
        const result = scanner.start();
        if (destroyed) return status('ADAPTER_DESTROYED');
        if (!result.ok) {
          active = false;
          if (dedicated()) input.value = '';
          return report(result);
        }
        active = true;
        input.focus();
        if (!ownsFocus()) return stop('FOCUS_LOST');
        return report(result);
      } finally { busy = false; }
    }

    function complete() {
      if (destroyed) return status('ADAPTER_DESTROYED');
      if (busy || announcing || composing) return status('ADAPTER_BUSY');
      if (!active) return status('SCANNER_PAUSED');
      if (scanner.getState() === 'DESTROYED') return stop('SCANNER_DESTROYED');
      if (!ownsFocus()) return stop('FOCUS_LOST');
      return deliver(input.value);
    }

    function deliver(value) {
      if (!value) return status('EMPTY_INPUT');
      lastEdit = undefined;
      busy = true;
      input.value = '';
      try {
        const result = scanner.ingest({value, source: 'keyboard', format: null});
        if (scanner.getState() !== 'ACTIVE') active = false;
        return report(result);
      } finally { busy = false; }
    }

    function consume(event) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }

    function keydown(event) {
      if (!dedicated()) return;
      const enter = ['Enter', '\r', '\n', '\r\n'].includes(event.key);
      if (enter) consume(event); // Guard implicit submit even before start and after pause.
      if (!active || composing || event.isComposing || event.ctrlKey || event.altKey || event.metaKey) return;
      if (event.key === 'Escape') {
        consume(event);
        const previous = trigger;
        stop('SCANNER_PAUSED');
        if (doc.activeElement === input) previous?.focus();
        return;
      }
      if (!keys.has(enter ? 'Enter' : event.key) || event.shiftKey) return;
      if (!enter) {
        if (!input.value) return; // Empty Tab leaves capture.
        consume(event);
      }
      if (event.repeat) return;
      if (interrupted(event)) stop('INTERRUPTED_INPUT');
      else complete();
    }

    function interrupted(event) {
      return input.value && lastEdit !== undefined && event.timeStamp - lastEdit > 5000;
    }

    // Intercept raw data before single-line inputs can silently strip line breaks.
    function beforeInput(event) {
      if (!dedicated()) return;
      if (!active) { event.preventDefault(); return; }
      if (event.inputType === 'insertLineBreak' || event.inputType === 'insertParagraph') {
        consume(event);
        if (keys.has('Enter') && !event.isComposing) complete();
        return;
      }
      const paste = event.type === 'paste';
      const data = paste ? event.clipboardData?.getData('text/plain') : event.data;
      if (data && data.length > transportLimit + 2) {
        // Even after removing CRLF the core will reject this. Avoid a large DOM insert.
        consume(event);
        if (ownsFocus() && !busy && !composing && !announcing) deliver(data);
        else stop('REVIEW_REQUIRED');
        return;
      }
      // A quiet gap can invalidate an append, but never proves a scan is complete.
      if (interrupted(event) && data && !composing && input.selectionStart === input.selectionEnd) {
        consume(event);
        stop('INTERRUPTED_INPUT');
        return;
      }
      if (event.inputType === 'insertFromDrop' || (paste && data == null) ||
          (paste && input.value && input.selectionEnd - input.selectionStart !== input.value.length)) {
        consume(event);
        stop('REVIEW_REQUIRED');
        return;
      }
      if (!data || !/[\r\n]/.test(data)) return;
      consume(event);
      const match = !paste && keys.has('Enter') && /^([^\r\n]*)(?:\r\n?|\n)$/.exec(data);
      if (!match || composing || event.isComposing || !event.cancelable) {
        stop('REVIEW_REQUIRED');
        return;
      }
      input.setRangeText(match[1], input.selectionStart, input.selectionEnd, 'end');
      complete();
    }

    function listen(target, type, fn) {
      target.addEventListener(type, fn, true);
      listeners.push(() => target.removeEventListener(type, fn, true));
    }
    function lost() { if (active) stop('FOCUS_LOST'); }
    const observer = new win.MutationObserver(() => {
      if (active && !usable()) stop('INPUT_UNAVAILABLE');
    });
    observer.observe(input, {attributes: true, attributeFilter: ['disabled','readonly','type','name','maxlength','data-scanner-input']});
    observer.observe(doc, {childList: true, subtree: true});
    owners.add(input);
    owners.add(scanner);
    listen(input, 'keydown', keydown);
    listen(input, 'beforeinput', beforeInput);
    listen(input, 'paste', beforeInput);
    listen(input, 'input', event => {
      if (!dedicated()) return;
      lastEdit = input.value ? event.timeStamp : undefined;
      if (!active) input.value = '';
      else if (input.value.length > transportLimit) {
        // Reject the entire interrupted stream. Never accept its trailing characters.
        complete();
        if (active) { active = false; scanner.pause(); }
      }
    });
    listen(input, 'compositionstart', () => { composing = active; });
    listen(input, 'compositionend', () => { composing = false; });
    listen(input, 'blur', lost);
    listen(win, 'blur', event => { if (event.target === win) lost(); });
    listen(doc, 'visibilitychange', () => { if (doc.hidden) lost(); });

    function destroy() {
      if (destroyed) return;
      destroyed = true;
      scanner.discard?.();
      if (active) scanner.pause();
      active = composing = false;
      observer.disconnect();
      listeners.forEach(remove => remove());
      listeners.length = 0;
      if (dedicated()) input.value = '';
      if (doc.activeElement === input) input.blur();
      owners.delete(input);
      owners.delete(scanner);
      trigger = null;
    }

    return Object.freeze({start, resume: start, complete, destroy,
      pause: () => stop('SCANNER_PAUSED'), reset: () => stop('SCANNER_RESET', true)});
  }

  const api = Object.freeze({create});
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.JimsKeyboardScanner = api;
})(globalThis);
