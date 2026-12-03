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

test('collapsible section defaults and resume validation behave cleanly', () => {
  const SECTION_DEFAULTS = { packages: true, locks: false, log: false };
  const isValid = helper('isValidSectionsResume', { SECTION_DEFAULTS });
  assert.equal(isValid({ packages: false, locks: true, log: true }), true);
  assert.equal(isValid({ locks: true }), true);
  assert.equal(isValid(null), false);
  assert.equal(isValid([]), false);
  assert.equal(isValid({ locks: 'yes' }), false);

  const stored = new Map();
  const Resume = {
    get(scope, key, fallback, validate) {
      const val = stored.get(scope + ':' + key);
      if (val === undefined) return fallback;
      return validate(val) ? val : fallback;
    },
  };
  const load = helper('loadSectionsResume', { SECTION_DEFAULTS, Resume, isValidSectionsResume: isValid });

  assert.deepEqual(load('D:\\ws\\a'), { packages: true, locks: false, log: false });

  stored.set('D:\\ws\\a:sections', { locks: true });
  assert.deepEqual(load('D:\\ws\\a'), { packages: true, locks: true, log: false });

  stored.set('D:\\ws\\b:sections', { packages: 'bad' });
  assert.deepEqual(load('D:\\ws\\b'), { packages: true, locks: false, log: false });
});

test('applyCollapsibleSection updates aria-expanded, collapsed class and body visibility', () => {
  const toggleAttrs = new Map();
  const toggle = {
    getAttribute(name) { return toggleAttrs.get(name) ?? null; },
    setAttribute(name, val) { toggleAttrs.set(name, val); },
  };
  const bodyAttrs = new Set();
  const body = {
    toggleAttribute(name, on) { if (on) bodyAttrs.add(name); else bodyAttrs.delete(name); },
  };
  const cardClasses = new Set();
  const card = {
    classList: {
      toggle(name, on) { if (on) cardClasses.add(name); else cardClasses.delete(name); },
    },
  };
  const attr = helper('attr');
  const flag = helper('flag');
  const show = helper('show');
  const apply = helper('applyCollapsibleSection', {
    $: (sel) => sel === '.card-toggle' ? toggle : body,
    attr,
    flag,
    show,
  });

  apply(card, false);
  assert.equal(toggleAttrs.get('aria-expanded'), 'false');
  assert.equal(cardClasses.has('collapsed'), true);
  assert.equal(bodyAttrs.has('hidden'), true);

  apply(card, true);
  assert.equal(toggleAttrs.get('aria-expanded'), 'true');
  assert.equal(cardClasses.has('collapsed'), false);
  assert.equal(bodyAttrs.has('hidden'), false);
});

test('attachTimelineBrush allows starting a drag-zoom directly on the busy bar layer', () => {
  const makeTarget = () => {
    const handlers = new Map();
    return {
      addEventListener(type, fn) { handlers.set(type, fn); },
      dispatch(type, ev) { const fn = handlers.get(type); if (fn) fn(ev); },
      setPointerCapture() {},
      releasePointerCapture() {},
    };
  };
  const bg = makeTarget();
  const busy = makeTarget();
  const sel = { toggleAttribute() {}, setAttribute() {} };
  const label = { toggleAttribute() {}, setAttribute() {}, textContent: '' };
  const svg = {
    _brushBg: bg,
    _busy: busy,
    _brushSel: sel,
    _brushLabel: label,
    _geom: { W: 1000, H: 200, TOP: 32, plotLeft: 100, plotRight: 900, t0: 1000, t1: 9000 },
    getBoundingClientRect() { return { left: 0, width: 1000 }; },
    classList: { toggle() {} },
  };
  let applied = null;
  const attach = helper('attachTimelineBrush', {
    bus: { id: 'bus' },
    attr: () => {},
    text: () => {},
    fmtClock: String,
    flag: () => {},
    show: () => {},
    setTimelineScale: (b, scale, from, to) => { applied = { scale, from, to }; },
  });
  attach(svg);
  busy.dispatch('pointerdown', { button: 0, clientX: 300, pointerId: 1, preventDefault() {} });
  busy.dispatch('pointermove', { clientX: 500 });
  busy.dispatch('pointerup', { clientX: 500 });
  assert.deepEqual(applied, { scale: 'custom', from: 3000, to: 5000 });
});
