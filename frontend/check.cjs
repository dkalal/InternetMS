const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { readFileSync } = require('node:fs');

// Compile to stdout so a freshness check cannot overwrite local edits.
const built = execFileSync(process.execPath, [
  require.resolve('tailwindcss/lib/cli.js'),
  '-c', 'frontend/tailwind.config.cjs', '-i', 'frontend/input.css', '--minify',
], { encoding: 'utf8' });
const css = readFileSync('inventory/static/inventory/css/jims-tailwind.css', 'utf8');
assert.ok(css === built, 'Stale Tailwind CSS. Run npm run css:build and review the output.');
for (const selector of [
  '.hidden{display:none}', '.flex{display:flex}', '.overflow-hidden{',
  '.bg-emerald-50{', '.bg-amber-50{', '.text-rose-700{', '.bg-brand-600{',
  '.pointer-events-none{', '.disabled\\:cursor-not-allowed:disabled{',
  '.focus\\:ring-brand-600\\/30:focus{', '.lg\\:hidden{',
  'box-sizing:border-box', 'font-family:ui-sans-serif',
]) {
  assert.ok(css.includes(selector), 'Missing ' + selector);
}
const base = readFileSync('templates/base.html', 'utf8');
assert.doesNotMatch(base, /cdn\.tailwindcss\.com|tailwind-config\.js/);
assert.equal(base.split('inventory/css/jims-tailwind.css').length, 2);
assert.ok(base.indexOf('jims-tailwind.css') > base.indexOf('block extra_css'));
