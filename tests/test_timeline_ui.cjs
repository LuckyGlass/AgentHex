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

test('busyBarSegments splits active busy into solid elapsed and dashed planned segments', () => {
  const busyBarSegments = helper('busyBarSegments');
  const activeSpan = { id: 1, role: 'coder', start: 1000, until: 4000, end: null };
  const seg = busyBarSegments(activeSpan, 2500, 0, 5000);
  assert.deepEqual(seg, {
    solid: { from: 1000, to: 2500 },
    planned: { from: 2500, to: 4000 },
    active: true,
  });

  // Once ended early, only the solid segment up to `end` is drawn.
  const endedSpan = { id: 2, role: 'coder', start: 1000, until: 4000, end: 2200 };
  const endedSeg = busyBarSegments(endedSpan, 3000, 0, 5000);
  assert.deepEqual(endedSeg, {
    solid: { from: 1000, to: 2200 },
    planned: null,
    active: false,
  });

  // Outside the visible window returns null.
  assert.equal(busyBarSegments(endedSpan, 3000, 2500, 5000), null);
});

test('timelineBounds reserves right-side headroom for active busy without changing preset span', () => {
  const MINUTE = 60_000;
  const HOUR = 60 * MINUTE;
  const TIMELINE_SPANS = { '24h': 24 * HOUR, '1h': HOUR, '5m': 5 * MINUTE };
  const timelineBounds = helper('timelineBounds', { MINUTE, HOUR, TIMELINE_SPANS });
  const now = 10_000_000;
  const S = { tl: { scale: '1h', from: null, to: null } };

  // Without active busy, preset window ends at `now`.
  const plain = timelineBounds(S, [], now, []);
  assert.equal(plain.t1, now);
  assert.equal(plain.t1 - plain.t0, HOUR);

  // With an active busy ending 10m from now (<= 30% of 1h), window shifts right by 10m.
  const withShort = timelineBounds(S, [], now, [
    { start: now - 5 * MINUTE, until: now + 10 * MINUTE, end: null },
  ]);
  assert.equal(withShort.t1, now + 10 * MINUTE);
  assert.equal(withShort.t1 - withShort.t0, HOUR);

  // With an active busy ending 30m from now (> 30% of 1h), headroom is capped at 30% (18m).
  const withLong = timelineBounds(S, [], now, [
    { start: now - 5 * MINUTE, until: now + 30 * MINUTE, end: null },
  ]);
  assert.equal(withLong.t1, now + Math.round(HOUR * 0.3));
  assert.equal(withLong.t1 - withLong.t0, HOUR);
});
