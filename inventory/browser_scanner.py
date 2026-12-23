"""Standalone Edge fixture. No Django setup, database, web server or production route."""
import sys
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

SCRIPTS = Path(__file__).parent / 'static' / 'inventory' / 'js'
HTML = """
<form>
<label>Product <input id="product"></label>
<label>Quantity <input id="qty" type="number" value="12"></label>
<label>Price <input id="price"></label>
<button type="button" id="start">Start / resume</button>
<label>Serial <input id="scan" data-scanner-input autocomplete="off" autocapitalize="off" spellcheck="false"></label>
<button type="button" id="stop">Stop</button>
<button type="button" id="finish">Complete</button>
<button type="submit" id="submit">Submit</button>
</form>
<p role="status" id="feedback">Idle</p>
<p>Submissions <output id="count">0</output></p>
<pre id="entries"></pre>
"""
SETUP = """
const el = id => document.getElementById(id);
const accepted = [];
let revision = 1;
document.querySelector('form').onsubmit = e => {
  e.preventDefault();
  el('count').value = Number(el('count').value) + 1;
};
const readContext = () => ({operation:'purchase', lineKey:'temp', productId:'127', revision,
  model:el('product').value, serialized:true, expectedQuantity:el('qty').valueAsNumber});
const core = JimsScanner.create({
  readContext,
  readEntries: () => accepted,
  onCandidate: ({value}) => {
    accepted.push(value);
    el('entries').textContent = accepted.join('\\n');
    return true;
  }
});
const scanner = el('review') ?
  JimsBarcodeInterpreter.bind({scanner:core, readContext}) : core;
function announce(r) {
  el('feedback').textContent = r.code + (r.discarded ? ' — partial discarded' : '');
  if (!el('review')) return;
  el('progress').textContent = accepted.length + ' accepted, ' +
    Math.max(0, el('qty').valueAsNumber - accepted.length) + ' remaining';
  if (r.classification) el('classification').textContent = r.classification + ' / ' + r.reason;
  if (r.code === 'REVIEW_REQUIRED' && r.candidate) {
    el('review').hidden = false;
    el('pending').textContent = 'Review as serial: ' + r.candidate;
  }
}
const adapter = JimsKeyboardScanner.create({scanner, input:el('scan'), terminators:window.suffixes, announce});
el('start').onclick = adapter.start;
el('stop').onclick = adapter.pause;
el('finish').onmousedown = e => e.preventDefault();
el('finish').onclick = adapter.complete;
if (el('review')) {
  el('product').oninput = () => revision++;
  el('qty').oninput = () => announce({code:'QUANTITY_CHANGED'});
  function dismiss() {
    el('review').hidden = true;
    el('pending').textContent = '';
    scanner.discard();
  }
  el('confirm').onclick = () => {
    const ready = adapter.resume();
    const result = ready.ok ? scanner.confirm() : ready;
    dismiss();
    announce(result);
  };
  el('discard').onclick = () => { dismiss(); adapter.resume(); };
  el('clear').onclick = () => {
    accepted.length = 0;
    revision++;
    el('entries').textContent = el('classification').textContent = '';
    dismiss();
    adapter.reset();
  };
  announce({code:'IDLE'});
}
"""

REVIEW = """
<p>Product field supplies the known model. Use synthetic data only.</p>
<p id="progress"></p><output id="classification"></output>
<section hidden id="review"><span role="status" id="pending"></span>
<button id="confirm">Confirm as serial</button>
<button id="discard">Discard and rescan</button></section>
<button id="clear">Clear test session</button>
"""


def fixture(browser, tab=False, interpret=False):
    page = browser.new_page()
    page.set_content(HTML + (REVIEW if interpret else ''))
    if interpret:
        page.add_script_tag(path=str(SCRIPTS / 'scanner-interpreter.js'))
    for script in ('scanner-core.js', 'scanner-keyboard.js'):
        page.add_script_tag(path=str(SCRIPTS / script))
    page.evaluate('keys => window.suffixes = keys', ['Enter', 'Tab'] if tab else ['Enter'])
    page.add_script_tag(content=SETUP)
    return page


class KeyboardChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='msedge')
        print('Edge', cls.browser.version)
        cls.addClassCleanup(cls.pw.stop)
        cls.addClassCleanup(cls.browser.close)

    def open_fixture(self, tab=False, interpret=False):
        p = fixture(self.browser, tab, interpret)
        self.addCleanup(p.close)
        return p

    def test_interpreted_stream(self):
        p = self.open_fixture(interpret=True)
        p.click('#start')

        def scan(value, code):
            p.keyboard.type(value)
            p.keyboard.press('Enter')
            self.assertEqual(p.inner_text('#feedback'), code)
            self.assertEqual(p.inner_text('#count'), '0')

        scan('K86826532', 'CANDIDATE_ACCEPTED')
        scan('4752224007148', 'REVIEW_REQUIRED')
        scan('BLOCKED', 'REVIEW_PENDING')
        self.assertEqual(p.evaluate('accepted'), ['K86826532'])
        p.click('#discard')
        scan('HMS0BP5XH4C', 'CANDIDATE_ACCEPTED')
        scan('38:32:7A:04:87:74', 'REJECT')
        scan('(01)09506000134352(21)HIK202600001', 'CANDIDATE_ACCEPTED')
        scan('(01)09506000134352(21)HIK202600001', 'DUPLICATE')
        scan('https://example.com', 'REJECT')
        scan('<img src=x onerror=alert(1)>', 'REJECT')
        self.assertEqual(p.url, 'about:blank')
        self.assertEqual(p.locator('img').count(), 0)
        p.keyboard.insert_text('010950600013435210LOT\x1d210001')
        self.assertIn('\x1d', p.input_value('#scan'))
        p.keyboard.press('Enter')
        self.assertEqual(p.evaluate('accepted'), ['K86826532','HMS0BP5XH4C','HIK202600001','0001'])
        self.assertEqual(p.inner_text('#count'), '0')
        p.click('#submit')
        self.assertEqual(p.inner_text('#count'), '1')

    def test_interpreted_review(self):
        p = self.open_fixture(interpret=True)
        p.click('#start')
        p.keyboard.type('4752224007148')
        p.keyboard.press('Enter')
        p.fill('#product', 'RB5009UG+S+IN')
        p.click('#confirm')
        self.assertEqual(p.inner_text('#feedback'), 'STALE_CONTEXT')
        self.assertEqual(p.evaluate('accepted'), [])
        p.keyboard.type('6941264038580')
        p.keyboard.press('Enter')
        p.click('#confirm')
        self.assertEqual(p.evaluate('scanner.confirm().code'), 'NO_REVIEW')
        p.keyboard.type('0000123456')
        p.keyboard.press('Enter')
        self.assertEqual(p.evaluate('accepted'), ['6941264038580','0000123456'])
        self.assertEqual(p.inner_text('#count'), '0')
        p.click('#clear')
        self.assertEqual(p.evaluate('accepted'), [])

    def test_native_submission_and_continuous_capture(self):
        p = self.open_fixture()
        p.click('#scan')
        p.keyboard.press('Enter')
        p.click('#start')
        values = ['0000123456', 'K86826532', 'HMS0BP5XH4C'] + [f'TEST-{i:05}' for i in range(7)]
        for value in values:
            p.keyboard.type(value)
            p.keyboard.press('Enter')
            self.assertTrue(p.evaluate("document.activeElement.id === 'scan'"))
        self.assertEqual(p.evaluate('accepted'), values)
        p.keyboard.type(values[0])
        p.keyboard.press('Enter')
        self.assertEqual(p.inner_text('#feedback'), 'DUPLICATE')
        p.keyboard.press('Enter')
        p.evaluate("el('qty').value = 10")
        p.keyboard.type('OVER')
        p.keyboard.press('Enter')
        self.assertEqual(p.inner_text('#feedback'), 'LIMIT_REACHED')
        p.evaluate('revision++')
        p.keyboard.type('OLD')
        p.keyboard.press('Enter')
        self.assertEqual(p.inner_text('#feedback'), 'STALE_CONTEXT')
        p.keyboard.press('Enter')
        self.assertEqual(p.evaluate('accepted'), values)
        self.assertEqual(p.inner_text('#count'), '0')
        p.evaluate('adapter.destroy()')
        p.fill('#scan', 'AFTER')
        p.press('#scan', 'Enter')
        self.assertEqual(p.inner_text('#count'), '1')
        self.assertEqual(p.evaluate('accepted'), values)
        p.click('#submit')
        self.assertEqual(p.inner_text('#count'), '2')

    def test_navigation_focus_and_manual(self):
        p = self.open_fixture()
        p.click('#start')
        p.keyboard.type('PART')
        p.click('#price')
        self.assertIn('FOCUS_LOST', p.inner_text('#feedback'))
        self.assertEqual(p.input_value('#scan'), '')
        p.keyboard.type('123')
        self.assertEqual(p.input_value('#price'), '123')
        p.keyboard.press('Enter')
        self.assertEqual(p.inner_text('#count'), '1')
        p.click('#scan')
        p.keyboard.type('INACTIVE')
        p.keyboard.press('Enter')
        self.assertEqual(p.evaluate('accepted'), [])
        p.click('#start')
        p.keyboard.type('ABC/12345')
        p.click('#finish')
        self.assertEqual(p.evaluate('accepted'), ['ABC/12345'])
        p.keyboard.press('Tab')
        self.assertEqual(p.evaluate('document.activeElement.id'), 'stop')
        p.click('#start')
        p.keyboard.press('Escape')
        self.assertEqual(p.evaluate('document.activeElement.id'), 'start')
        self.assertEqual(p.inner_text('#count'), '1')

    def test_tab_and_clipboard(self):
        p = self.open_fixture(True)
        p.click('#start')
        p.keyboard.type('ONE')
        p.keyboard.press('Tab')
        self.assertEqual(p.evaluate('accepted'), ['ONE'])
        p.keyboard.press('Tab')
        self.assertEqual(p.evaluate('document.activeElement.id'), 'stop')
        p.click('#start')
        p.keyboard.type('PART')
        p.keyboard.press('Shift+Tab')
        self.assertEqual(p.evaluate('document.activeElement.id'), 'start')
        p.click('#start')
        # Synthetic clipboard data avoids changing the operator's clipboard.
        cancelled = p.evaluate("""() => {
          const data = new DataTransfer();
          data.setData('text/plain', 'BAD\\nJOIN');
          return !el('scan').dispatchEvent(new ClipboardEvent('paste',
            {clipboardData:data, bubbles:true, cancelable:true}));
        }""")
        self.assertTrue(cancelled)
        p.wait_for_function("el('feedback').textContent.startsWith('REVIEW_REQUIRED')")
        p.keyboard.press('Enter')
        self.assertEqual(p.evaluate('accepted'), ['ONE'])
        self.assertEqual(p.inner_text('#count'), '0')

    def test_interrupted_stream_and_modal(self):
        p = self.open_fixture()
        p.click('#start')
        p.keyboard.type('X' * 165)
        p.keyboard.press('Enter')
        self.assertEqual(p.inner_text('#feedback'), 'TOO_LONG')
        self.assertEqual(p.input_value('#scan'), '')
        p.click('#start')
        p.keyboard.type('PART')
        p.evaluate("""() => {
          const dialog = document.createElement('dialog');
          document.body.append(dialog);
          dialog.showModal();
        }""")
        self.assertEqual(p.evaluate('scanner.getState()'), 'PAUSED')
        self.assertEqual(p.input_value('#scan'), '')
        p.keyboard.press('Escape')
        p.click('#start')
        p.keyboard.type('NEW')
        p.keyboard.press('Enter')
        self.assertEqual(p.evaluate('accepted'), ['NEW'])
        self.assertEqual(p.inner_text('#count'), '0')

    def test_invalidated_input(self):
        p = self.open_fixture()
        for action in ['readOnly = true', 'disabled = true', 'remove()']:
            p.click('#start')
            p.keyboard.type('PART')
            p.evaluate("el('scan')." + action)
            p.wait_for_function("scanner.getState() === 'PAUSED'")
            if action != 'remove()':
                p.evaluate("el('scan').readOnly = el('scan').disabled = false")
                self.assertEqual(p.input_value('#scan'), '')
        self.assertEqual(p.evaluate('accepted'), [])


if __name__ == '__main__':
    if '--demo' in sys.argv:
        with sync_playwright() as playwright:
            edge = playwright.chromium.launch(channel='msedge', headless=False)
            page = fixture(edge, '--tab' in sys.argv, '--interpret' in sys.argv)
            page.wait_for_event('close', timeout=0)
    else:
        unittest.main()
