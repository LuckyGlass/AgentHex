// Run with: node --test tests/test_timeline_ui.cjs
// Exercise the shipped helpers without requiring a browser dependency.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../agenthex/web/app.js'), 'utf8').replace(/\r\n/g, '\n');
function helper(name, bindings = {}) {
  const start = source.indexOf('  function ' + name + '(');
  const end = source.indexOf('\n  }\n', start);
  assert.ok(start >= 0 && end > start, 'Missing helper: ' + name);
  return new Function(...Object.keys(bindings), source.slice(start, end + 5) + '\nreturn ' + name)(
    ...Object.values(bindings));
}

test('SVG overlays hide and reappear through the hidden attribute', () => {
  const attrs = new Set();
  const svg = {
    toggleAttribute(name, on) { if (on) attrs.add(name); else attrs.delete(name); },
  };
  const show = helper('show');
  show(svg, false);
  assert.ok(attrs.has('hidden'));
  show(svg, true);
  assert.ok(!attrs.has('hidden'));
  show(svg, false);
  assert.ok(attrs.has('hidden'));
});

test('custom range drafts survive polls after focus moves and reset on an explicit action', () => {
  const from = { value: '' };
  const to = { value: '' };
  const document = { activeElement: null };
  const sync = helper('syncCustomInputs', {
    $: (selector) => selector === '#tl-from' ? from : to,
    toLocalInputValue: String,
    document,
  });
  const state = { tl: {} };
  sync(state, 1000, 2000);
  from.value = '1200';
  to.value = '1800';
  document.activeElement = to;
  sync(state, 1000, 2000);
  assert.equal(from.value, '1200');
  assert.equal(to.value, '1800');
  document.activeElement = null;
  sync(state, 1000, 2000);
  assert.equal(from.value, '1200');
  assert.equal(to.value, '1800');
  sync(state, 1000, 2000, true);
  assert.equal(from.value, '1000');
  assert.equal(to.value, '2000');
  sync(state, 3000, 4000);
  assert.equal(from.value, '3000');
  assert.equal(to.value, '4000');
});
