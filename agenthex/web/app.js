/*
 * AgentHex pages: the control panel above every bus, and the panel of one bus.
 *
 * How the page is kept safe and calm:
 *
 * - Everything that comes from a bus is put on the page as text (text nodes, `textContent`,
 *   option values), never as markup. A body is text that an agent wrote.
 * - The page asks AgentHex, on its own origin and nobody else, every 1.5 s while the tab is
 *   visible. One request is in flight at a time and is given up after a timeout, so that a slow
 *   answer never piles up on the next one.
 * - The page is updated in place. There is one node per message, member, setting and deadline,
 *   kept for as long as it has the same key, and a value is written again only when it changed:
 *   a refresh does not rebuild what the owner is reading, and nothing flickers.
 */

"use strict";

(() => {
  // ===== what is fixed =====

  const I18n = window.AgentHexI18n;
  const t = I18n.t;

  const PERIOD_MS = 1500;            // the poll, while the tab is visible
  const TIMEOUT_MS = 10000;          // an answer that takes longer is given up on
  const COMMAND_TIMEOUT_MS = 30000;
  const LOG_LIMIT = 200;             // the messages shown until the owner asks for more
  const FILTER_PAUSE_MS = 120;      // the search is applied this long after the last keystroke
  const TOKEN_HEADER = "X-AgentHex-Token";
  const SVG_NS = "http://www.w3.org/2000/svg";
  const SYSTEM = "System";
  const MINUTE = 60000;
  const HOUR = 60 * MINUTE;
  const DAY = 24 * HOUR;
  // The platform puts the token of this page here before it is served (I14).
  const TOKEN = (document.querySelector('meta[name="agenthex-token"]') || {}).content || "";

  const KNOWN_KINDS = ["question", "report", "join-request", "end-proposal", "probe", "warning", "notice", "offer"];
  const STATES = ["open", "closing", "closed", "present", "unreachable", "busy", "offered", "taken", "delivered"];
  const DURATION_KEYS = ["ask_hold", "vote_due", "vote_hard_due", "offer_due", "offer_hard_due", "delivery_hard_due", "busy_max"];
  const METRICS_PERIOD_MS = 10000;

  const TICK_STEPS = [1000, 2000, 5000, 10000, 15000, 30000, MINUTE, 2 * MINUTE, 5 * MINUTE, 10 * MINUTE,
    15 * MINUTE, 30 * MINUTE, HOUR, 2 * HOUR, 3 * HOUR, 6 * HOUR, 12 * HOUR, DAY, 2 * DAY, 7 * DAY];

  const TIMELINE_SCALES = ["all", "24h", "1h", "5m", "custom"];
  const DEFAULT_TIMELINE_SCALE = "1h";
  const TIMELINE_SPANS = { "24h": DAY, "1h": HOUR, "5m": 5 * MINUTE };
  // A live window shows this share of its width to the right of `now`, where the dashed part
  // of an active busy is drawn, but never more of the future than the second figure (D82, I91).
  const TIMELINE_FUTURE_SHARE = 0.15;
  const TIMELINE_FUTURE_MAX = HOUR;
  const SECTION_DEFAULTS = { packages: true, locks: false, log: false };

  const ABSOLUTE_PATH = /^(?:[A-Za-z]:[\\/]|\\\\|\/)/;

  // ===== general panel resume (D75, I86) =====
  // Persists owner view preferences in browser localStorage under a single versioned JSON envelope:
  //   { version: 1, global: { ... }, buses: { "<workspace>": { ... } } }
  // Future features can store global or per-bus preferences through Resume.get / Resume.set / Resume.clear.

  const RESUME_KEY = "agenthex.resume.v1";
  const RESUME_VERSION = 1;

  const Resume = (() => {
    function empty() {
      return { version: RESUME_VERSION, global: {}, buses: {} };
    }
    function readStore() {
      try {
        const raw = window.localStorage.getItem(RESUME_KEY);
        if (!raw) return empty();
        const parsed = JSON.parse(raw);
        if (parsed === null || typeof parsed !== "object" || parsed.version !== RESUME_VERSION) return empty();
        const global = parsed.global !== null && typeof parsed.global === "object" && !Array.isArray(parsed.global)
          ? parsed.global : {};
        const buses = parsed.buses !== null && typeof parsed.buses === "object" && !Array.isArray(parsed.buses)
          ? parsed.buses : {};
        return { version: RESUME_VERSION, global, buses };
      } catch {
        return empty();
      }
    }
    function writeStore(data) {
      try {
        window.localStorage.setItem(RESUME_KEY, JSON.stringify(data));
      } catch {
        // Storage may be unavailable in private browsing or restricted contexts.
      }
    }
    function bucketOf(data, scope, create) {
      if (scope === "global" || scope === null || scope === undefined) return data.global;
      const key = String(scope);
      let bucket = data.buses[key];
      if (bucket === null || typeof bucket !== "object" || Array.isArray(bucket)) {
        if (!create) return null;
        bucket = data.buses[key] = {};
      }
      return bucket;
    }
    return {
      get(scope, key, fallback, validate) {
        const bucket = bucketOf(readStore(), scope, false);
        if (bucket === null || !(key in bucket)) return fallback;
        const value = bucket[key];
        if (typeof validate === "function" && !validate(value)) return fallback;
        return value;
      },
      set(scope, key, value) {
        const data = readStore();
        const bucket = bucketOf(data, scope, true);
        bucket[key] = value;
        writeStore(data);
      },
      clear(scope, key) {
        const data = readStore();
        const bucket = bucketOf(data, scope, false);
        if (bucket === null || !(key in bucket)) return;
        delete bucket[key];
        writeStore(data);
      },
    };
  })();
  window.AgentHexResume = Resume;

  // ===== small helpers =====

  const $ = (selector, root = document) => root.querySelector(selector);

  function el(tag, className, value) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined && value !== null) node.textContent = String(value);
    return node;
  }

  function svgEl(tag, className) {
    const node = document.createElementNS(SVG_NS, tag);
    if (className) node.setAttribute("class", className);
    return node;
  }

  /** Make `value` the only text of `node`, and touch the page only when it changed. `node` holds
   * that one text node and nothing else. */
  function text(node, value) {
    const wanted = value === undefined || value === null ? "" : String(value);
    const only = node.firstChild;
    if (only !== null && only.nodeType === 3 && only.nextSibling === null) {
      if (only.data !== wanted) only.data = wanted;
    } else if (node.textContent !== wanted) {
      node.textContent = wanted;
    }
  }

  function attr(node, name, value) {
    const wanted = String(value);
    if (node.getAttribute(name) !== wanted) node.setAttribute(name, wanted);
  }

  function show(node, visible) {
    // SVG elements do not reflect a `hidden` property like HTML elements do.
    node.toggleAttribute("hidden", !visible);
  }

  function flag(node, name, on) {
    node.classList.toggle(name, Boolean(on));
  }

  /** Keep the children of `parent` one for one with `items`, in their order. A child that has the
   * same key is kept where it is and handed to `update`; one without an item is removed. */
  function sync(parent, items, keyOf, make, update) {
    const keyed = parent._keyed || (parent._keyed = new Map());
    const live = new Set();
    let cursor = parent.firstChild;
    for (const item of items) {
      const key = keyOf(item);
      live.add(key);
      let node = keyed.get(key);
      if (node === undefined) {
        node = make(item);
        keyed.set(key, node);
      }
      update(node, item);
      if (node === cursor) cursor = cursor.nextSibling;
      else parent.insertBefore(node, cursor);
    }
    while (cursor !== null) {
      const next = cursor.nextSibling;
      cursor.remove();
      cursor = next;
    }
    for (const key of Array.from(keyed.keys())) {
      if (!live.has(key)) keyed.delete(key);
    }
  }

  const flatten = (body) => body.replace(/\s+/g, " ").trim();
  /** A path as the folder it names and the path above it: `["demo", "D:\\work\\"]`. */
  const splitPath = (path) => {
    const cut = Math.max(path.lastIndexOf("\\"), path.lastIndexOf("/"));
    return cut < 0 ? [path, ""] : [path.slice(cut + 1) || path, path.slice(0, cut + 1)];
  };
  /** Whether a message was fetched: `undefined` while it is looked for, `false` when there is none. */
  const isMessage = (value) => value !== undefined && value !== null && value !== false;

  function setKind(node, label, kind) {
    const name = "kind " + kindClass(kind);
    if (node._name !== name) {
      node._name = name;
      node.className = name;
    }
    text(label, I18n.kindLabel(kind));
  }

  /** A class per kind, for its colour. A kind is a name the owner may have added, so it is never
   * put into a class as it stands: the known ones have a colour, the others share five. */
  function kindClass(kind) {
    if (KNOWN_KINDS.includes(kind)) return "k-" + kind;
    let hash = 0;
    for (const ch of kind) hash = (hash * 31 + ch.codePointAt(0)) >>> 0;
    return "k-x" + (hash % 5);
  }

  function setPill(pill, label, state, prefix = "st-") {
    const name = STATES.includes(state) ? state : "unknown";
    if (pill._state !== prefix + name) {
      pill._state = prefix + name;
      pill.className = "pill " + prefix + name;
    }
    text(label, I18n.stateLabel(name));
  }

  // ===== time, as the owner reads it =====

  const pad2 = (n) => String(n).padStart(2, "0");

  /** An ISO instant from AgentHex as milliseconds, or null when there is none. */
  function moment(iso) {
    if (typeof iso !== "string" || iso === "") return null;
    const ms = Date.parse(iso);
    return Number.isFinite(ms) ? ms : null;
  }

  const fmtClock = (ms) => I18n.fmtClock(ms);

  function fmtFull(ms) {
    if (ms === null) return "";
    const d = new Date(ms);
    return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate())
      + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
  }

  const fmtStamp = (ms) => I18n.fmtStamp(ms);
  const fmtDur = (ms) => I18n.fmtDur(ms);
  const fmtRel = (ms, now) => I18n.fmtRel(ms, now);

  // ===== asking AgentHex =====

  class ApiError extends Error {
    constructor(status, error) {
      const known = error !== null && typeof error === "object" ? error : {};
      super(known.message || t("err.httpNoMsg", { status }));
      this.name = "ApiError";
      this.status = status;
      this.code = typeof known.code === "string" ? known.code : "";
      this.details = known.details;
    }
  }

  const TIMED_OUT = new Error("Timeout");
  TIMED_OUT.name = "TimeoutError";

  function describeError(err) {
    if (err instanceof ApiError) {
      // The code is data the owner can quote; `no_answer` says nothing the message has not said.
      return err.message + (err.code !== "" && err.code !== "no_answer" ? " [" + err.code + "]" : "");
    }
    if (err === TIMED_OUT) return t("err.timedOut", { s: TIMEOUT_MS / 1000 });
    return t("err.unreadable") + (err && err.message ? " (" + err.message + ")" : "");
  }

  const withQuery = (path, params) => path + "?" + new URLSearchParams(params);

  /** One request to AgentHex. A `body` makes it a POST, and a change carries the token of this page. */
  async function call(path, { body, signal } = {}) {
    const headers = { Accept: "application/json" };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      headers[TOKEN_HEADER] = TOKEN;
    }
    let response;
    try {
      response = await fetch(path, {
        method: body === undefined ? "GET" : "POST",
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal,
        cache: "no-store",
        credentials: "same-origin",
        // The page talks to its own origin and to nobody else, not even by being sent elsewhere.
        redirect: "error",
      });
    } catch (err) {
      if (err && err.name === "AbortError") throw err;       // abandoned on purpose: stop or timeout
      throw new ApiError(0, {
        code: "no_answer",
        message: t("err.noAnswer"),
      });
    }
    let data = null;
    try {
      data = await response.json();
    } catch (err) {
      if (err && err.name === "AbortError") throw err;
    }
    if (!response.ok || !data || data.ok !== true) {
      const error = data && typeof data.error === "object" && data.error !== null ? data.error
        : { code: "not_json", message: t("err.notJson", { status: response.status }) };
      throw new ApiError(response.status, error);
    }
    return data;
  }

  /** A POST of the owner's. It is never abandoned when the view changes: the owner asked for it
   * and is told how it ended. */
  async function post(path, body, timeout = COMMAND_TIMEOUT_MS) {
    const controller = new AbortController();
    const guard = setTimeout(() => controller.abort(), timeout);
    try {
      return await call(path, { body, signal: controller.signal });
    } catch (err) {
      if (err && err.name === "AbortError") {
        throw new ApiError(0, { code: "no_answer", message: t("err.cmdTimedOut", { s: timeout / 1000 }) });
      }
      throw err;
    } finally {
      clearTimeout(guard);
    }
  }

  const command = (w, args) => post("/api/bus/command", { w, args });

  // ===== the poll =====

  class Poller {
    constructor(work, answered, failed) {
      this.work = work;
      this.answered = answered;
      this.failed = failed;
      this.active = false;
      this.paused = false;
      this.again = false;
      this.timedOut = false;
      this.timer = 0;
      this.controller = null;
    }

    start() {
      this.active = true;
      this.cycle(true);
    }

    stop() {
      this.active = false;
      this.again = false;
      clearTimeout(this.timer);
      this.timer = 0;
      if (this.controller !== null) this.controller.abort();
    }

    /** Ask for the next answer at once, in place of the one that was due: after a command, or
     * on coming back to the tab. A request in flight is never piled on: the next one follows it. */
    kick() {
      if (!this.active) return;
      if (this.controller !== null) {
        this.again = true;
        return;
      }
      clearTimeout(this.timer);
      this.timer = 0;
      this.cycle();
    }

    /** A hidden tab is not polled again: no timer runs while nobody looks. A request that is
     * already in flight is left to finish, and what it brings is shown, so that a page which was
     * opened out of sight has its data when the owner comes to it. */
    suspend() {
      this.paused = true;
      clearTimeout(this.timer);
      this.timer = 0;
    }

    resume() {
      this.paused = false;
      this.kick();
    }

    async cycle(first = false) {
      if (!this.active || this.paused || this.controller !== null) return;
      // The first answer is asked for whatever the visibility is. What follows it waits for the
      // tab to be visible: some panes report `hidden` while they are plain to see.
      if (document.visibilityState !== "visible" && !first) return;
      const mine = this.controller = new AbortController();
      this.timedOut = false;
      const guard = setTimeout(() => {
        this.timedOut = true;
        mine.abort();
      }, TIMEOUT_MS);
      let delay = PERIOD_MS;
      try {
        const hint = await this.work(mine.signal);
        if (Number.isFinite(hint) && hint >= 0) delay = hint;
        if (this.active && !this.paused && this.controller === mine) this.answered();
      } catch (err) {
        if (this.active && this.controller === mine) this.failed(this.timedOut ? TIMED_OUT : err);
      } finally {
        clearTimeout(guard);
        if (this.controller === mine) this.controller = null;
      }
      if (!this.active || this.paused) return;
      // Hidden: nothing more is asked until the tab is seen again, and then it is asked at once.
      if (document.visibilityState !== "visible") return;
      if (this.again) {
        this.again = false;
        delay = 0;
      }
      this.timer = setTimeout(() => {
        this.timer = 0;
        this.cycle();
      }, delay);
    }
  }

  let poller = null;
  const health = { ok: false, at: 0, error: "" };

  function startPolling(work) {
    health.ok = false;
    health.at = 0;
    health.error = "";
    renderPoll();
    poller = new Poller(work, pollAnswered, pollFailed);
    poller.start();
  }

  function stopPolling() {
    if (poller !== null) poller.stop();
    poller = null;
  }

  function renderPoll() {
    const node = $("#poll");
    flag(node, "bad", health.error !== "");
    if (health.error !== "") {
      text(node, health.ok
        ? t("top.pollErrAfter", { time: fmtClock(health.at), err: health.error })
        : t("top.pollErrInit", { err: health.error }));
    } else if (health.ok) {
      text(node, t("top.updated", { time: fmtClock(health.at) }));
    } else {
      text(node, t("top.connecting"));
    }
  }

  function pollAnswered() {
    health.ok = true;
    health.at = Date.now();
    health.error = "";
    renderPoll();
    if (route !== null && route.view === "bus" && bus !== null) show($("#bus-banner"), false);
  }

  /** A failure is said once, in words, and stays while it lasts; the page keeps trying. */
  function pollFailed(err) {
    const why = describeError(err);
    if (health.error !== why) {
      health.error = why;
      renderPoll();
    }
    if (route === null) return;
    if (route.view === "panel") {
      if (panelData === null) {
        text($("#buses-empty"), t("panel.busesNotLoaded"));
        text($("#platform-state"), t("panel.notKnown"));
        flag($("#platform-led"), "off", true);
      }
      return;
    }
    if (bus !== null && bus.status === null && !bus.loaded) {
      const link = el("a", "", t("top.allBuses"));
      link.href = "#/";
      const banner = $("#bus-banner");
      show(banner, true);
      banner.replaceChildren(t("bus.notLoadedBanner", { why }), link);
      setPlaceholders(t("bus.notLoadedYet"));
    }
  }

  function setPlaceholders(value) {
    for (const id of ["roster-empty", "packages-empty", "locks-empty", "log-empty", "timeline-empty", "waiting-empty", "warnings-empty", "deadlines-empty", "metrics-status"]) {
      text($("#" + id), value);
    }
  }

  // ===== notices and dialogs =====

  function notice(message, kind = "ok") {
    $("#notice").className = "notice " + kind;
    text($("#notice-text"), message);
    show($("#notice"), true);
  }

  function hideNotice() {
    show($("#notice"), false);
  }

  const confirmState = { resolve: null, action: null, busy: false, type: null, label: "" };

  /** Ask the owner to confirm something, with a reason and a typed name where the command wants
   * them. `action` is the request that follows. It is run from the dialog, so that a refusal is
   * read where it can be put right. Resolves to whether the action was carried out. */
  function confirmDialog({ title, paragraphs = [], ok = t("dlg.confirm"), reason = null, type = null }, action) {
    return new Promise((resolve) => {
      const dialog = $("#confirm");
      if (dialog.open) {
        resolve(false);
        return;
      }
      const typed = type === undefined ? null : type;
      Object.assign(confirmState, { resolve, action, busy: false, type: typed, label: ok });
      text($("#confirm-title"), title);
      // Written once per opening, not on a poll.
      $("#confirm-text").replaceChildren(...paragraphs.map((p) => el("p", typeof p === "object" && p !== null ? "path" : "", typeof p === "object" && p !== null ? p.path : p)));
      text($("#confirm-error"), "");
      const wantsReason = reason !== null;
      show($("#confirm-reason-label"), wantsReason);
      $("#confirm-reason").value = "";
      attr($("#confirm-reason"), "placeholder", wantsReason && reason.placeholder ? reason.placeholder : "");
      show($("#confirm-type-label"), typed !== null);
      text($("#confirm-type-what"), typed === null ? "" : typed);
      $("#confirm-type").value = "";
      setConfirmBusy(false);
      dialog.showModal();
      (wantsReason ? $("#confirm-reason") : typed !== null ? $("#confirm-type") : $("#confirm-ok")).focus();
    });
  }

  function closeConfirm(value) {
    const state = confirmState;
    if (state.resolve === null || state.busy) return;
    const resolve = state.resolve;
    state.resolve = null;
    state.action = null;
    const dialog = $("#confirm");
    if (dialog.open) dialog.close();
    resolve(value);
  }

  function setConfirmBusy(busy) {
    const ok = $("#confirm-ok");
    // The typed name is the confirmation (I26): until it is given, the button waits.
    ok.disabled = busy || (confirmState.type !== null && $("#confirm-type").value.trim() !== confirmState.type);
    text(ok, busy ? t("dlg.working") : confirmState.label);
    $("#confirm-cancel").disabled = busy;
    $("#confirm-reason").disabled = busy;
    $("#confirm-type").disabled = busy;
  }

  function bindDialogs() {
    $("#confirm-cancel").addEventListener("click", () => closeConfirm(false));
    $("#confirm").addEventListener("cancel", (event) => {
      // Escape is a no, like Cancel.
      event.preventDefault();
      closeConfirm(false);
    });
    $("#confirm").addEventListener("close", () => {
      // Closed by any other way than the buttons: it counts as a no.
      if (confirmState.resolve !== null) closeConfirm(false);
    });
    $("#confirm-type").addEventListener("input", () => setConfirmBusy(confirmState.busy));
    for (const id of ["confirm-type", "confirm-reason"]) {
      $("#" + id).addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !$("#confirm-ok").disabled) $("#confirm-ok").click();
      });
    }
    $("#confirm-ok").addEventListener("click", async () => {
      const state = confirmState;
      if (state.resolve === null) return;
      const reasonInput = $("#confirm-reason");
      if (!$("#confirm-reason-label").hidden && reasonInput.value.trim() === "") {
        text($("#confirm-error"), t("dlg.needReason"));
        reasonInput.focus();
        return;
      }
      state.busy = true;
      setConfirmBusy(true);
      text($("#confirm-error"), "");
      try {
        if (state.action !== null) await state.action({ reason: reasonInput.value.trim() });
        state.busy = false;
        setConfirmBusy(false);
        closeConfirm(true);
      } catch (err) {
        state.busy = false;
        setConfirmBusy(false);
        text($("#confirm-error"), describeError(err));
      }
    });

    // The key is shown once (D04). It is dismissed only by its button, never by Escape or by a
    // click beside it: the owner has to say that it was seen.
    $("#key-dialog").addEventListener("cancel", (event) => event.preventDefault());
    $("#key-done").addEventListener("click", () => $("#key-dialog").close());
    $("#key-copy").addEventListener("click", async () => {
      const input = $("#key-value");
      try {
        await navigator.clipboard.writeText(input.value);
        text($("#key-copy"), t("dlg.copied"));
        text($("#key-copy-hint"), t("dlg.copyOk"));
      } catch (err) {
        input.select();
        text($("#key-copy-hint"), t("dlg.copyFail"));
      }
    });
    $("#notice-close").addEventListener("click", hideNotice);
  }

  function showKey(key, title, extra) {
    text($("#key-title"), title);
    text($("#key-extra"), extra === undefined ? "" : extra);
    $("#key-value").value = typeof key === "string" ? key : "";
    text($("#key-copy"), t("dlg.copy"));
    text($("#key-copy-hint"), "");
    const dialog = $("#key-dialog");
    if (!dialog.open) dialog.showModal();
    $("#key-value").select();
  }

  // ===== routing on the hash =====

  let route = null;
  let bus = null;
  let panelData = null;

  /** `m` names a message the drawer shows, `p` a package. */
  const busHash = (w, m, p) => "#/bus?w=" + encodeURIComponent(w)
    + (m === null || m === undefined ? "" : "&m=" + m)
    + (p === null || p === undefined ? "" : "&p=" + p);

  function parseRoute() {
    const raw = location.hash.slice(1);
    const cut = raw.indexOf("?");
    const path = (cut < 0 ? raw : raw.slice(0, cut)) || "/";
    const query = new URLSearchParams(cut < 0 ? "" : raw.slice(cut + 1));
    if (path === "/bus") {
      const w = query.get("w");
      const number = (name) => {
        const value = query.get(name);
        return value !== null && /^\d+$/.test(value) ? Number(value) : null;
      };
      return { view: "bus", w: w === null || w === "" ? null : w, m: number("m"), p: number("p") };
    }
    return { view: "panel", w: null, m: null, p: null };
  }

  function navigate() {
    const next = parseRoute();
    if (route !== null && next.view === "bus" && route.view === "bus" && next.w === route.w && bus !== null) {
      // The same bus: at most the open message changed.
      route = next;
      if (next.m !== null) openMessage(next.m);
      else if (next.p !== null) openPackage(next.p);
      else closeDrawer();
      return;
    }
    closeDrawer();               // while the old route is still the current one
    if (bus !== null && bus.refilter !== 0) {
      // A search still waiting to be applied belongs to the page that is being left.
      clearTimeout(bus.refilter);
      bus.refilter = 0;
    }
    route = next;
    stopPolling();
    hideNotice();
    if (next.view === "bus") showBus(next);
    else showPanel();
  }

  /** Put a fresh copy of a page's skeleton in place. It is the page's own markup; nothing from a
   * bus ever goes in as markup. */
  function mount(template) {
    const view = $("#view");
    view.className = "view view-" + template;
    view.replaceChildren($("#tpl-" + template).content.cloneNode(true));
    I18n.apply(view);
    // Another page starts at its top, wherever the one before was scrolled to.
    window.scrollTo(0, 0);
  }

  // ===== the control panel =====

  const destroying = new Set();

  function showPanel() {
    bus = null;
    panelData = null;
    mount("panel");
    show($("#back"), false);
    show($("#bus-state"), false);
    show($("#bus-count"), false);
    text($("#where"), t("top.controlPanel"));
    document.title = "AgentHex";
    bindPanel();
    startPolling(panelWork);
  }

  function bindPanel() {
    $("#skill-copy").addEventListener("click", async () => {
      const input = $("#skill-path");
      const hint = $("#skill-copy-hint");
      try {
        await navigator.clipboard.writeText(input.value);
        hint.dataset.i18n = "skill.copyOk";
      } catch (err) {
        input.focus();
        input.select();
        hint.dataset.i18n = "skill.copyFail";
      }
      text(hint, t(hint.dataset.i18n));
    });
    const browse = $("#make-browse");
    browse.addEventListener("click", async () => {
      const input = $("#make-workspace");
      const submit = $("#make-submit");
      const error = $("#make-error");
      browse.disabled = true;
      submit.disabled = true;
      input.disabled = true;
      text(browse, t("folder.selecting"));
      text(error, "");
      try {
        const data = await post("/api/workspaces/pick", {
          path: input.value.trim(), language: I18n.getLang(),
        }, 310000);
        if (data.path !== null) input.value = data.path;
      } catch (err) {
        const key = { folder_picker_unavailable: "folder.unavailable", folder_picker_busy: "folder.busy", folder_picker_timeout: "folder.timeout" }[err.code];
        text(error, key ? t(key) : describeError(err));
      } finally {
        browse.disabled = false;
        submit.disabled = false;
        input.disabled = false;
        text(browse, t("folder.title"));
        if (input.isConnected) input.focus();
      }
    });
    $("#make-form").addEventListener("submit", async (event) => {
      // The page never navigates: a bus is made by one request.
      event.preventDefault();
      const input = $("#make-workspace");
      const button = $("#make-submit");
      const workspace = input.value.trim();
      text($("#make-error"), "");
      if (workspace === "") return text($("#make-error"), t("panel.errNoWorkspace"));
      if (!ABSOLUTE_PATH.test(workspace)) {
        return text($("#make-error"), t("panel.errNotAbs"));
      }
      button.disabled = true;
      browse.disabled = true;
      text(button, t("panel.making"));
      try {
        const data = await post("/api/buses", { workspace });
        input.value = "";
        if (typeof data.key === "string" && data.key !== "") {
          showKey(data.key, t("panel.keyNewTitle"), t("panel.keyNewExtra", { ws: workspace }));
        } else {
          text($("#make-error"), t("panel.errNoKey"));
        }
        if (poller !== null) poller.kick();      // the new bus is listed at once
      } catch (err) {
        text($("#make-error"), describeError(err));
      } finally {
        button.disabled = false;
        browse.disabled = false;
        text(button, t("panel.makeBus"));
      }
    });
  }

  async function panelWork(signal) {
    panelData = await call("/api/buses", { signal });
    renderPanel();
  }

  function renderPanel() {
    const data = panelData;
    const platform = data.platform !== null && typeof data.platform === "object" ? data.platform : {};
    const buses = Array.isArray(data.buses) ? data.buses : [];
    const running = platform.running === true;

    const skillPath = typeof platform.skill_path === "string" ? platform.skill_path : "";
    const skillInput = $("#skill-path");
    if (skillInput.value !== skillPath) skillInput.value = skillPath;
    $("#skill-copy").disabled = !skillPath;

    flag($("#platform-led"), "off", !running);
    text($("#platform-state"), running ? t("panel.running") : t("panel.notRunning"));
    show($("#platform-note"), !running);
    showPart("platform-pid", platform.pid);
    showPart("platform-version", platform.version);
    // The beat is the clock's: it says whether the part of AgentHex that settles every bus is alive.
    const beat = typeof platform.beat === "number" ? platform.beat * 1000 : null;
    show($("#platform-beat"), beat !== null);
    if (beat !== null) {
      text($("#platform-beat").lastElementChild, fmtRel(beat, Date.now()));
      flag($("#platform-beat"), "late", Date.now() - beat > 10000);
    }

    sync($("#buses-body"), buses, (b) => String(b.workspace), makeBusRow, updateBusRow);
    text($("#buses-count"), String(buses.length));
    show($("#buses-table"), buses.length > 0);
    show($("#buses-empty"), buses.length === 0);
    text($("#buses-empty"), t("panel.busesEmpty"));
  }

  function showPart(id, value) {
    const node = $("#" + id);
    const has = value !== null && value !== undefined && value !== "";
    show(node, has);
    if (has) text(node.lastElementChild, value);
  }

  function makeBusRow(entry) {
    const tr = el("tr");
    const link = el("a", "ws");
    // The folder on one line and the path above it on the next: every row begins with the same
    // long prefix, and it is the folder that tells one bus from another.
    const leaf = el("span", "leaf");
    const parent = el("span", "parent");
    link.append(leaf, parent);
    const cellWorkspace = el("td");
    cellWorkspace.append(link);
    const pillLabel = el("span");
    const pill = el("span", "pill");
    pill.append(el("span", "dot"), pillLabel);
    const cellState = el("td");
    cellState.append(pill);
    const total = el("b");
    const lblOnBus = el("span");
    const present = el("span");
    const lblPresent = el("span");
    const unreachable = el("span");
    const lblUnreachable = el("span");
    const cellMembers = el("td", "members");
    cellMembers.append(total, " ", lblOnBus, " \u00b7 ", present, " ", lblPresent, " \u00b7 ", unreachable, " ", lblUnreachable);
    const made = el("td", "t");
    const destroy = el("button", "btn small danger", t("panel.destroy"));
    destroy.type = "button";
    const workspace = String(entry.workspace);
    destroy.addEventListener("click", () => destroyBus(workspace));
    const cellActions = el("td", "acts");
    cellActions.append(destroy);
    tr.append(cellWorkspace, cellState, cellMembers, made, cellActions);
    tr._refs = { link, leaf, parent, pill, pillLabel, total, lblOnBus, present, lblPresent, unreachable, lblUnreachable, made, destroy };
    return tr;
  }

  function updateBusRow(tr, entry) {
    const r = tr._refs;
    const workspace = String(entry.workspace);
    const [folder, above] = splitPath(workspace);
    text(r.leaf, folder);
    text(r.parent, above);
    r.link.href = busHash(workspace, null);
    attr(r.link, "title", t("panel.openBusTitle", { ws: workspace }));
    setPill(r.pill, r.pillLabel, entry.state);
    const unreachable = Number(entry.unreachable) || 0;
    text(r.total, Number(entry.members) || 0);
    text(r.lblOnBus, t("panel.onTheBus"));
    text(r.present, Number(entry.present) || 0);
    text(r.lblPresent, t("panel.present"));
    text(r.unreachable, unreachable);
    text(r.lblUnreachable, t("panel.unreachable"));
    flag(r.unreachable, "bad", unreachable > 0);
    const made = typeof entry.added_at === "string" ? moment(entry.added_at) : null;
    show(r.made, made !== null);
    if (made !== null) {
      text(r.made, fmtStamp(made));
      attr(r.made, "title", t("panel.addedAtTitle", { when: fmtFull(made) }));
    }
    // Destroying is offered for a closed bus only: a wrong click can then never remove work in
    // progress with its whole history (D63).
    const busy = destroying.has(workspace);
    show(r.destroy, entry.state === "closed");
    text(r.destroy, busy ? t("panel.destroying") : t("panel.destroy"));
    r.destroy.disabled = busy;
  }

  async function destroyBus(workspace) {
    const done = await confirmDialog({
      title: t("panel.destroyTitle"),
      paragraphs: [
        { path: workspace },
        t("panel.destroyBody"),
      ],
      ok: t("panel.destroyOk"),
    }, async () => {
      destroying.add(workspace);
      try {
        await post("/api/buses/destroy", { workspace, confirm: true });
      } finally {
        destroying.delete(workspace);
      }
    });
    if (done) {
      notice(t("panel.destroyedNotice", { ws: workspace }));
      if (poller !== null) poller.kick();
    }
  }

  // ===== the panel of one bus: state and what is asked =====

  function isValidTimelineResume(value) {
    if (value === null || typeof value !== "object" || Array.isArray(value)) return false;
    if (!TIMELINE_SCALES.includes(value.scale)) return false;
    if (value.scale === "custom") {
      return typeof value.from === "number" && Number.isFinite(value.from)
        && typeof value.to === "number" && Number.isFinite(value.to)
        && value.to > value.from;
    }
    return true;
  }

  function loadTimelineResume(w) {
    const saved = Resume.get(w, "timeline", null, isValidTimelineResume);
    if (saved === null) {
      return { scale: DEFAULT_TIMELINE_SCALE, from: null, to: null, error: "" };
    }
    return {
      scale: saved.scale,
      from: saved.scale === "custom" ? saved.from : null,
      to: saved.scale === "custom" ? saved.to : null,
      error: "",
    };
  }

  function saveTimelineResume(S) {
    const payload = S.tl.scale === "custom" && S.tl.from !== null && S.tl.to !== null
      ? { scale: "custom", from: S.tl.from, to: S.tl.to }
      : { scale: S.tl.scale, from: null, to: null };
    Resume.set(S.w, "timeline", payload);
  }

  function isValidSectionsResume(value) {
    if (value === null || typeof value !== "object" || Array.isArray(value)) return false;
    for (const key of Object.keys(SECTION_DEFAULTS)) {
      if (key in value && typeof value[key] !== "boolean") return false;
    }
    return true;
  }

  function loadSectionsResume(w) {
    const saved = Resume.get(w, "sections", null, isValidSectionsResume);
    const out = { ...SECTION_DEFAULTS };
    if (saved !== null) {
      for (const key of Object.keys(SECTION_DEFAULTS)) {
        if (typeof saved[key] === "boolean") out[key] = saved[key];
      }
    }
    return out;
  }

  function saveSectionsResume(S) {
    Resume.set(S.w, "sections", { ...S.sections });
  }

  function applyCollapsibleSection(card, open) {
    const toggle = $(".card-toggle", card);
    const body = $(".card-body", card);
    if (toggle === null || body === null) return;
    attr(toggle, "aria-expanded", open ? "true" : "false");
    flag(card, "collapsed", !open);
    show(body, open);
  }

  function bindCollapsibleSections(S) {
    for (const card of document.querySelectorAll(".card.collapsible[data-collapsible]")) {
      const name = card.dataset.collapsible;
      if (!(name in SECTION_DEFAULTS)) continue;
      applyCollapsibleSection(card, S.sections[name]);
      const toggle = $(".card-toggle", card);
      if (toggle === null) continue;
      toggle.addEventListener("click", () => {
        const next = !S.sections[name];
        S.sections[name] = next;
        applyCollapsibleSection(card, next);
        saveSectionsResume(S);
      });
    }
  }

  function newBus(w) {
    return {
      w,
      status: null,             // the last answer of /api/bus/status
      messages: [],             // the loaded full messages, oldest first
      timeline: [],             // the full stream of minimal events for the timeline (D74)
      timelineBusy: [],         // busy intervals for the timeline (D78)
      timelineLoaded: false,
      tl: loadTimelineResume(w),
      sections: loadSectionsResume(w),
      byId: new Map(),
      extra: new Map(),         // messages outside the loaded window, fetched one at a time for the drawer
      limit: LOG_LIMIT,
      last: null,               // the id of the newest message known, or null before the first answer
      complete: false,          // the whole log is loaded
      packages: [],             // the packages that have not ended, and the locks, as last answered
      locks: [],
      loaded: false,
      loading: false,
      metricsAt: -Infinity,
      metricsData: null,
      filters: { role: "", kind: "", tag: "", q: "" },
      seen: { roles: new Set(), kinds: new Set(), tags: new Set() },
      edit: null,               // the setting being changed
      overrides: {},            // what a command has just set, shown until an answer has it
      busy: {},                 // the commands in flight
      drawer: { id: null, wp: null, pkg: null },   // the message or the package on show
      drawn: "",                // what the drawer last showed
      refilter: 0,              // the timer that applies the search once the typing pauses
    };
  }

  function showBus(next) {
    bus = null;
    panelData = null;
    mount("bus");
    show($("#back"), true);
    show($("#bus-state"), false);
    show($("#bus-count"), false);
    document.title = "AgentHex";
    if (next.w === null) {
      text($("#where"), t("top.noBusNamed"));
      const link = el("a", "", t("top.allBuses"));
      link.href = "#/";
      show($("#bus-banner"), true);
      $("#bus-banner").replaceChildren(t("bus.noBusBanner"), link);
      setPlaceholders(t("bus.nothingToShow"));
      return;
    }
    text($("#where"), next.w);
    attr($("#where"), "title", next.w);
    document.title = "AgentHex \u00b7 " + next.w;
    bus = newBus(next.w);
    bindBus();
    startPolling(busWork);
    if (next.m !== null) openMessage(next.m);
    else if (next.p !== null) openPackage(next.p);
  }

  function bindBus() {
    const S = bus;
    for (const [id, name] of [["f-role", "role"], ["f-kind", "kind"], ["f-tag", "tag"]]) {
      $("#" + id).addEventListener("change", (event) => {
        S.filters[name] = event.target.value;
        flag(event.target, "on", event.target.value !== "");
        applyFilters();
      });
    }
    $("#f-q").addEventListener("input", (event) => {
      S.filters.q = event.target.value;
      flag(event.target, "on", event.target.value.trim() !== "");
      // Applied when the typing pauses. To show what a filter leaves is a layout of the table,
      // and a keystroke must not wait for it: with the whole log loaded that is a long moment.
      clearTimeout(S.refilter);
      S.refilter = setTimeout(() => {
        S.refilter = 0;
        applyFilters();
      }, FILTER_PAUSE_MS);
    });
    $("#log-more").addEventListener("click", () => {
      S.limit *= 2;
      S.loading = true;
      renderLog();
      if (poller !== null) poller.kick();
    });
    $("#close-bus").addEventListener("click", closeBus);
    $("#rotate-key").addEventListener("click", rotateKey);
    $("#metrics").addEventListener("toggle", (event) => {
      if (event.target.open && poller !== null) {
        S.metricsAt = -Infinity;
        poller.kick();
      }
    });
    bindCollapsibleSections(S);
    bindTimelineControls(S);
  }

  async function busWork(signal) {
    const S = bus;
    let failure = null;
    const keep = (job) => job.catch((err) => {
      if (err && err.name === "AbortError") throw err;      // the poll itself was stopped or timed out
      failure = failure === null ? err : failure;
    });
    await Promise.all([
      keep(call(withQuery("/api/bus/status", { w: S.w }), { signal }).then((data) => {
        if (bus !== S || signal.aborted) return;
        takeStatus(S, data);
        renderStatus();
      })),
      keep(fetchLog(S, signal).then(() => {
        if (bus !== S || signal.aborted) return;
        S.loaded = true;
        renderLog();
        renderAfterLog(S);
      })),
      keep(fetchTimeline(S, signal)),
    ]);
    if (failure !== null) throw failure;
    if (bus === S && !signal.aborted) {
      // Status and minimal timeline events are in: lanes and dots are of one moment.
      renderTimeline();
      await Promise.all([refreshExtras(S, signal), refreshMetrics(S, signal)]);
    }
  }

  /** The warnings are read out of the log and counted by the status, and a waiting body is
   * whole only in the log. The two answers arrive in either order, so whatever depends on both is
   * drawn again when the log is there. */
  function renderAfterLog(S) {
    const status = S.status;
    if (status === null) return;
    renderWaiting(Array.isArray(status.proposals) ? status.proposals : [], Array.isArray(status.asks) ? status.asks : []);
    renderWarnings(Number(status.warnings) || 0);
    renderDrawer();
  }

  /** Remember what an answer says, and drop what a command has just set once the answer has it. */
  function takeStatus(S, data) {
    S.status = data;
    const settings = data.settings;
    for (const key of Object.keys(S.overrides)) {
      const now = settings !== null && typeof settings === "object" ? settings[key] : undefined;
      if (describeSetting(key, now) === describeSetting(key, S.overrides[key].value)
        || Date.now() - S.overrides[key].at > 15000) {
        delete S.overrides[key];
      }
    }
  }

  function normalise(message) {
    const at = Date.parse(message.created_at);
    return {
      ...message,
      msg_id: Number(message.msg_id),
      sender: typeof message.sender === "string" ? message.sender : "",
      kind: typeof message.kind === "string" ? message.kind : "",
      body: typeof message.body === "string" ? message.body : "",
      recipients: Array.isArray(message.recipients) ? message.recipients.map(String) : [],
      acks: message.acks !== null && typeof message.acks === "object" ? message.acks : {},
      reply_to: typeof message.reply_to === "number" ? message.reply_to : null,
      tag: typeof message.tag === "string" && message.tag !== "" ? message.tag : null,
      outcome: typeof message.outcome === "string" ? message.outcome : null,
      at: Number.isFinite(at) ? at : null,
    };
  }

  function newestIdOf(messages) {
    let top = null;
    for (const m of messages) {
      if (top === null || m.msg_id > top) top = m.msg_id;
    }
    return top;
  }

  function normaliseTimelineEvent(item) {
    const at = moment(item.created_at);
    return {
      msg_id: Number(item.msg_id),
      sender: typeof item.sender === "string" ? item.sender : "",
      kind: typeof item.kind === "string" ? item.kind : "",
      recipients: Array.isArray(item.recipients) ? item.recipients.map(String) : [],
      pending: Array.isArray(item.pending) ? item.pending.map(String) : [],
      reply_to: typeof item.reply_to === "number" ? item.reply_to : null,
      at: Number.isFinite(at) ? at : null,
    };
  }

  function normaliseBusySpan(item) {
    const start = moment(item.started_at);
    const until = moment(item.until_at);
    const end = item.ended_at !== null && item.ended_at !== undefined ? moment(item.ended_at) : null;
    return {
      id: Number(item.id),
      role: typeof item.role === "string" ? item.role : "",
      start: Number.isFinite(start) ? start : null,
      until: Number.isFinite(until) ? until : null,
      end: Number.isFinite(end) ? end : null,
      end_cause: typeof item.end_cause === "string" ? item.end_cause : null,
      note: typeof item.note === "string" && item.note !== "" ? item.note : null,
      capped: Boolean(item.capped),
    };
  }

  /** Fetch the complete stream of minimal events and busy spans for the timeline (D74, D78, I85, I89). */
  async function fetchTimeline(S, signal) {
    const data = await call(withQuery("/api/bus/timeline", { w: S.w }), { signal });
    if (bus !== S || signal.aborted) return;
    S.timeline = Array.isArray(data.events) ? data.events.map(normaliseTimelineEvent) : [];
    S.timelineBusy = Array.isArray(data.busy) ? data.busy.map(normaliseBusySpan) : [];
    S.timelineLoaded = true;
  }

  /** Bring the loaded window up to date: the newest `limit` messages. The server keeps the
   * newest when a limit is given and shows them oldest first, so one answer is the whole window,
   * and "Load more" only raises the limit. */
  async function fetchLog(S, signal) {
    const data = await call(withQuery("/api/bus/log", { w: S.w, after: 0, limit: S.limit }), { signal });
    S.messages = Array.isArray(data.messages) ? data.messages.map(normalise) : [];
    S.byId = new Map(S.messages.map((m) => [m.msg_id, m]));
    S.last = newestIdOf(S.messages);
    // Fewer than the limit were left: that was the whole log.
    S.complete = S.messages.length < S.limit;
    S.loaded = true;
    S.loading = false;
  }

  /** One message by its id, wherever it stands in the log: for the drawer. Resolves to false
   * when there is none, and to undefined when it could not be fetched. */
  async function fetchOne(S, id, signal) {
    // On its own when the drawer asks for a message, on the poll's signal when the poll does.
    const own = signal === undefined ? new AbortController() : null;
    const guard = own === null ? 0 : setTimeout(() => own.abort(), TIMEOUT_MS);
    try {
      const data = await call(withQuery("/api/bus/log", { w: S.w, msg_id: id }), { signal: own === null ? signal : own.signal });
      const found = Array.isArray(data.messages) ? data.messages.map(normalise).find((m) => m.msg_id === id) : null;
      return found === null || found === undefined ? false : found;
    } catch (err) {
      if (own === null && err && err.name === "AbortError") throw err;     // the poll was stopped or timed out
      return undefined;
    } finally {
      clearTimeout(guard);
    }
  }

  /** The drawer may show messages older than the loaded window. They are looked for one at a time,
   * here when they are opened and at every poll while they are open, so that their receipts stay true. */
  async function refreshExtras(S, signal) {
    const id = S.drawer.id;
    if (id === null) return;
    const open = S.byId.get(id) || S.extra.get(id);
    const ids = [id];
    if (isMessage(open) && open.reply_to !== null) ids.push(open.reply_to);
    await Promise.all(ids.filter((n) => !S.byId.has(n)).map(async (n) => {
      try {
        const found = await fetchOne(S, n, signal);
        if (found !== undefined) S.extra.set(n, found);
      } catch (err) {
        if (err && err.name === "AbortError") throw err;
      }
    }));
    if (bus === S) renderDrawer();
  }

  // ===== the panel of one bus: what is shown =====

  async function refreshMetrics(S, signal) {
    if (!$("#metrics").open || performance.now() - S.metricsAt < METRICS_PERIOD_MS) return;
    S.metricsAt = performance.now();
    try {
      const data = await call(withQuery("/api/bus/metrics", { w: S.w }), { signal });
      if (bus === S && !signal.aborted) {
        S.metricsData = data;
        renderMetrics(data);
      }
    } catch (err) {
      if (signal.aborted) throw err;
      if (bus === S) {
        const status = $("#metrics-status");
        text(status, t("met.loadFail", { err: describeError(err) }));
        show(status, true);
      }
    }
  }

  function metricCounts(title, counts) {
    const box = el("section", "metric");
    const list = el("dl");
    for (const [name, value] of Object.entries(counts)) {
      if (typeof value !== "number") continue;
      const row = el("div");
      row.append(el("dt", "", I18n.metricKeyLabel(name)), el("dd", "", value));
      list.append(row);
    }
    box.append(el("h3", "", title), list);
    return box;
  }

  function metricDistribution(title, distribution) {
    const box = el("section", "metric");
    box.append(el("h3", "", title));
    if (distribution.count === 0) {
      box.append(el("p", "hint", t("met.noSamples")));
      return box;
    }
    box.append(el("p", "hint", t("met.distStats", {
      count: distribution.count,
      median: fmtDur(distribution.median_ms),
      p90: fmtDur(distribution.p90_ms),
    })));
    let previous = null;
    for (const [bound, count] of distribution.buckets) {
      const label = bound === null ? t("met.bucketOver", { prev: fmtDur(previous) })
        : previous === null ? t("met.bucketUpTo", { bound: fmtDur(bound) })
        : t("met.bucketRange", { prev: fmtDur(previous), bound: fmtDur(bound) });
      const bucket = el("div", "metric-bucket");
      const meter = el("meter");
      meter.max = distribution.count;
      meter.value = count;
      attr(meter, "aria-label", label);
      bucket.append(el("span", "hint", label), meter, el("span", "mono", count));
      box.append(bucket);
      previous = bound;
    }
    return box;
  }

  function renderMetrics({ figures, advice }) {
    const content = $("#metrics-content");
    const adviceList = el("section", "");
    const locale = I18n.getLang() === "zh" ? "zh-CN" : "en";
    const percent = new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 1 });
    adviceList.append(el("h3", "", t("met.advice")));
    if (advice.length === 0) adviceList.append(el("p", "hint", t("met.noAdvice")));
    for (const item of advice) {
      const formatted = I18n.formatAdvice(item, percent);
      const entry = el("div", "reply");
      entry.append(el("p", "", formatted.says), el("p", "hint", formatted.meta));
      adviceList.append(entry);
    }

    const counts = el("div", "metrics-grid");
    counts.append(metricCounts(t("met.asks"), figures.asks), metricCounts(t("met.proposals"), figures.proposals),
      metricCounts(t("met.packages"), figures.packages), metricCounts(t("met.presence"), figures.presence),
      metricCounts(t("met.warnings"), figures.warnings));
    for (const [kind, values] of Object.entries(figures.asks.by_kind)) {
      counts.append(metricCounts(t("met.asksOfKind", { kind }), values));
    }
    const locks = el("section", "metric");
    locks.append(el("h3", "", t("met.lockCoverage")));
    if (figures.locks.packages.length === 0) locks.append(el("p", "hint", t("met.noLocksHeld")));
    for (const item of figures.locks.packages) {
      const share = item.folder_share === null
        ? t("met.folderShareUnavailable")
        : t("met.folderShare", { share: percent.format(item.folder_share) });
      locks.append(el("p", "", t("met.lockLine", { id: item.wp_id, files: item.files, share })));
    }
    counts.append(locks);

    const timings = el("div", "metrics-grid");
    timings.append(metricDistribution(t("met.askToAnswer"), figures.asks.wait),
      metricDistribution(t("met.askToFetch"), figures.asks.fetch_delay),
      metricDistribution(t("met.proposalToPass"), figures.proposals.time_to_pass),
      metricDistribution(t("met.pkgMadeToTaken"), figures.packages.made_to_taken),
      metricDistribution(t("met.pkgTakenToDelivered"), figures.packages.taken_to_delivered));
    content.replaceChildren(adviceList, counts, timings);
    show(content, true);
    show($("#metrics-status"), false);
  }

  function renderStatus() {
    const S = bus;
    const status = S.status;
    const info = status.bus !== null && typeof status.bus === "object" ? status.bus : {};
    const members = Array.isArray(status.members) ? status.members : [];
    const proposals = Array.isArray(status.proposals) ? status.proposals : [];
    const asks = Array.isArray(status.asks) ? status.asks : [];
    const figure = (node, value) => text(node, Number.isFinite(value) ? String(value) : "\u2013");
    const total = Number(info.members);
    const present = Number(info.present);
    const unreachable = Number(info.unreachable);
    const warnings = Number(status.warnings);

    const workspace = typeof info.workspace === "string" ? info.workspace : S.w;
    text($("#where"), workspace);
    attr($("#where"), "title", workspace);
    document.title = "AgentHex \u00b7 " + workspace;
    setPill($("#bus-state"), $("#bus-state-text"), info.state);
    show($("#bus-state"), true);
    const onBus = Number.isFinite(total) ? total : members.length;
    show($("#bus-count"), true);
    text($("#bus-count"), t(onBus === 1 ? "top.memberOne" : "top.memberMany", { n: onBus }));

    figure($("#sum-members"), onBus);
    figure($("#sum-present"), Number.isFinite(present) ? present : members.filter((m) => m.state === "present").length);
    figure($("#sum-unreachable"), Number.isFinite(unreachable) ? unreachable : 0);
    figure($("#sum-proposals"), proposals.length);
    figure($("#sum-asks"), asks.length);
    figure($("#sum-warnings"), warnings);
    flag($("#stat-unreachable"), "alert", unreachable > 0);
    flag($("#stat-warnings"), "alert", warnings > 0);

    renderRoster(members, info.state);
    takePackages(status);
    renderWaiting(proposals, asks);
    renderWarnings(warnings);
    renderDeadlines();
    renderCommands(info.state);
    renderSettings();
    renderDrawer();
  }

  function probeFactor() {
    const settings = bus !== null && bus.status !== null ? bus.status.settings : null;
    const value = settings !== null && typeof settings === "object" ? Number(settings.probe_factor) : NaN;
    return Number.isFinite(value) && value > 0 ? value : 1;
  }

  // ---- the roster

  function renderRoster(members, state) {
    sync($("#roster"), members, (m) => String(m.role), makeMember, updateMember);
    text($("#roster-count"), String(members.length));
    const empty = members.length === 0;
    show($("#roster-empty"), empty);
    text($("#roster-empty"), state === "closed" ? t("roster.emptyClosed") : t("roster.emptyOpen"));
    // Removal belongs to the owner, with a reason and a confirmation (D16). It has a use while
    // members are on the bus; a closed bus has none.
    const ejectable = state === "open" || state === "closing";
    for (const row of $("#roster").children) show(row._refs.eject, ejectable);
  }

  function makeMember(member) {
    const row = el("div", "member");
    const role = el("div", "role mono");
    const platform = el("div", "plat");
    const who = el("div", "who");
    who.append(role, platform);
    const pillLabel = el("span");
    const pill = el("span", "pill");
    pill.append(el("span", "dot"), pillLabel);
    const busyLabel = el("span", "", I18n.stateLabel("busy"));
    const busy = el("span", "pill st-busy");
    busy.append(el("span", "dot"), busyLabel);
    const stateBox = el("div", "state");
    stateBox.append(pill, busy);
    const fill = el("i");
    const mark = el("u");
    const bar = el("div", "bar");
    bar.append(fill, mark);
    const line = el("div", "lbl");
    const busyLine = el("div", "lbl busy");
    const met = el("div", "met");
    met.append(bar, line, busyLine);
    const responsibilities = el("div", "resp");
    const characteristics = el("div", "char");
    const profile = el("div", "profile");
    profile.append(responsibilities, characteristics);
    const eject = el("button", "btn small quiet", t("roster.eject"));
    eject.type = "button";
    const roleName = String(member.role);
    eject.addEventListener("click", () => ejectMember(roleName));
    const actions = el("div", "acts");
    actions.append(eject);
    row.append(who, stateBox, met, profile, actions);
    row._refs = { role, platform, pill, pillLabel, busy, busyLabel, bar, fill, mark, line, busyLine, responsibilities, characteristics, eject };
    return row;
  }

  function updateMember(row, m) {
    const S = bus;
    const r = row._refs;
    const now = Date.now();
    const state = m.state === "unreachable" ? "unreachable" : "present";
    const interval = Number(m.poll_interval_ms) > 0 ? Number(m.poll_interval_ms) : 0;
    const quiet = Math.max(0, Number(m.quiet_for_ms) || 0);
    const lastSeen = moment(m.last_seen);
    const busy = m.busy !== null && typeof m.busy === "object" ? moment(m.busy.until) : null;
    // The bar runs to the moment a member is marked unreachable: its interval, then the probe's
    // deadline, which is that interval times `probe_factor`. The mark is where a probe goes out.
    const factor = probeFactor();
    const scale = interval * (1 + factor);
    let shown = quiet;
    let tone = "";
    let line = "";
    let busyLine = "";
    let over = false;
    if (state === "unreachable") {
      tone = "bad";
      line = t("roster.quietLine", { quiet: fmtDur(quiet), interval: fmtDur(interval) })
        + (lastSeen === null ? "" : " \u00b7 " + t("roster.lastSeen", { time: fmtClock(lastSeen) }));
    } else if (busy !== null) {
      // A member that is busy is not probed. One interval after the time it declared it is
      // treated like any other, so the bar is counted from that time.
      shown = now - busy;
      tone = "busy";
      line = shown < 0
        ? t("roster.busyMore", { dur: fmtDur(-shown), interval: fmtDur(interval) })
        : t("roster.busyOver", { dur: fmtDur(shown), interval: fmtDur(interval) });
      busyLine = (typeof m.busy.note === "string" && m.busy.note !== "" ? m.busy.note + " \u00b7 " : "")
        + t("roster.until", { time: fmtClock(busy) });
    } else {
      over = interval > 0 && quiet > interval;
      tone = over ? "warn" : "";
      line = t("roster.quietLine", { quiet: fmtDur(quiet), interval: fmtDur(interval) })
        + (over ? " \u00b7 " + t("roster.overInterval", { dur: fmtDur(quiet - interval) }) : "");
    }

    text(r.role, m.role);
    attr(r.role, "title", m.role);
    text(r.platform, m.platform);
    setPill(r.pill, r.pillLabel, state);
    text(r.busyLabel, I18n.stateLabel("busy"));
    show(r.busy, busy !== null);
    const width = scale > 0 ? Math.min(1, Math.max(0, shown) / scale) * 100 : state === "unreachable" ? 100 : 0;
    if (r.fill.style.width !== width.toFixed(2) + "%") r.fill.style.width = width.toFixed(2) + "%";
    const markAt = 100 / (1 + factor);
    if (r.mark.style.left !== markAt.toFixed(2) + "%") r.mark.style.left = markAt.toFixed(2) + "%";
    const barName = "bar" + (tone === "" ? "" : " " + tone);
    if (r.bar._name !== barName) {
      r.bar._name = barName;
      r.bar.className = barName;
    }
    text(r.line, line);
    flag(r.line, "over", over);
    show(r.busyLine, busyLine !== "");
    text(r.busyLine, busyLine);
    attr(r.bar, "title", interval > 0
      ? t("roster.barTitle", { interval: fmtDur(interval) })
      : t("roster.barTitleNone"));
    show(r.responsibilities, typeof m.responsibilities === "string" && m.responsibilities !== "");
    text(r.responsibilities, typeof m.responsibilities === "string" ? m.responsibilities : "");
    show(r.characteristics, typeof m.characteristics === "string" && m.characteristics !== "");
    text(r.characteristics, typeof m.characteristics === "string" ? m.characteristics : "");
    // Easy to spot: a stripe for a member over its interval, and for one that is unreachable.
    flag(row, "over", over);
    flag(row, "unreachable", state === "unreachable");
    const ejecting = Boolean(S.busy["eject:" + m.role]);
    r.eject.disabled = ejecting;
    text(r.eject, ejecting ? t("roster.ejecting") : t("roster.eject"));
  }

  // ---- what is waiting

  function renderWaiting(proposals, asks) {
    sync($("#proposals"), proposals, (p) => p.msg_id, makeWait, (node, p) => updateWait(node, p, true));
    sync($("#asks"), asks, (a) => a.msg_id, makeWait, (node, a) => updateWait(node, a, false));
    text($("#proposals-count"), String(proposals.length));
    text($("#asks-count"), String(asks.length));
    text($("#waiting-count"), String(proposals.length + asks.length));
    show($("#waiting-proposals"), proposals.length > 0);
    show($("#waiting-asks"), asks.length > 0);
    show($("#waiting-empty"), proposals.length === 0 && asks.length === 0);
    text($("#waiting-empty"), t("wait.empty"));
  }

  function makeWait(item) {
    const node = el("div", "wait");
    const colour = el("span", "kc");
    const label = el("span", "kl");
    const kind = el("span", "kind");
    kind.append(colour, label);
    const id = el("a", "id");
    const fromto = el("span", "fromto");
    const head = el("div", "wait-head");
    head.append(kind, id, fromto);
    const body = el("div", "wait-body");
    const owing = el("div");
    const holder = el("div");
    const due = el("div");
    const hard = el("div");
    const meta = el("div", "wait-meta");
    meta.append(owing, holder, due, hard);
    node.append(head, body, meta);
    follow(id, item.msg_id);
    node.addEventListener("click", (event) => {
      if (event.target.closest("a, button") === null && bus !== null) openMessage(item.msg_id);
    });
    node._refs = { kind, label, id, fromto, body, owing, holder, due, hard };
    return node;
  }

  function updateWait(node, item, isProposal) {
    const S = bus;
    const r = node._refs;
    const now = Date.now();
    setKind(r.kind, r.label, item.kind);
    r.id.href = busHash(S.w, item.msg_id);
    text(r.id, "#" + item.msg_id);
    const to = Array.isArray(item.recipients) ? item.recipients.join(", ") : "";
    text(r.fromto, (item.sender || "") + " \u2192 " + to);
    // The status names only the start of a body; the log has it whole when the message is loaded.
    const loaded = S.byId.get(item.msg_id);
    text(r.body, (isMessage(loaded) && loaded.body) || item.body || "");
    const owing = Array.isArray(item.awaiting) ? item.awaiting : [];
    text(r.owing, owing.length === 0
      ? (isProposal ? t("wait.noVote") : t("wait.noAnswer"))
      : t(isProposal ? "wait.voteOwedBy" : "wait.answerOwedBy", { who: owing.join(", ") }));
    const holder = typeof item.holder === "string" ? item.holder : "";
    show(r.holder, holder !== "");
    text(r.holder, t("wait.heldBy", { who: holder }));
    setWhen(r.due, item.due_at, isProposal ? t("wait.voteDueAt") : t("wait.answerDueAt"),
      isProposal ? t("wait.voteOverdueSince") : t("wait.answerOverdueSince"), "late", now, isProposal ? t("wait.noVoteOverdue") : t("wait.noAnswerOverdue"));
    // "withdrawn at": the moment it will be, not something that has happened.
    setWhen(r.hard, item.hard_due_at, t("wait.withdrawnAt"), t("wait.withdrawOverdueSince"), "past", now, t("wait.neverWithdrawn"));
  }

  /** `ahead` while the moment lies before us, `behind` once it has passed, coloured by `tone`;
   * `none` when no such moment is set. */
  function setWhen(node, iso, ahead, behind, tone, now, none) {
    const t = moment(iso);
    flag(node, "late", false);
    flag(node, "past", false);
    if (t === null) return text(node, none);
    const passed = t < now;
    text(node, (passed ? behind + " " : ahead + " ") + fmtClock(t) + " \u00b7 " + fmtRel(t, now));
    attr(node, "title", fmtFull(t));
    flag(node, tone, passed);
  }

  // ---- warnings and deadlines

  function renderWarnings(count) {
    const S = bus;
    // The newest first, as the log is.
    const listed = S.messages.filter((m) => m.kind === "warning").reverse();
    sync($("#warnings"), listed, (m) => m.msg_id, makeWarning, updateWarning);
    text($("#warnings-count"), String(count));
    // The status counts every warning ever issued; the log holds only the loaded window.
    const earlier = Math.max(0, count - listed.length);
    show($("#warnings-more"), earlier > 0);
    text($("#warnings-more"), earlier === 1
      ? t("warn.earlierOne")
      : t("warn.earlierMany", { n: earlier }));
    show($("#warnings-empty"), listed.length === 0);
    text($("#warnings-empty"), count > 0
      ? t("warn.noneLoaded")
      : t("warn.noneIssued"));
  }

  function makeWarning(m) {
    const row = el("div", "rowitem click");
    const time = el("span", "t");
    const to = el("span", "to");
    const textOfBody = el("div", "text");
    const x = el("span", "x");
    x.append(to, textOfBody);
    row.append(time, x);
    row.addEventListener("click", () => {
      if (bus !== null) openMessage(m.msg_id);
    });
    row._refs = { time, to, body: textOfBody };
    return row;
  }

  function updateWarning(row, m) {
    text(row._refs.time, fmtClock(m.at));
    attr(row._refs.time, "title", fmtFull(m.at));
    text(row._refs.to, t("warn.to", { who: m.recipients.join(", ") }));
    text(row._refs.body, m.body);
  }

  function renderDeadlines() {
    const S = bus;
    // The next one first. The server sends them so; a moment that is not set waits at the end.
    const list = (Array.isArray(S.status.next_deadlines) ? S.status.next_deadlines : []).slice()
      .sort((a, b) => (moment(a.due_at) ?? Infinity) - (moment(b.due_at) ?? Infinity));
    const now = Date.now();
    sync($("#deadlines"), list,
      (d) => String(d.rule) + "|" + String(d.about) + "|" + String(d.due_at),
      makeDeadline, (node, d) => updateDeadline(node, d, now));
    text($("#deadlines-count"), String(list.length));
    show($("#deadlines-empty"), list.length === 0);
    text($("#deadlines-empty"), t("dl.empty"));
  }

  // What the reference of a deadline names, rule by rule (plan section 6.3): a member by the id of
  // its row, a message, a proposal, a probe or a package by its id, and a round by its number.
  const REF_KINDS = new Map([
    ["member.quiet", ["member"]],
    ["probe.expire", ["message"]],
    ["vote.due", ["message", "member"]],
    ["vote.hard_due", ["message"]],
    ["ask.due", ["message"]],
    ["ask.hold", ["message"]],
    ["ask.hard_due", ["message"]],
    ["offer.due", ["package", "round", "member"]],
    ["offer.hard_due", ["package", "round"]],
    ["delivery.due", ["package"]],
    ["delivery.hard_due", ["package"]],
  ]);

  function roleOfMember(S, id) {
    const members = S.status !== null && Array.isArray(S.status.members) ? S.status.members : [];
    const found = members.find((m) => String(m.id !== undefined ? m.id : m.member_id) === id);
    return found === undefined ? null : String(found.role);
  }

  /** The subject of a deadline in words, and the message or the package it can open; null for the
   * second when it names none, or when the reference is not one the page knows how to read. */
  function describeRef(S, d) {
    const ref = d.about === null || d.about === undefined ? "" : String(d.about);
    const kinds = typeof d.rule === "string" ? REF_KINDS.get(d.rule) : undefined;
    const parts = ref.split(":");
    if (kinds === undefined || parts.length !== kinds.length || parts.some((part) => !/^\d+$/.test(part))) {
      return { said: ref === "" ? "" : t("dl.about", { ref }), open: null };
    }
    const word = (kind, part) => {
      if (kind === "member") {
        const role = roleOfMember(S, part);
        return role === null ? t("dl.member", { id: part }) : role;
      }
      if (kind === "round") return t("dl.round", { id: part });
      if (kind === "package") {
        const pkg = S.packages.find((x) => x.wp_id === Number(part));
        return t("dl.package", { id: part }) + (pkg === undefined ? "" : ", " + JSON.stringify(pkg.title));
      }
      if (kinds[0] === "message" && d.rule.startsWith("vote.")) return t("dl.proposal", { id: part });
      if (d.rule === "probe.expire") return t("dl.probe", { id: part });
      return kind === "message" ? t("dl.message", { id: part }) : part;
    };
    const first = kinds[0];
    const open = first === "package" ? { wp: Number(parts[0]) } : first === "message" ? { id: Number(parts[0]) } : null;
    const said = kinds[0] === "message" && kinds[1] === "member"
      ? t("dl.voteOfOn", { member: word("member", parts[1]), proposal: word("message", parts[0]) })
      : parts.map((part, i) => word(kinds[i], part)).join(", ");
    return { said, open };
  }

  function makeDeadline() {
    const row = el("div", "rowitem deadline");
    const rule = el("span", "rule");
    const about = el("a", "about");
    const what = el("span", "what");
    const x = el("span", "x");
    x.append(rule, about, what);
    const when = el("span", "when");
    row.append(x, when);
    // A deadline about a message or a package opens it in the drawer.
    about.addEventListener("click", (event) => {
      const open = about._open;
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || open === null || bus === null) return;
      event.preventDefault();
      if (open.wp !== undefined) openPackage(open.wp);
      else openMessage(open.id);
    });
    row._refs = { rule, about, what, when };
    return row;
  }

  function updateDeadline(row, d, now) {
    const S = bus;
    const r = row._refs;
    text(r.rule, d.rule);
    // `about` is AgentHex's own reference to what the deadline concerns, shown as it stands.
    const about = d.about === null || d.about === undefined ? "" : String(d.about);
    show(r.about, about !== "");
    // What the reference names, in words; the reference itself is kept at hand.
    const subject = describeRef(S, d);
    text(r.about, subject.said);
    attr(r.about, "title", (about === "" ? "" : t("dl.refPrefix", { ref: about }))
      + (subject.open === null ? t("dl.refNotOpenable") : t("dl.refOpenable")));
    const linkable = subject.open !== null;
    if (r.about._link !== linkable) {
      r.about._link = linkable;
      if (!linkable) r.about.removeAttribute("href");
      r.about.className = "about" + (linkable ? " opens" : "");
    }
    r.about._open = subject.open;
    if (linkable) attr(r.about, "href", busHash(bus.w, subject.open.id, subject.open.wp));
    const what = typeof d.rule === "string" ? I18n.ruleLabel(d.rule) : "";
    show(r.what, what !== "");
    text(r.what, what);
    const tDue = moment(d.due_at);
    text(r.when, tDue === null ? t("dl.noTime") : fmtClock(tDue) + " \u00b7 " + fmtRel(tDue, now));
    attr(r.when, "title", fmtFull(tDue));
    // Due and not settled: the clock of AgentHex has not got to it, or is not running.
    flag(row, "late", tDue !== null && tDue < now);
  }

  // ---- the owner's commands

  function renderCommands(state) {
    const S = bus;
    // Closing is offered for an open bus only: a closing or closed bus is past it (I09).
    show($("#close-bus"), state === "open");
    $("#close-bus").disabled = Boolean(S.busy.close);
    text($("#close-bus"), S.busy.close ? t("cmd.closing") : t("cmd.closeBus"));
    text($("#close-text"), state === "closing"
      ? t("cmd.closeTextClosing")
      : state === "closed"
        ? t("cmd.closeTextClosed")
        : t("cmd.closeTextOpen"));
    // A closing bus takes no join request and a closed bus has nobody to join: a new key would be for nobody.
    show($("#rotate-key").parentElement, state === "open");
    $("#rotate-key").disabled = Boolean(S.busy.rotate);
    text($("#rotate-key"), S.busy.rotate ? t("cmd.rotating") : t("cmd.rotateKey"));
  }

  async function closeBus() {
    const S = bus;
    if (S === null) return;
    const done = await confirmDialog({
      title: t("cmd.closeDlgTitle"),
      paragraphs: [t("cmd.closeDlgP1"), t("cmd.closeDlgP2")],
      ok: t("cmd.closeDlgOk"),
    }, async () => {
      S.busy.close = true;
      try {
        return await command(S.w, ["close"]);
      } finally {
        delete S.busy.close;
      }
    });
    if (done) {
      notice(t("cmd.closeNotice"));
      if (bus === S && poller !== null) poller.kick();
    } else if (bus === S) {
      renderCommands(S.status.bus.state);
    }
  }

  async function rotateKey() {
    const S = bus;
    if (S === null) return;
    const done = await confirmDialog({
      title: t("cmd.rotateDlgTitle"),
      paragraphs: [t("cmd.rotateDlgP1"), t("cmd.rotateDlgP2")],
      ok: t("cmd.rotateDlgOk"),
    }, async () => {
      S.busy.rotate = true;
      try {
        const data = await command(S.w, ["key", "rotate"]);
        showKey(data.key, t("cmd.rotateNewKeyTitle"));
        return data;
      } finally {
        delete S.busy.rotate;
      }
    });
    if (done && bus === S && poller !== null) poller.kick();
  }

  async function ejectMember(role) {
    const S = bus;
    if (S === null) return;
    const done = await confirmDialog({
      title: t("cmd.ejectTitle", { role }),
      paragraphs: [t("cmd.ejectP1"), t("cmd.ejectP2")],
      ok: t("cmd.ejectOk", { role }),
      reason: { placeholder: t("cmd.ejectPlaceholder") },
      // The confirmation is the name of the member, given again (I26).
      type: role,
    }, async ({ reason }) => {
      S.busy["eject:" + role] = true;
      try {
        return await command(S.w, ["admin", "eject", role, "--reason", reason, "--confirm", role]);
      } finally {
        delete S.busy["eject:" + role];
      }
    });
    if (done) {
      notice(t("cmd.ejectNotice", { role }));
      if (bus === S && poller !== null) poller.kick();
    }
  }

  async function releaseOwnerLock(path) {
    const S = bus;
    if (S === null) return;
    let result;
    const done = await confirmDialog({
      title: t("cmd.releaseTitle"),
      paragraphs: [{ path }, t("cmd.releaseP2")],
      ok: t("cmd.releaseOk"),
      reason: { placeholder: t("cmd.releasePlaceholder") },
      type: path,
    }, async ({ reason }) => {
      result = await command(S.w, ["admin", "release", "--reason", reason, "--confirm=" + path, "--", path]);
    });
    if (done && bus === S) {
      notice(result.released.length > 0 ? t("cmd.releaseNotice", { path }) : t("cmd.releaseAlreadyNotice"));
      if (poller !== null) poller.kick();
    }
  }

  // ---- the settings

  function isDurationKey(key) {
    return key.startsWith("due.") || key.startsWith("hard_due.") || DURATION_KEYS.includes(key);
  }

  /** A setting as the owner reads it. */
  function describeSetting(key, value) {
    if (value === undefined || value === null) return t("set.none");
    if (typeof value === "boolean") return value ? t("set.on") : t("set.off");
    if (typeof value === "object") {
      if (typeof value.ms === "number") return typeof value.for === "string" ? value.for : fmtDur(value.ms);
      return JSON.stringify(value);
    }
    if (typeof value === "number") return isDurationKey(key) ? fmtDur(value) : String(value);
    return String(value);
  }

  /** What the text field starts from: the value as the command line takes it. */
  function settingInput(key, value) {
    if (value === undefined || value === null) return "";
    if (typeof value === "boolean") return value ? "on" : "off";
    if (typeof value === "object") {
      if (typeof value.ms === "number") return typeof value.for === "string" ? value.for : fmtDur(value.ms);
      return JSON.stringify(value);
    }
    return String(value);
  }

  function settingHint(key, value) {
    if (key === "kinds" || (typeof value === "object" && value !== null && typeof value.ms !== "number")) {
      return t("set.hintKinds");
    }
    if (isDurationKey(key) || (typeof value === "object" && value !== null)) return t("set.hintDuration");
    if (typeof value === "boolean") return t("set.hintBool");
    if (typeof value === "number") return t("set.hintNumber");
    return "";
  }

  function settingList(settings) {
    const lines = Object.keys(settings).map((key) => ({ key, value: settings[key] }));
    const kinds = settings.kinds !== null && typeof settings.kinds === "object" ? settings.kinds : {};
    for (const kind of Object.keys(kinds)) {
      const entry = kinds[kind];
      if (entry === null || typeof entry !== "object" || entry.reply !== true) continue;
      // The deadline of a kind is a setting of its own (D51) and has no initial value. A kind
      // that owes a reply gets its two lines when they are not listed, so that they can be given here.
      for (const head of ["due.", "hard_due."]) {
        if (!(head + kind in settings)) lines.push({ key: head + kind, value: undefined });
      }
    }
    return lines;
  }

  function renderSettings() {
    const S = bus;
    const settings = S.status.settings;
    sync($("#settings"), settings !== null && typeof settings === "object" ? settingList(settings) : [],
      (line) => line.key, makeSetting, updateSetting);
  }

  function makeSetting(line) {
    const node = el("div", "setting");
    const key = el("span", "key", line.key);
    const value = el("span", "val");
    const change = el("button", "change btn small quiet", t("set.change"));
    change.type = "button";
    const view = el("div", "line");
    view.append(key, value, change);
    const input = el("input", "mono");
    input.type = "text";
    input.spellcheck = false;
    input.autocomplete = "off";
    const save = el("button", "save btn small primary", t("set.save"));
    save.type = "button";
    const cancel = el("button", "cancel btn small", t("dlg.cancel"));
    cancel.type = "button";
    const row = el("div", "row");
    row.append(input, save, cancel);
    const hint = el("div", "hint");
    const error = el("div", "form-error");
    const editor = el("div", "editor");
    editor.append(row, hint, error);
    node.append(view, editor);
    change.addEventListener("click", () => editSetting(line.key));
    cancel.addEventListener("click", cancelSetting);
    save.addEventListener("click", () => saveSetting(line.key));
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") saveSetting(line.key);
    });
    node._refs = { value, change, cancel, editor, input, save, hint, error };
    return node;
  }

  function updateSetting(node, line) {
    const S = bus;
    const r = node._refs;
    const value = Object.hasOwn(S.overrides, line.key) ? S.overrides[line.key].value : line.value;
    const shown = describeSetting(line.key, value);
    text(r.value, shown);
    flag(r.value, "unset", line.value === undefined || line.value === null);
    attr(r.value, "title", typeof value === "object" && value !== null ? JSON.stringify(value, null, 2) : shown);
    text(r.change, t("set.change"));
    text(r.cancel, t("dlg.cancel"));
    const editing = S.edit !== null && S.edit.key === line.key;
    show(r.editor, editing);
    show(r.change, !editing);
    if (editing) {
      const busy = Boolean(S.busy["set:" + line.key]);
      r.save.disabled = busy;
      text(r.save, busy ? t("set.saving") : t("set.save"));
      text(r.hint, settingHint(line.key, line.value));
    }
  }

  function settingLine(key) {
    const settings = bus.status.settings;
    return settingList(settings !== null && typeof settings === "object" ? settings : {}).find((x) => x.key === key);
  }

  function editSetting(key) {
    const S = bus;
    if (S === null || S.busy["set:" + key]) return;
    cancelSetting();
    const node = $("#settings")._keyed.get(key);
    if (node === undefined) return;
    const line = settingLine(key);
    const r = node._refs;
    S.edit = { key, input: r.input };
    r.input.value = settingInput(key, line === undefined ? undefined : line.value);
    text(r.hint, settingHint(key, line === undefined ? undefined : line.value));
    text(r.error, "");
    renderSettings();
    r.input.focus();
    r.input.select();
  }

  function cancelSetting() {
    const S = bus;
    if (S === null || S.edit === null) return;
    S.edit = null;
    renderSettings();
  }

  async function saveSetting(key) {
    const S = bus;
    if (S === null || S.edit === null || S.edit.key !== key || S.busy["set:" + key]) return;
    const value = S.edit.input.value.trim();
    const node = $("#settings")._keyed.get(key);
    if (value === "") {
      text(node._refs.error, t("set.needValue"));
      S.edit.input.focus();
      return;
    }
    S.busy["set:" + key] = true;
    renderSettings();
    try {
      const data = await command(S.w, ["config", "set", key, value]);
      if (bus !== S) return;
      // Shown at once, until an answer really has it: one that left AgentHex before the change
      // must not put the old value back for a moment.
      S.overrides[key] = { value: data.value, at: Date.now() };
      S.edit = null;
      notice(t("set.savedNotice", { key, val: describeSetting(key, data.value) }));
      if (poller !== null) poller.kick();
    } catch (err) {
      if (bus !== S) return;
      // Said in words, and the field goes back to what the setting is.
      const fresh = $("#settings")._keyed.get(key);
      if (fresh !== undefined) {
        const line = settingLine(key);
        text(fresh._refs.error, describeError(err));
        fresh._refs.input.value = settingInput(key, line === undefined ? undefined : line.value);
        fresh._refs.input.focus();
      }
    } finally {
      delete S.busy["set:" + key];
      if (bus === S) renderSettings();
    }
  }

  // ---- packages and locks

  const textOf = (value) => (value === undefined || value === null ? "" : String(value));

  function memberState(role) {
    const members = bus !== null && bus.status !== null && Array.isArray(bus.status.members) ? bus.status.members : [];
    const found = members.find((m) => m.role === role);
    return found === undefined ? "" : String(found.state);
  }

  // A member that is unreachable keeps what it holds, locks and all, until it returns or a
  // successor takes its place: that is what the owner will want to see first.
  const isLost = (role) => role !== null && memberState(role) === "unreachable";

  function takePackages(status) {
    const S = bus;
    S.packages = (Array.isArray(status.packages) ? status.packages : []).map((p) => ({
      wp_id: Number(p.wp_id),
      title: textOf(p.title),
      spec: textOf(p.spec),
      state: textOf(p.state),
      requester: textOf(p.requester),
      named: Array.isArray(p.named) ? p.named.map(String) : [],
      assignee: textOf(p.assignee) === "" ? null : textOf(p.assignee),
      round: Number(p.round) || 0,
      note: p.note !== null && typeof p.note === "object"
        ? { text: textOf(p.note.text), by: textOf(p.note.by) === "" ? null : textOf(p.note.by), at: moment(p.note.at) }
        : null,
      delivery: moment(p.delivery_time),
      paths: (Array.isArray(p.paths) ? p.paths : []).map((x) => ({ path: textOf(x.path), locked: x.locked === true })),
      history: (Array.isArray(p.history) ? p.history : []).map((h) => ({ at: moment(h.at), event: textOf(h.event), who: textOf(h.who) === "" ? null : textOf(h.who) })),
    }));
    S.locks = (Array.isArray(status.locks) ? status.locks : []).map((l) => ({
      path: textOf(l.path),
      wp_id: Number(l.wp_id),
      title: textOf(l.title),
      assignee: textOf(l.assignee) === "" ? null : textOf(l.assignee),
      claimed: moment(l.claimed_at),
    }));
    renderPackages();
  }

  function renderPackages() {
    const S = bus;
    const packages = S.packages;
    sync($("#packages-body"), packages, (p) => p.wp_id, makePackageRow, updatePackageRow);
    sync($("#locks"), S.locks, (l) => l.path, makeLock, updateLock);
    text($("#packages-count"), String(packages.length));
    text($("#locks-count"), String(S.locks.length));
    show($("#packages-table"), packages.length > 0);
    show($("#packages-empty"), packages.length === 0);
    text($("#packages-empty"), t("pkg.empty"));
    show($("#locks-empty"), S.locks.length === 0);
    text($("#locks-empty"), t("locks.empty"));
  }

  function makePackageRow(p) {
    const tr = el("tr");
    const number = el("span", "id");
    const cellNumber = el("td", "t");
    cellNumber.append(number);
    const title = el("div", "title");
    const note = el("div", "note");
    const cellTitle = el("td", "pkg-title");
    cellTitle.append(title, note);
    const pillLabel = el("span");
    const pill = el("span", "pill");
    pill.append(el("span", "dot"), pillLabel);
    const waits = el("span", "waits");
    const cellState = el("td", "pkg-state");
    cellState.append(pill, waits);
    const requester = el("td", "mono who");
    const holder = el("td", "who");
    const delivery = el("td", "t delivery");
    tr.append(cellNumber, cellTitle, cellState, requester, holder, delivery);
    tr.addEventListener("click", (event) => {
      if (event.target.closest("a, button") === null && bus !== null) openPackage(p.wp_id);
    });
    tr._refs = { number, title, note, pill, pillLabel, waits, requester, holder, delivery };
    return tr;
  }

  function updatePackageRow(tr, p) {
    const S = bus;
    const r = tr._refs;
    const now = Date.now();
    const lost = isLost(p.assignee);
    // The delivery time is the assignee's own estimate. Once it has passed the assignee has been
    // warned once; at the hard deadline the package returns to open.
    const late = p.delivery !== null && p.delivery < now;
    text(r.number, "#" + p.wp_id);
    text(r.title, p.title);
    show(r.note, p.note !== null);
    text(r.note, p.note === null ? "" : (p.note.text === "" ? "" : flatten(p.note.text) + " \u2014 ")
      + (p.note.by === null ? t("pkg.noted") : t("pkg.notedBy", { who: p.note.by })));
    setPill(r.pill, r.pillLabel, p.state, "pkg-");
    flag(r.pill, "lost", lost);
    text(r.waits, I18n.packageWaitLabel(p.state));
    text(r.requester, p.requester);
    text(r.holder, p.assignee !== null
      ? (lost ? t("drawer.heldByUnreachable", { who: p.assignee }) : t("drawer.heldBy", { who: p.assignee }))
      : p.state === "open"
        ? (p.named.length > 0 ? t("pkg.anyMemberNamed", { who: p.named.join(", ") }) : t("pkg.anyMember"))
        : (p.named.length > 0 ? t("drawer.namedTo", { who: p.named.join(", ") }) : t("pkg.nobodyNamed")));
    flag(r.holder, "held", p.assignee !== null);
    const tone = p.delivery === null ? "none" : late ? "late" : "";
    if (r.delivery._tone !== tone) {
      r.delivery._tone = tone;
      r.delivery.className = "t delivery" + (tone === "" ? "" : " " + tone);
    }
    text(r.delivery, p.delivery === null
      ? t("pkg.deliveryNone")
      : t(late ? "pkg.deliveryLate" : "pkg.deliveryBy", { clock: fmtClock(p.delivery), rel: fmtRel(p.delivery, now) }));
    attr(r.delivery, "title", p.delivery === null ? t("pkg.deliveryTitleNone")
      : late ? t("pkg.deliveryTitleLate")
      : t("pkg.deliveryTitleSet", { when: fmtFull(p.delivery) }));
    // Easy to spot: a package whose delivery time has passed, and one held by a member that is
    // unreachable.
    flag(tr, "late", late);
    flag(tr, "lost", lost);
    flag(tr, "sel", S.drawer.wp === p.wp_id);
  }

  function makeLock(l) {
    const row = el("div", "lock");
    const path = el("div", "p mono");
    const meta = el("div", "m");
    const details = el("div", "lock-details");
    details.append(path, meta);
    const release = el("button", "btn small quiet lock-release", t("locks.release"));
    release.type = "button";
    attr(release, "aria-label", t("locks.releaseAria", { path: l.path }));
    release.addEventListener("click", (event) => {
      event.stopPropagation();
      releaseOwnerLock(l.path);
    });
    row.append(details, release);
    row.addEventListener("click", () => {
      if (bus !== null) openPackage(row._refs.wpId);
    });
    row._refs = { path, meta, release, wpId: l.wp_id };
    return row;
  }

  function updateLock(row, l) {
    const lost = isLost(l.assignee);
    row._refs.wpId = l.wp_id;
    text(row._refs.path, l.path);
    text(row._refs.meta, "#" + l.wp_id + " " + l.title + " \u00b7 "
      + (l.assignee === null ? t("locks.heldByNobody") : (lost ? t("drawer.heldByUnreachable", { who: l.assignee }) : t("drawer.heldBy", { who: l.assignee }))));
    text(row._refs.release, t("locks.release"));
    attr(row._refs.release, "aria-label", t("locks.releaseAria", { path: l.path }));
    attr(row._refs.path, "title", l.path);
    attr(row, "title", (l.claimed === null ? "" : t("locks.claimedAt", { when: fmtFull(l.claimed) })) + t("locks.clickOpen"));
    flag(row, "lost", lost);
  }

  function renderLog() {
    const S = bus;
    if (S === null) return;
    const all = S.messages;
    for (const m of all) {
      S.seen.kinds.add(m.kind);
      if (m.tag !== null) S.seen.tags.add(m.tag);
      S.seen.roles.add(m.sender);
      for (const who of m.recipients) S.seen.roles.add(who);
    }
    // One row for every message that is loaded, the newest first, kept whether or not the filters
    // show it: a filter hides rows and shows them again, and never rebuilds them.
    sync($("#log-body"), all.slice().reverse(), (m) => m.msg_id, makeRow, updateRow);
    applyFilters();
    renderLogFoot(S, all.length);
    fillSelect($("#f-role"), t("log.everyRole"), S.seen.roles, rosterRoles());
    fillSelect($("#f-kind"), t("log.everyKind"), S.seen.kinds, kindsInUse(), I18n.kindLabel);
    fillSelect($("#f-tag"), t("log.everyTag"), S.seen.tags, new Set());
    // The timeline is not drawn here: no filter changes it. It is drawn when the messages or the
    // members change (in busWork), and when the drawer marks a message or stops marking it.
  }

  /** Hide the rows the filters leave out and show the others, and say how many are shown. This is
   * all a filter costs: no row is made again, and what the last answer put in a row still holds. */
  function applyFilters() {
    const S = bus;
    if (S === null) return;
    const f = S.filters;
    const wanted = f.q.trim().toLowerCase();
    const total = S.messages.length;
    let shown = 0;
    for (const row of $("#log-body").children) {
      const m = row._message;
      const on = m !== undefined
        && (f.role === "" || m.sender === f.role || m.recipients.includes(f.role))
        && (f.kind === "" || m.kind === f.kind)
        && (f.tag === "" || m.tag === f.tag)
        && (wanted === "" || m.body.toLowerCase().includes(wanted));
      if (on) shown++;
      // Written only where it changes: an answer that changes nothing hides and shows nothing.
      if (row.hidden === on) {
        row.hidden = !on;
        // updateRow passed this row over while it was hidden; it is shown now.
        if (on) updateRow(row, m);
      }
    }
    text($("#log-count"), shown === total ? String(total) : shown + " / " + total);
    show($("#log-empty"), shown === 0);
    text($("#log-empty"), total === 0
      ? (S.loaded ? t("log.emptyNone") : t("panel.loading"))
      : t("log.emptyFiltered"));
  }

  function renderLogFoot(S, total) {
    show($("#log-foot"), total > 0);
    const button = $("#log-more");
    show(button, !S.complete);
    button.disabled = S.loading;
    text(button, S.loading ? t("panel.loading") : t("log.loadMore"));
    const key = S.complete
      ? (total === 1 ? "log.footAllOne" : "log.footAllMany")
      : (total === 1 ? "log.footNewestOne" : "log.footNewestMany");
    text($("#log-foot-text"), t(key, { n: total }));
  }

  function rosterRoles() {
    const members = bus !== null && bus.status !== null && Array.isArray(bus.status.members) ? bus.status.members : [];
    return new Set(members.map((m) => String(m.role)));
  }

  /** The kinds the members may use, from the settings: the filter offers them before a message of
   * such a kind has been sent. */
  function kindsInUse() {
    const settings = bus !== null && bus.status !== null ? bus.status.settings : null;
    const kinds = settings !== null && settings.kinds !== null && typeof settings.kinds === "object" ? settings.kinds : {};
    return new Set(Object.keys(kinds));
  }

  /** Refill a filter's choices, and only when they changed: an open dropdown stays open. A choice
   * that was met once stays listed, so that a filter keeps meaning the same thing. */
  function fillSelect(select, label, seen, extra, labelOf = null) {
    const values = Array.from(new Set(Array.from(seen).concat(Array.from(extra)))).sort();
    const lang = I18n.getLang();
    const before = select._values;
    const sameValues = before !== undefined && before.length === values.length && before.every((v, i) => v === values[i]);
    if (sameValues && select._lang === lang) return;
    select._values = values;
    select._lang = lang;
    sync(select, [""].concat(values), (v) => v, (v) => new Option(v === "" ? label : (labelOf ? labelOf(v) : v), v),
      (opt, v) => {
        const want = v === "" ? label : (labelOf ? labelOf(v) : v);
        if (opt.text !== want) opt.text = want;
      });
  }

  function makeRow(m) {
    const tr = el("tr");
    const clock = el("div", "clock");
    const number = el("div", "id");
    const time = el("td", "t");
    time.append(clock, number);
    const colour = el("span", "kc");
    const label = el("span", "kl");
    const kind = el("span", "kind");
    kind.append(colour, label);
    const cellKind = el("td");
    cellKind.append(kind);
    const from = el("span", "from");
    const to = el("span", "to");
    const cellFromTo = el("td", "fromto");
    cellFromTo.append(from, el("span", "arrow", "\u2192"), to);
    const reply = el("a", "reply");
    const tag = el("span", "badge");
    const outcome = el("span", "badge outcome");
    const words = el("span", "s");
    const cellBody = el("td", "subj");
    cellBody.append(reply, tag, outcome, words);
    const rc = el("span", "rc");
    const cellMarks = el("td");
    cellMarks.append(rc);
    tr.append(time, cellKind, cellFromTo, cellBody, cellMarks);
    follow(reply, () => reply._to);
    tr.addEventListener("click", (event) => {
      if (event.target.closest("a, button") === null && bus !== null) openMessage(m.msg_id);
    });
    tr._refs = { time, clock, number, kind, label, from, to, reply, tag, outcome, words, rc };
    return tr;
  }

  function updateRow(tr, m) {
    // A row that the filters hide is brought up to date when they show it again, and not at
    // every answer: applyFilters does it then.
    tr._message = m;
    if (tr.hidden) return;
    const S = bus;
    const r = tr._refs;
    flag(tr, "sys", m.sender === SYSTEM);
    flag(tr, "sel", S.drawer.id === m.msg_id);
    text(r.clock, fmtClock(m.at));
    text(r.number, "#" + m.msg_id);
    attr(r.time, "title", fmtFull(m.at));
    setKind(r.kind, r.label, m.kind);
    text(r.from, m.sender);
    text(r.to, m.recipients.join(", "));
    show(r.reply, m.reply_to !== null);
    r.reply._to = m.reply_to;
    if (m.reply_to !== null) {
      r.reply.href = busHash(S.w, m.reply_to);
      text(r.reply, "\u21b3 " + m.reply_to);
      attr(r.reply, "title", t("log.openParentTitle", { id: m.reply_to }));
    }
    show(r.tag, m.tag !== null);
    text(r.tag, m.tag === null ? "" : m.tag);
    show(r.outcome, m.outcome !== null);
    text(r.outcome, I18n.outcomeLabel(m.outcome));
    if (r.outcome._name !== m.outcome) {
      r.outcome._name = m.outcome;
      r.outcome.className = "badge outcome" + (m.outcome === null ? "" : " o-" + m.outcome);
    }
    text(r.words, flatten(m.body));
    // One mark per recipient, in the order of the recipients: filled once acknowledged, hollow
    // while it is not, with the verdict where the receipt is a vote, and under the first letters
    // of the recipient's role, so that a message to several is read mark by mark.
    const short = shortNames(m.recipients);
    sync(r.rc, m.recipients.map((who, i) => ({ who, short: short[i], ack: m.acks[who] })),
      (x) => x.who, () => makeMark(false, true), updateMark);
  }

  /** For each role the shortest start that tells it from the others in the same list. */
  function shortNames(roles) {
    return roles.map((role, i) => {
      let n = 1;
      const clashing = (j) => j !== i && roles[j].length >= n && roles[j].slice(0, n) === role.slice(0, n);
      while (n < role.length && roles.some((unused, j) => clashing(j))) n += 1;
      return role.slice(0, n);
    });
  }

  /** A receipt. In the table the mark stands alone, with the first letters of the recipient's
   * role: the recipients are named, in the same order, in the column beside it. In the drawer the
   * mark carries the role itself. `word` says whether the verdict is spelled out beside the mark;
   * where it is not, the line under it says it. */
  function makeMark(named, word) {
    const mark = el("span", "mark" + (named ? " chip" : ""));
    mark.append(el("i"));
    if (named) mark.append(el("span", "who"));
    else mark.append(el("span", "short"));
    mark.append(el("b"));
    mark._named = named;
    mark._word = word;
    return mark;
  }

  function updateMark(mark, { who, ack, short }) {
    const has = ack !== null && typeof ack === "object";
    const verdict = has && (ack.verdict === "accept" || ack.verdict === "reject") ? ack.verdict : "";
    const state = verdict === "" ? (has ? "ok" : "wait") : verdict;
    if (mark._state !== state) {
      mark._state = state;
      mark.className = "mark " + state + (mark._named ? " chip" : "");
    }
    text(mark.childNodes[1], mark._named ? who : (short === undefined ? "" : short));
    const verdictWord = verdict === "accept" ? t("ack.verdictAccept") : verdict === "reject" ? t("ack.verdictReject") : "";
    text(mark.lastChild, mark._word ? verdictWord : "");
    const when = has && typeof ack.acked_at === "string" ? moment(ack.acked_at) : null;
    const note = has && typeof ack.note === "string" && ack.note !== "" ? ack.note : "";
    let said = who + " \u2014 ";
    if (verdict === "accept") said += t("ack.accepted");
    else if (verdict === "reject") said += t("ack.rejected");
    else if (has) said += t("ack.acknowledged");
    else said += t("ack.notYet");
    if (when !== null) said += t("ack.at", { when: fmtFull(when) });
    if (note !== "") said += " \u00b7 " + note;
    attr(mark, "title", said);
  }

  // ---- the timeline

  function toLocalInputValue(ms) {
    if (ms === null || !Number.isFinite(ms)) return "";
    const d = new Date(ms);
    return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate())
      + "T" + pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
  }

  function fromLocalInputValue(str) {
    if (typeof str !== "string" || str.trim() === "") return null;
    const ms = Date.parse(str);
    return Number.isFinite(ms) ? ms : null;
  }

  /** How much of the future a live window shows to the right of `now` for `before` before it (D82, I91). */
  function timelineHeadroom(before) {
    const past = Math.max(0, before);
    return Math.min(Math.round(past * TIMELINE_FUTURE_SHARE / (1 - TIMELINE_FUTURE_SHARE)), TIMELINE_FUTURE_MAX);
  }

  /** The visible window. A live scale (every one but `custom`) ends at `now` plus a headroom
   * that depends on the scale alone: `now` keeps its place however busy periods come and go,
   * and the dashed part of an active busy longer than the headroom is cut at the right edge. */
  function timelineBounds(S, events, now, busySpans = []) {
    let first = null;
    let last = null;
    for (const m of events) {
      if (m.at === null) continue;
      if (first === null || m.at < first) first = m.at;
      if (last === null || m.at > last) last = m.at;
    }
    // The last moment is the latest that has happened: the declared end of a busy period
    // lies ahead of `now` and does not widen the window.
    for (const b of busySpans) {
      if (b.start === null || b.until === null) continue;
      if (first === null || b.start < first) first = b.start;
      const tail = b.end !== null ? b.end : Math.min(now, b.until);
      if (last === null || tail > last) last = tail;
    }
    const scale = S.tl.scale;
    if (scale === "all") {
      const t0 = first === null ? now - MINUTE : first;
      const t1 = Math.max(now + timelineHeadroom(now - t0), t0 + MINUTE);
      return { t0, t1, first, last };
    }
    if (scale in TIMELINE_SPANS) {
      // The scale's span is what is shown before `now`; the headroom is added beyond it.
      const span = TIMELINE_SPANS[scale];
      return { t0: now - span, t1: now + timelineHeadroom(span), first, last };
    }
    // Custom scale: use saved bounds if valid, otherwise default to a 1h window around the latest event.
    if (S.tl.from !== null && S.tl.to !== null && S.tl.to > S.tl.from) {
      return { t0: S.tl.from, t1: S.tl.to, first, last };
    }
    const anchor = last !== null ? Math.max(last + 5000, now) : now;
    const t0 = anchor - HOUR;
    return { t0, t1: anchor, first, last };
  }

  function syncCustomInputs(S, t0, t1, force = false) {
    const fromInput = $("#tl-from");
    const toInput = $("#tl-to");
    if (fromInput === null || toInput === null) return;
    // Polls keep the applied range unchanged. Preserve both drafts even after
    // focus moves between inputs; explicit range/scale actions replace them.
    const inputs = S.tl.inputs;
    if (!force && inputs && inputs.from === t0 && inputs.to === t1) return;
    S.tl.inputs = { from: t0, to: t1 };
    fromInput.value = toLocalInputValue(t0);
    toInput.value = toLocalInputValue(t1);
  }

  function setTimelineScale(S, scale, customFrom, customTo) {
    if (!TIMELINE_SCALES.includes(scale)) return;
    S.tl.scale = scale;
    S.tl.error = "";
    if (scale === "custom") {
      if (typeof customFrom === "number" && typeof customTo === "number" && customTo > customFrom) {
        S.tl.from = customFrom;
        S.tl.to = customTo;
      } else if (S.tl.from === null || S.tl.to === null || S.tl.to <= S.tl.from) {
        const now = Date.now();
        const { t0, t1 } = timelineBounds({ tl: { scale: "all", from: null, to: null } }, S.timeline, now, S.timelineBusy);
        S.tl.from = t0;
        S.tl.to = t1;
      }
      syncCustomInputs(S, S.tl.from, S.tl.to, true);
    }
    saveTimelineResume(S);
    renderTimeline();
  }

  function bindTimelineControls(S) {
    const controls = $("#timeline-controls");
    if (controls === null) return;
    for (const btn of controls.querySelectorAll(".tl-scale")) {
      btn.addEventListener("click", () => {
        if (bus !== S) return;
        const nextScale = btn.dataset.scale;
        if (nextScale === "custom") {
          // Seed custom inputs from the currently visible window so the transition is seamless.
          const cur = timelineBounds(S, S.timeline, Date.now(), S.timelineBusy);
          setTimelineScale(S, "custom", S.tl.from !== null && S.tl.to !== null ? S.tl.from : cur.t0,
            S.tl.from !== null && S.tl.to !== null ? S.tl.to : cur.t1);
        } else {
          setTimelineScale(S, nextScale);
        }
      });
    }
    const applyCustom = () => {
      if (bus !== S) return;
      const from = fromLocalInputValue($("#tl-from").value);
      const to = fromLocalInputValue($("#tl-to").value);
      if (from === null || to === null || to <= from) {
        S.tl.error = t("tl.invalidRange");
        renderTimeline();
        return;
      }
      setTimelineScale(S, "custom", from, to);
    };
    $("#tl-apply").addEventListener("click", applyCustom);
    for (const id of ["#tl-from", "#tl-to"]) {
      $(id).addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          applyCustom();
        }
      });
    }
    const pan = (dir) => {
      if (bus !== S) return;
      const { t0, t1 } = timelineBounds(S, S.timeline, Date.now(), S.timelineBusy);
      const shift = Math.max(1000, Math.round((t1 - t0) * 0.5)) * dir;
      setTimelineScale(S, "custom", t0 + shift, t1 + shift);
    };
    $("#tl-pan-left").addEventListener("click", () => pan(-1));
    $("#tl-pan-right").addEventListener("click", () => pan(1));
    $("#tl-show-all").addEventListener("click", () => {
      if (bus !== S) return;
      setTimelineScale(S, "all");
    });
    $("#tl-jump-latest").addEventListener("click", () => {
      if (bus !== S) return;
      const now = Date.now();
      const { t0, t1, last } = timelineBounds(S, S.timeline, now, S.timelineBusy);
      if (last === null) {
        setTimelineScale(S, "all");
        return;
      }
      const span = S.tl.scale in TIMELINE_SPANS ? TIMELINE_SPANS[S.tl.scale] : Math.max(MINUTE, t1 - t0);
      const pad = Math.min(Math.round(span * 0.1), 30000);
      setTimelineScale(S, "custom", last - span + pad, last + pad);
    });
    renderTimelineControls(S, null, null, 0);
  }

  function renderTimelineControls(S, t0, t1, total) {
    const controls = $("#timeline-controls");
    if (controls === null) return;
    for (const btn of controls.querySelectorAll(".tl-scale")) {
      const on = btn.dataset.scale === S.tl.scale;
      flag(btn, "on", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    }
    const isCustom = S.tl.scale === "custom";
    show($("#timeline-custom"), isCustom);
    if (isCustom && t0 !== null && t1 !== null) {
      syncCustomInputs(S, t0, t1);
    }
    const note = $("#timeline-range-note");
    if (note !== null) {
      if (S.tl.error) {
        text(note, S.tl.error);
        flag(note, "err", true);
      } else {
        flag(note, "err", false);
        text(note, total > 0 ? t("tl.dragHint") : "");
      }
    }
  }

  /** Split a busy span into visible solid (elapsed) and dashed (planned remaining) segments (D78). */
  function busyBarSegments(span, now, t0, t1) {
    if (span.start === null || span.until === null) return null;
    const active = span.end === null && now < span.until;
    const solidStart = span.start;
    const solidEnd = span.end !== null ? span.end : Math.min(now, span.until);
    const clip = (a, b, allowPoint) => {
      if (b < a) return null;
      if (b === a) {
        if (!allowPoint || a < t0 || a > t1) return null;
        return { from: a, to: b };
      }
      if (b <= t0 || a >= t1) return null;
      return { from: Math.max(t0, a), to: Math.min(t1, b) };
    };
    const solid = clip(solidStart, solidEnd, !active);
    const planned = active ? clip(Math.max(span.start, now), span.until, false) : null;
    if (solid === null && planned === null) return null;
    return { solid, planned, active };
  }

  /** One lane for each member on the bus, then one for each sender or busy role no longer on it,
   * and one for the System at the end. Counts reflect the currently visible time window. */
  function timelineLanes(S, visible, visibleBusy = []) {
    const lanes = [];
    const index = new Map();
    const counts = new Map();
    for (const m of visible) {
      counts.set(m.sender, (counts.get(m.sender) || 0) + 1);
    }
    const add = (key, cls) => {
      if (index.has(key)) return;
      index.set(key, lanes.length);
      lanes.push({ key, cls, count: counts.get(key) || 0 });
    };
    const members = S.status !== null && Array.isArray(S.status.members) ? S.status.members : [];
    for (const m of members) {
      const cls = m.state === "unreachable" ? "unreachable"
        : (m.busy !== null && typeof m.busy === "object" ? "busy" : "present");
      add(String(m.role), cls);
    }
    let system = false;
    for (const m of visible) {
      if (m.sender === SYSTEM) system = true;
      else add(m.sender, index.has(m.sender) ? lanes[index.get(m.sender)].cls : "left");
    }
    for (const item of visibleBusy) {
      const role = item.span.role;
      if (role && role !== SYSTEM) add(role, index.has(role) ? lanes[index.get(role)].cls : "left");
    }
    if (system) add(SYSTEM, "system");
    return lanes;
  }

  function renderTimelineLegend(messages, visibleBusy = []) {
    const legend = $("#timeline-legend");
    if (legend === null) return;
    const hasBusy = visibleBusy.length > 0;
    const hasPlanned = visibleBusy.some((item) => item.seg.planned !== null);
    show(legend, messages.length > 0 || hasBusy);
    if (messages.length === 0 && !hasBusy) return;

    const seen = new Set();
    for (const m of messages) seen.add(m.kind);
    const kinds = Array.from(seen).sort((a, b) => {
      const ia = KNOWN_KINDS.indexOf(a);
      const ib = KNOWN_KINDS.indexOf(b);
      if (ia !== -1 && ib !== -1) return ia - ib;
      if (ia !== -1) return -1;
      if (ib !== -1) return 1;
      return a.localeCompare(b);
    });

    let kindsWrap = legend._kinds;
    if (kindsWrap === undefined) {
      kindsWrap = legend._kinds = el("div", "tl-kinds");
      const statesWrap = legend._states = el("div", "tl-states");
      const acked = el("span", "tl-state-item");
      const ackedDot = el("span", "tl-sample full");
      const ackedText = el("span");
      acked.append(ackedDot, ackedText);
      const pending = el("span", "tl-state-item");
      const pendingDot = el("span", "tl-sample");
      const pendingText = el("span");
      pending.append(pendingDot, pendingText);
      const busyItem = el("span", "tl-state-item");
      const busyBar = el("span", "tl-sample-bar");
      const busyText = el("span");
      busyItem.append(busyBar, busyText);
      const plannedItem = el("span", "tl-state-item");
      const plannedBar = el("span", "tl-sample-bar planned");
      const plannedText = el("span");
      plannedItem.append(plannedBar, plannedText);
      statesWrap.append(acked, pending, busyItem, plannedItem);
      legend._acked = acked;
      legend._pending = pending;
      legend._ackedText = ackedText;
      legend._pendingText = pendingText;
      legend._busyItem = busyItem;
      legend._busyText = busyText;
      legend._plannedItem = plannedItem;
      legend._plannedText = plannedText;
      legend.append(kindsWrap, statesWrap);
    }
    show(legend._acked, messages.length > 0);
    show(legend._pending, messages.length > 0);
    text(legend._ackedText, t("tl.acked"));
    text(legend._pendingText, t("tl.pending"));
    show(legend._busyItem, hasBusy);
    text(legend._busyText, t("tl.busy"));
    show(legend._plannedItem, hasPlanned);
    text(legend._plannedText, t("tl.busyPlanned"));

    sync(kindsWrap, kinds, (k) => k, (k) => {
      const item = el("span", "tl-key " + kindClass(k));
      const dot = el("span", "tl-swatch");
      const label = el("span");
      item.append(dot, label);
      item._label = label;
      return item;
    }, (item, k) => {
      text(item._label, I18n.kindLabel(k));
    });
  }

  function attachTimelineBrush(svg) {
    const bg = svg._brushBg;
    const sel = svg._brushSel;
    const label = svg._brushLabel;
    let drag = null;

    const toSvgX = (clientX) => {
      const rect = svg.getBoundingClientRect();
      const geom = svg._geom;
      if (!rect.width || !geom) return 0;
      const raw = ((clientX - rect.left) / rect.width) * geom.W;
      return Math.max(geom.plotLeft, Math.min(geom.plotRight, raw));
    };

    const updateBox = (x0, x1) => {
      const geom = svg._geom;
      const left = Math.min(x0, x1);
      const width = Math.abs(x1 - x0);
      attr(sel, "x", left.toFixed(1));
      attr(sel, "y", geom.TOP - 4);
      attr(sel, "width", width.toFixed(1));
      attr(sel, "height", geom.H - geom.TOP - 4);
      const tA = geom.t0 + ((left - geom.plotLeft) / (geom.plotRight - geom.plotLeft)) * (geom.t1 - geom.t0);
      const tB = geom.t0 + ((left + width - geom.plotLeft) / (geom.plotRight - geom.plotLeft)) * (geom.t1 - geom.t0);
      const mid = left + width / 2;
      attr(label, "x", Math.max(geom.plotLeft + 48, Math.min(geom.plotRight - 48, mid)).toFixed(1));
      attr(label, "y", geom.TOP + 12);
      text(label, fmtClock(tA) + " \u2013 " + fmtClock(tB));
    };

    const endDrag = (commit, clientX) => {
      if (drag === null) return;
      const startX = drag.x0;
      const pointerId = drag.pointerId;
      const target = drag.target;
      drag = null;
      flag(svg, "brushing", false);
      show(sel, false);
      show(label, false);
      try { target.releasePointerCapture(pointerId); } catch {}
      if (!commit || bus === null || !svg._geom) return;
      const endX = toSvgX(clientX);
      if (Math.abs(endX - startX) < 8) return;
      const geom = svg._geom;
      const left = Math.min(startX, endX);
      const right = Math.max(startX, endX);
      const frac0 = (left - geom.plotLeft) / (geom.plotRight - geom.plotLeft);
      const frac1 = (right - geom.plotLeft) / (geom.plotRight - geom.plotLeft);
      const from = Math.round(geom.t0 + frac0 * (geom.t1 - geom.t0));
      const to = Math.max(from + 1000, Math.round(geom.t0 + frac1 * (geom.t1 - geom.t0)));
      setTimelineScale(bus, "custom", from, to);
    };

    const targets = svg._busy ? [bg, svg._busy] : [bg];
    for (const target of targets) {
      target.addEventListener("pointerdown", (event) => {
        if (event.button !== 0 || !svg._geom) return;
        event.preventDefault();
        const x0 = toSvgX(event.clientX);
        drag = { x0, pointerId: event.pointerId, target };
        try { target.setPointerCapture(event.pointerId); } catch {}
        flag(svg, "brushing", true);
        show(sel, true);
        show(label, true);
        updateBox(x0, x0);
      });
      target.addEventListener("pointermove", (event) => {
        if (drag === null) return;
        updateBox(drag.x0, toSvgX(event.clientX));
      });
      target.addEventListener("pointerup", (event) => endDrag(true, event.clientX));
      target.addEventListener("pointercancel", () => endDrag(false, 0));
    }
  }

  function renderTimeline() {
    const S = bus;
    if (S === null) return;
    const wrap = $("#timeline");
    const allEvents = S.timeline;
    const allBusy = S.timelineBusy;
    const total = allEvents.length;
    const countNode = $("#timeline-count");
    const now = Date.now();
    const { t0, t1, last } = timelineBounds(S, allEvents, now, allBusy);
    const visible = total === 0
      ? []
      : allEvents.filter((m) => m.at !== null && m.at >= t0 && m.at <= t1);
    const visibleBusy = [];
    for (const span of allBusy) {
      const seg = busyBarSegments(span, now, t0, t1);
      if (seg !== null) visibleBusy.push({ span, seg });
    }

    renderTimelineControls(S, t0, t1, total + allBusy.length);
    if (countNode !== null) {
      text(countNode, total === 0 || S.tl.scale === "all"
        ? String(total)
        : t("tl.countRange", { shown: visible.length, total }));
    }
    renderTimelineLegend(visible, visibleBusy);

    const hasEvents = total > 0 || allBusy.length > 0;
    const windowEmpty = hasEvents && visible.length === 0 && visibleBusy.length === 0;
    show(wrap, hasEvents);
    show($("#timeline-empty"), !hasEvents);
    text($("#timeline-empty"), S.timelineLoaded
      ? t("tl.empty")
      : t("panel.loading"));

    const emptyBar = $("#timeline-window-empty");
    show(emptyBar, windowEmpty);
    if (windowEmpty && last !== null) {
      const ago = fmtDur(Math.max(0, now - last));
      text($("#timeline-window-empty-text"),
        t(S.tl.scale === "custom" ? "tl.windowEmptyCustom" : "tl.windowEmpty", { ago }));
    }
    if (!hasEvents) return;

    let svg = wrap._svg;
    if (svg === undefined) {
      svg = wrap._svg = svgEl("svg", "tl");
      svg._bands = svgEl("g");
      svg._axis = svgEl("line", "axis");
      svg._ticks = svgEl("g");
      svg._lanes = svgEl("g");
      svg._brushBg = svgEl("rect", "brush-bg");
      svg._busy = svgEl("g");
      svg._now = svgEl("g");
      svg._nowLine = svgEl("line", "now-line");
      svg._nowCap = svgEl("circle", "now-cap");
      svg._nowCap.setAttribute("r", "3");
      svg._now.append(svg._nowLine, svg._nowCap);
      svg._links = svgEl("g");
      svg._dots = svgEl("g");
      svg._brushSel = svgEl("rect", "brush-sel");
      show(svg._brushSel, false);
      svg._brushLabel = svgEl("text", "brush-label");
      svg._brushLabel.setAttribute("text-anchor", "middle");
      show(svg._brushLabel, false);
      svg.append(
        svg._bands, svg._axis, svg._ticks, svg._lanes, svg._brushBg,
        svg._busy, svg._now, svg._links, svg._dots, svg._brushSel, svg._brushLabel,
      );
      attachTimelineBrush(svg);
      wrap.append(svg);
    }
    const lanes = timelineLanes(S, visible, visibleBusy);
    const laneOf = new Map(lanes.map((lane, i) => [lane.key, i]));
    const W = 920;
    const RIGHT = 20;
    const LANE = 44;
    const TOP = 32;
    const longest = lanes.reduce((n, lane) => Math.max(n, lane.key.length), 0);
    const LEFT = Math.max(128, Math.min(248, longest * 7.2 + 54));
    const plotLeft = LEFT + 18;
    const plotRight = W - RIGHT;
    const x = (t) => plotLeft + ((t - t0) / (t1 - t0)) * (plotRight - plotLeft);
    const y = (lane) => TOP + lane * LANE + LANE / 2;
    const H = TOP + Math.max(1, lanes.length) * LANE + 12;
    attr(svg, "viewBox", "0 0 " + W + " " + H);
    svg._geom = { W, H, TOP, plotLeft, plotRight, t0, t1 };

    attr(svg._brushBg, "x", plotLeft);
    attr(svg._brushBg, "y", TOP - 4);
    attr(svg._brushBg, "width", plotRight - plotLeft);
    attr(svg._brushBg, "height", H - TOP - 4);

    // Subtle alternating lane bands for visual scanning across wide spans.
    sync(svg._bands, lanes, (lane) => lane.key, () => svgEl("rect", "lane-band"), (rect, lane) => {
      const idx = laneOf.get(lane.key);
      attr(rect, "x", 6);
      attr(rect, "y", TOP + idx * LANE + 3);
      attr(rect, "width", W - 12);
      attr(rect, "height", LANE - 6);
      attr(rect, "rx", 7);
      const cls = idx % 2 === 0 ? "lane-band even" : "lane-band";
      if (rect._cls !== cls) {
        rect._cls = cls;
        rect.setAttribute("class", cls);
      }
    });

    // Top axis hairline.
    attr(svg._axis, "x1", plotLeft);
    attr(svg._axis, "x2", plotRight);
    attr(svg._axis, "y1", TOP - 4);
    attr(svg._axis, "y2", TOP - 4);

    // Current-time marker, shown only when `now` falls within the visible window.
    const showNow = now >= t0 && now <= t1;
    show(svg._now, showNow);
    if (showNow) {
      const nowX = Math.min(plotRight, Math.max(plotLeft, x(now)));
      attr(svg._nowLine, "x1", nowX.toFixed(1));
      attr(svg._nowLine, "x2", nowX.toFixed(1));
      attr(svg._nowLine, "y1", TOP - 4);
      attr(svg._nowLine, "y2", H - 8);
      attr(svg._nowCap, "cx", nowX.toFixed(1));
      attr(svg._nowCap, "cy", TOP - 4);
    }

    const span = t1 - t0;
    const step = TICK_STEPS.find((s) => span / s <= 6) || TICK_STEPS[TICK_STEPS.length - 1];
    const ticks = [];
    for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) ticks.push(t);
    const otherDay = ticks.some((t) => new Date(t).toDateString() !== new Date(now).toDateString());
    sync(svg._ticks, ticks, (t) => t, makeTick, (g, t) => updateTick(g, t, x(t), TOP, H, step, otherDay));

    sync(svg._lanes, lanes, (lane) => lane.key, makeLane,
      (g, lane) => updateLane(g, lane, LEFT, plotLeft, plotRight, y(laneOf.get(lane.key))));

    // Busy bars on each member's lane, rendered beneath reply links and message dots (D78).
    const plottedBusy = visibleBusy.filter((item) => laneOf.has(item.span.role));
    sync(svg._busy, plottedBusy, (item) => item.span.id, makeBusyBar,
      (g, item) => updateBusyBar(g, item, x, y(laneOf.get(item.span.role)), plotRight, now));

    // Where each dot goes. Messages sent in the same instant are stacked three high and spread right.
    const spot = new Map();
    const cluster = new Map();
    for (const m of visible) {
      const lane = laneOf.get(m.sender);
      if (lane === undefined) continue;
      let px = x(m.at === null ? t0 : m.at);
      let py = y(lane);
      const c = cluster.get(m.sender);
      if (c !== undefined && px - c.x < 9.5) {
        c.n += 1;
        px = c.x + Math.floor((c.n - 1) / 3) * 9.5;
        py += [0, -9, 9][(c.n - 1) % 3];
      } else {
        cluster.set(m.sender, { x: px, n: 1 });
      }
      px = Math.min(plotRight - 4, px);
      spot.set(m.msg_id, { x: px, y: py });
    }

    // A curved link from a message to each reply to it that is inside the visible window.
    const links = [];
    for (const m of visible) {
      if (m.reply_to === null) continue;
      const from = spot.get(m.reply_to);
      const to = spot.get(m.msg_id);
      if (from !== undefined && to !== undefined) {
        links.push({ id: m.msg_id, fromId: m.reply_to, toId: m.msg_id, from, to });
      }
    }
    const openId = S.drawer.id;
    sync(svg._links, links, (link) => link.id, () => svgEl("path", "link"), (path, link) => {
      const dx = Math.max(22, Math.abs(link.to.x - link.from.x) * 0.5);
      attr(path, "d", "M" + link.from.x.toFixed(1) + "," + link.from.y.toFixed(1)
        + " C" + (link.from.x + dx).toFixed(1) + "," + link.from.y.toFixed(1)
        + " " + (link.to.x - dx).toFixed(1) + "," + link.to.y.toFixed(1)
        + " " + link.to.x.toFixed(1) + "," + link.to.y.toFixed(1));
      const hl = openId !== null && (link.fromId === openId || link.toId === openId);
      const cls = hl ? "link hl" : "link";
      if (path._cls !== cls) {
        path._cls = cls;
        path.setAttribute("class", cls);
      }
    });

    sync(svg._dots, visible.filter((m) => spot.has(m.msg_id)), (m) => m.msg_id, makeDot,
      (g, m) => updateDot(g, m, spot.get(m.msg_id)));
  }

  function makeTick() {
    const g = svgEl("g");
    const label = svgEl("text");
    label.setAttribute("text-anchor", "middle");
    g.append(svgEl("line", "tick"), label);
    return g;
  }

  function updateTick(g, t, px, TOP, H, step, otherDay) {
    const [line, label] = g.children;
    attr(line, "x1", px.toFixed(1));
    attr(line, "x2", px.toFixed(1));
    attr(line, "y1", TOP - 4);
    attr(line, "y2", H - 8);
    attr(label, "x", px.toFixed(1));
    attr(label, "y", 16);
    const d = new Date(t);
    const clock = pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + (step < MINUTE ? ":" + pad2(d.getSeconds()) : "");
    text(label, step >= MINUTE && otherDay ? I18n.fmtDateShort(d) + " " + clock : clock);
    attr(label, "title", fmtFull(t));
  }

  function makeLane() {
    const g = svgEl("g");
    const line = svgEl("line", "lane");
    const statusDot = svgEl("circle", "lane-dot");
    statusDot.setAttribute("r", "3.2");
    const label = svgEl("text", "lane-label");
    label.setAttribute("text-anchor", "start");
    const count = svgEl("text", "lane-n");
    count.setAttribute("text-anchor", "end");
    g.append(line, statusDot, label, count);
    return g;
  }

  function updateLane(g, lane, left, plotLeft, plotRight, py) {
    const [line, statusDot, label, count] = g.children;
    attr(line, "x1", plotLeft);
    attr(line, "x2", plotRight);
    attr(line, "y1", py);
    attr(line, "y2", py);
    attr(statusDot, "cx", 19);
    attr(statusDot, "cy", py);
    const dotCls = ("lane-dot " + lane.cls).trim();
    if (statusDot._name !== dotCls) {
      statusDot._name = dotCls;
      statusDot.setAttribute("class", dotCls);
    }
    const name = ("lane-label " + lane.cls).trim();
    if (label._name !== name) {
      label._name = name;
      label.setAttribute("class", name);
    }
    attr(label, "x", 29);
    attr(label, "y", py + 4);
    text(label, lane.key.length > 20 ? lane.key.slice(0, 19) + "\u2026" : lane.key);
    attr(label, "title", lane.cls === "left" ? t("tl.laneLeft", { key: lane.key }) : lane.key);
    attr(count, "x", left - 2);
    attr(count, "y", py + 4);
    text(count, lane.count > 0 ? String(lane.count) : "");
  }

  function busyCauseLabel(cause) {
    if (cause === "call") return t("tl.busyCauseCall");
    if (cause === "expired") return t("tl.busyCauseExpired");
    if (cause === "left") return t("tl.busyCauseLeft");
    if (cause === "replaced") return t("tl.busyCauseReplaced");
    if (cause === "ejected") return t("tl.busyCauseEjected");
    return t("tl.busyActive");
  }

  function busyTooltip(span, now) {
    const active = span.end === null && now < span.until;
    const lines = [span.role + " \u00b7 " + t("tl.busy")];
    if (active) {
      lines.push(t("tl.busyRangeActive", {
        start: fmtClock(span.start),
        until: fmtClock(span.until),
        elapsed: fmtDur(Math.max(0, now - span.start)),
        remaining: fmtDur(Math.max(0, span.until - now)),
      }));
    } else {
      const end = span.end !== null ? span.end : span.until;
      const dur = fmtDur(Math.max(0, end - span.start));
      const declared = fmtDur(Math.max(0, span.until - span.start));
      if (span.end_cause === "expired" || end === span.until) {
        lines.push(t("tl.busyRangeExpired", { start: fmtClock(span.start), end: fmtClock(end), dur }));
      } else {
        lines.push(t("tl.busyRangeEnded", {
          start: fmtClock(span.start),
          end: fmtClock(end),
          dur,
          declared,
        }));
      }
    }
    if (span.note) lines.push(span.note);
    const status = active ? t("tl.busyActive") : busyCauseLabel(span.end_cause || "expired");
    lines.push(span.capped ? status + " \u00b7 " + t("tl.busyCapped") : status);
    return lines.join("\n");
  }

  function makeBusyBar() {
    const g = svgEl("g", "busy-bar");
    const title = svgEl("title");
    const solid = svgEl("rect", "busy-solid");
    solid.setAttribute("rx", "4");
    const planned = svgEl("rect", "busy-planned");
    planned.setAttribute("rx", "4");
    g.append(title, solid, planned);
    return g;
  }

  function updateBusyBar(g, item, x, py, plotRight, now) {
    const [title, solidRect, plannedRect] = g.children;
    const { span, seg } = item;
    const H = 14;
    const top = py - H / 2;
    if (seg.solid !== null) {
      const x0 = x(seg.solid.from);
      const rawW = x(seg.solid.to) - x0;
      const w = Math.min(Math.max(4, rawW), Math.max(0, plotRight - x0));
      show(solidRect, true);
      attr(solidRect, "x", x0.toFixed(1));
      attr(solidRect, "y", top.toFixed(1));
      attr(solidRect, "width", w.toFixed(1));
      attr(solidRect, "height", H);
    } else {
      show(solidRect, false);
    }
    if (seg.planned !== null) {
      const x0 = x(seg.planned.from);
      const rawW = x(seg.planned.to) - x0;
      const w = Math.min(Math.max(4, rawW), Math.max(0, plotRight - x0));
      show(plannedRect, true);
      attr(plannedRect, "x", x0.toFixed(1));
      attr(plannedRect, "y", top.toFixed(1));
      attr(plannedRect, "width", w.toFixed(1));
      attr(plannedRect, "height", H);
    } else {
      show(plannedRect, false);
    }
    text(title, busyTooltip(span, now));
  }

  function makeDot(m) {
    const g = svgEl("g");
    const title = svgEl("title");
    const ring = svgEl("circle", "ring");
    ring.setAttribute("r", "8.5");
    const dot = svgEl("circle", "dot");
    dot.setAttribute("r", "4.8");
    const hit = svgEl("circle", "hit");
    hit.setAttribute("r", "11");
    g.append(title, ring, dot, hit);
    g.addEventListener("click", () => {
      if (bus !== null) openMessage(m.msg_id);
    });
    return g;
  }

  function updateDot(g, m, p) {
    const S = bus;
    const [title, ring, dot, hit] = g.children;
    const waiting = Array.isArray(m.pending) ? m.pending : [];
    const isSel = S.drawer.id === m.msg_id;
    // Filled once every recipient has acknowledged; hollow while one has not.
    const name = "dot " + kindClass(m.kind) + (waiting.length === 0 ? " full" : "")
      + (isSel ? " sel" : "");
    if (dot._name !== name) {
      dot._name = name;
      dot.setAttribute("class", name);
    }
    const ringName = "ring " + kindClass(m.kind) + (isSel ? " on" : "");
    if (ring._name !== ringName) {
      ring._name = ringName;
      ring.setAttribute("class", ringName);
    }
    for (const circle of [ring, dot, hit]) {
      attr(circle, "cx", p.x.toFixed(1));
      attr(circle, "cy", p.y.toFixed(1));
    }
    text(title, "#" + m.msg_id + " \u00b7 " + fmtClock(m.at) + " \u00b7 " + I18n.kindLabel(m.kind) + " \u00b7 "
      + m.sender + " \u2192 " + m.recipients.join(", ")
      + (waiting.length === 0 ? "" : " \u00b7 " + t("tl.notAckedBy", { who: waiting.join(", ") })));
  }

  // ---- the drawer: one message, or one package

  /** A link that opens a message in the drawer. With a modifier key it is left alone, so that the
   * message opens in a new tab as the address names it. */
  function follow(link, what) {
    link.addEventListener("click", (event) => {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      event.stopPropagation();
      // Read at the click: a node is kept from one answer to the next, and what it points at may have changed.
      const id = typeof what === "function" ? what() : what;
      if (bus !== null && id !== null && id !== undefined) openMessage(id);
    });
  }

  function showDrawer() {
    flag($("#drawer"), "on", true);
    flag($("#backdrop"), "on", true);
    $("#drawer").setAttribute("aria-hidden", "false");
  }

  /** The address names what the drawer shows, without adding an entry to the history for each
   * one of them. */
  function syncAddress() {
    if (route === null || route.view !== "bus" || bus === null) return;
    const m = bus.drawer.id;
    const p = bus.drawer.wp;
    if (route.m === m && route.p === p) return;
    route.m = m;
    route.p = p;
    history.replaceState(null, "", busHash(bus.w, m, p));
  }

  function openMessage(id) {
    const S = bus;
    if (S === null) return;
    showDrawer();
    S.drawer.id = id;
    S.drawer.wp = null;
    S.drawn = "";
    syncAddress();
    // A message before the loaded window is looked for by its id.
    ensureExtra(S, id);
    renderDrawer();
    renderLog();
    renderTimeline();
  }

  function openPackage(id) {
    const S = bus;
    if (S === null) return;
    showDrawer();
    const same = S.drawer.wp === id && S.drawer.pkg !== null;
    S.drawer.id = null;
    S.drawer.wp = id;
    // What is open stays readable when the package ends and leaves the list; another id starts clean.
    const current = S.packages.find((p) => p.wp_id === id);
    if (current !== undefined) S.drawer.pkg = current;
    else if (!same) S.drawer.pkg = null;
    S.drawn = "";
    syncAddress();
    renderDrawer();
    renderPackages();
  }

  function closeDrawer() {
    flag($("#drawer"), "on", false);
    flag($("#backdrop"), "on", false);
    $("#drawer").setAttribute("aria-hidden", "true");
    if (bus === null) {
      if (route !== null && route.view === "bus" && (route.m !== null || route.p !== null)) {
        route.m = null;
        route.p = null;
        history.replaceState(null, "", busHash(route.w, null, null));
      }
      return;
    }
    const open = bus.drawer.id !== null || bus.drawer.wp !== null;
    bus.drawer.id = null;
    bus.drawer.wp = null;
    bus.extra.clear();
    syncAddress();
    if (open) {
      renderLog();
      renderPackages();
      renderTimeline();
    }
  }

  /** Look for a message that is outside the loaded window. `undefined` while it is looked for,
   * `false` once it is known that there is none. */
  function ensureExtra(S, id) {
    if (S.byId.has(id) || S.extra.has(id)) return;
    S.extra.set(id, undefined);
    fetchOne(S, id).then((found) => {
      if (found === undefined) S.extra.delete(id);
      else S.extra.set(id, found);
      if (bus === S) renderDrawer();
    });
  }

  /** Which of the two the drawer shows: a message, or a package. */
  function setDrawerMode(mode) {
    const message = mode === "message";
    attr($("#drawer"), "aria-label", t(message ? "drawer.ariaMessage" : "drawer.ariaPackage"));
    show($("#d-kind"), message);
    show($("#d-pkg-state"), !message);
    if (!message) show($("#d-outcome"), false);
    show($("#d-main"), message);
    show($("#d-package"), !message);
    show($("#d-missing"), false);
  }

  function renderDrawer() {
    const S = bus;
    if (S === null) return;
    if (S.drawer.wp !== null) return renderPackageDrawer(S);
    if (S.drawer.id !== null) renderMessageDrawer(S);
  }

  function renderMessageDrawer(S) {
    const id = S.drawer.id;
    const m = S.byId.get(id) || S.extra.get(id);
    // The parent may be older than the loaded window; `null` when the message answers nothing.
    const parent = isMessage(m) && m.reply_to !== null ? S.byId.get(m.reply_to) || S.extra.get(m.reply_to) : null;
    const replies = isMessage(m) ? S.messages.filter((x) => x.reply_to === id) : [];
    const lang = I18n.getLang();
    const signature = JSON.stringify(["message", lang, m, parent, replies]);
    if (signature === S.drawn) return;
    S.drawn = signature;

    const found = isMessage(m);
    setDrawerMode("message");
    show($("#d-main"), found);
    show($("#d-missing"), !found);
    if (!found) {
      return text($("#d-missing"), m === false
        ? t("drawer.noMessage", { id })
        : t("drawer.lookingMessage", { id }));
    }
    setKind($("#d-kind"), $("#d-kind").lastElementChild, m.kind);
    text($("#d-id"), "#" + m.msg_id);
    const outcome = $("#d-outcome");
    show(outcome, m.outcome !== null);
    text(outcome, I18n.outcomeLabel(m.outcome));
    if (outcome._name !== m.outcome) {
      outcome._name = m.outcome;
      outcome.className = "badge outcome" + (m.outcome === null ? "" : " o-" + m.outcome);
    }
    text($("#d-fromto"), m.sender + " \u2192 " + m.recipients.join(", "));
    text($("#d-when"), fmtClock(m.at) + " \u00b7 " + fmtRel(m.at, Date.now()));
    attr($("#d-when"), "title", fmtFull(m.at));
    text($("#d-body"), m.body);

    // What else the message carries: its tag, the message it answers, and how an ask to several
    // members is answered when it says.
    const meta = $("#d-meta");
    const metaKey = JSON.stringify([lang, m.tag, m.reply_to, m.answer === undefined ? null : m.answer]);
    if (meta._key !== metaKey) {
      meta._key = metaKey;
      meta.replaceChildren();
      const parts = [];
      if (m.tag !== null) {
        const tag = el("span");
        tag.append(t("drawer.tag") + " ", el("span", "mono", m.tag));
        parts.push(tag);
      }
      if (m.reply_to !== null) {
        const link = el("a", "mono", t("drawer.answers", { id: m.reply_to }));
        link.href = busHash(S.w, m.reply_to);
        follow(link, m.reply_to);
        parts.push(link);
      }
      if (m.answer !== undefined && m.answer !== null) {
        parts.push(m.answer === "one" ? t("drawer.answerOne") : t("drawer.answerEach"));
      }
      meta.append(...parts.flatMap((part, i) => (i === 0 ? [part] : [" \u00b7 ", part])));
    }

    sync($("#d-receipts"), m.recipients.map((who) => ({ who, ack: m.acks[who] })), (x) => x.who, makeAckRow, (row, x) => updateAckRow(row, x.who, x.ack));
    show($("#d-parent-h"), m.reply_to !== null);
    sync($("#d-parent"), m.reply_to === null ? [] : [m.reply_to], (n) => n, makeReplyCard,
      (card, n) => updateReplyCard(card, n, S.byId.get(n) || S.extra.get(n)));
    show($("#d-replies-h"), true);
    text($("#d-replies-n"), String(replies.length));
    sync($("#d-replies"), replies, (x) => x.msg_id, makeReplyCard, (card, x) => updateReplyCard(card, x.msg_id, x));
  }

  function makeAckRow() {
    const row = el("div", "ackrow");
    const how = el("span", "how");
    row.append(makeMark(true, false), how);
    return row;
  }

  function updateAckRow(row, who, ack) {
    const [mark, how] = row.children;
    updateMark(mark, { who, ack });
    const verdict = mark._state === "accept" || mark._state === "reject" ? mark._state : "";
    if (row._name !== verdict) {
      row._name = verdict;
      row.className = "ackrow" + (verdict === "" ? "" : " " + verdict);
    }
    const has = ack !== null && typeof ack === "object";
    const when = has && typeof ack.acked_at === "string" ? moment(ack.acked_at) : null;
    const note = has && typeof ack.note === "string" && ack.note !== "" ? ack.note : "";
    let said;
    if (verdict === "accept") said = t("ack.accepted");
    else if (verdict === "reject") said = t("ack.rejected");
    else if (has) said = t("ack.acknowledged");
    else said = t("ack.notYet");
    if (when !== null) said += t("ack.at", { when: fmtFull(when) });
    if (note !== "") said += " \u2014 " + note;
    text(how, said);
  }

  /** A message as shown inside the drawer: the one that is answered, or a reply to the open one. */
  function makeReplyCard() {
    const card = el("div", "reply");
    const link = el("a", "mono");
    const meta = el("span");
    const head = el("div", "h");
    head.append(link, meta);
    const body = el("div", "b");
    const marks = el("div", "rc");
    card.append(head, body, marks);
    link.addEventListener("click", (event) => {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (bus !== null && card._id !== undefined) openMessage(card._id);
    });
    card._refs = { link, meta, body, marks };
    return card;
  }

  function updateReplyCard(card, id, m) {
    const S = bus;
    const r = card._refs;
    card._id = isMessage(m) ? id : undefined;
    text(r.link, "#" + id);
    show(r.marks, isMessage(m));
    if (!isMessage(m)) {
      // Not a link: there is nothing to open.
      r.link.removeAttribute("href");
      text(r.meta, "");
      return text(r.body, m === false
        ? t("drawer.noMessage", { id })
        : t("drawer.lookingMessage", { id }));
    }
    r.link.href = busHash(S.w, id);
    text(r.meta, m.sender + " \u00b7 " + fmtClock(m.at) + " \u00b7 " + I18n.kindLabel(m.kind));
    text(r.body, m.body);
    sync(r.marks, m.recipients.map((who) => ({ who, ack: m.acks[who] })), (x) => x.who, () => makeMark(true, true), updateMark);
  }

  /** A package in the drawer: its specification, its note, its paths and its history. */
  function renderPackageDrawer(S) {
    const id = S.drawer.wp;
    const current = S.packages.find((p) => p.wp_id === id);
    if (current !== undefined) S.drawer.pkg = current;
    const pkg = S.drawer.pkg;
    const signature = JSON.stringify(["package", I18n.getLang(), pkg, current === undefined]);
    if (signature === S.drawn) return;
    S.drawn = signature;
    setDrawerMode("package");
    const missing = pkg === null || pkg === undefined;
    show($("#d-package"), !missing);
    show($("#d-missing"), missing);
    if (missing) {
      // Nothing of the package before it stays in the heading.
      text($("#d-id"), t("drawer.packageId", { id }));
      show($("#d-pkg-state"), false);
      text($("#d-fromto"), "");
      text($("#d-when"), "");
      return text($("#d-missing"), t("drawer.noPackage", { id }));
    }

    const now = Date.now();
    const lost = isLost(pkg.assignee);
    const late = pkg.delivery !== null && pkg.delivery < now;
    text($("#d-id"), t("drawer.packageId", { id }));
    setPill($("#d-pkg-state"), $("#d-pkg-state-text"), pkg.state, "pkg-");
    flag($("#d-pkg-state"), "lost", lost);
    text($("#d-fromto"), pkg.title);
    const facts = [];
    if (pkg.requester !== "") facts.push(t("drawer.askedBy", { who: pkg.requester }));
    if (pkg.assignee !== null) facts.push(lost ? t("drawer.heldByUnreachable", { who: pkg.assignee }) : t("drawer.heldBy", { who: pkg.assignee }));
    else if (pkg.named.length > 0) facts.push(t("drawer.namedTo", { who: pkg.named.join(", ") }));
    facts.push(t("drawer.round", { n: pkg.round }));
    if (pkg.delivery !== null) {
      facts.push(t(late ? "drawer.deliveryPassed" : "drawer.deliveryBy", {
        clock: fmtClock(pkg.delivery),
        rel: fmtRel(pkg.delivery, now),
      }));
    }
    if (current === undefined) facts.push(t("drawer.packageEnded"));
    text($("#d-when"), facts.join(" \u00b7 "));
    flag($("#d-when"), "past", late);
    text($("#d-pkg-spec"), pkg.spec);

    const note = $("#d-pkg-note");
    show(note, pkg.note !== null);
    show($("#d-pkg-note-absent"), pkg.note === null);
    if (pkg.note !== null) {
      const whoPart = pkg.note.by === null ? t("drawer.noteByNobody") : t("drawer.noteBy", { who: pkg.note.by });
      const atPart = pkg.note.at === null ? "" : " " + t("drawer.at", { when: fmtFull(pkg.note.at) });
      text(note.firstElementChild, whoPart + atPart);
      text(note.lastElementChild, pkg.note.text);
    }

    text($("#d-pkg-paths-n"), String(pkg.paths.length));
    sync($("#d-pkg-paths"), pkg.paths, (p) => p.path, makePathRow, (row, p) => {
      const [mark, path, how] = row.children;
      const name = "mark " + (p.locked ? "ok" : "wait");
      if (mark._state !== name) {
        mark._state = name;
        mark.className = name;
      }
      text(path, p.path);
      attr(path, "title", p.path);
      // A lock is a cooperative record: it says that the path is taken, and stops nobody.
      text(how, p.locked ? t("drawer.locked") : t("drawer.notLocked"));
    });

    text($("#d-pkg-history-n"), String(pkg.history.length));
    sync($("#d-pkg-history"), pkg.history.map((h, i) => ({ ...h, i })), (h) => h.i, makeEventRow, (row, h) => {
      const [when, what, who] = row.children;
      text(when, fmtClock(h.at));
      attr(when, "title", fmtFull(h.at));
      // The kind of the event as AgentHex recorded it, read for the owner.
      text(what, I18n.packageEventLabel(h.event));
      text(who, h.who === null ? "" : t("drawer.byWho", { who: h.who }));
    });
  }

  function makePathRow() {
    const row = el("div", "ackrow");
    const mark = el("span", "mark");
    mark.append(el("i"));
    const path = el("span", "mono path");
    const how = el("span", "how");
    row.append(mark, path, how);
    return row;
  }

  function makeEventRow() {
    const row = el("div", "ackrow event");
    row.append(el("span", "t"), el("span", "what"), el("span", "who"));
    return row;
  }

  // ===== language switch =====

  function syncLangSwitch() {
    const lang = I18n.getLang();
    for (const btn of document.querySelectorAll("#lang-switch button[data-lang]")) {
      const on = btn.getAttribute("data-lang") === lang;
      flag(btn, "on", on);
      attr(btn, "aria-pressed", on ? "true" : "false");
    }
  }

  function applyLanguage() {
    syncLangSwitch();
    I18n.apply(document);
    renderPoll();
    if (route === null) return;
    if (route.view === "panel") {
      text($("#where"), t("top.controlPanel"));
      if (panelData !== null) {
        renderPanel();
      } else if (health.error !== "") {
        text($("#buses-empty"), t("panel.busesNotLoaded"));
        text($("#platform-state"), t("panel.notKnown"));
      }
      return;
    }
    if (bus === null) {
      text($("#where"), t("top.noBusNamed"));
      const link = el("a", "", t("top.allBuses"));
      link.href = "#/";
      $("#bus-banner").replaceChildren(t("bus.noBusBanner"), link);
      setPlaceholders(t("bus.nothingToShow"));
      return;
    }
    bus.drawn = "";
    if (bus.status !== null) renderStatus();
    if (bus.loaded) {
      renderLog();
      renderTimeline();
    } else if (health.error !== "" && bus.status === null) {
      const link = el("a", "", t("top.allBuses"));
      link.href = "#/";
      $("#bus-banner").replaceChildren(t("bus.notLoadedBanner", { why: health.error }), link);
      setPlaceholders(t("bus.notLoadedYet"));
    }
    if (bus.metricsData !== null) renderMetrics(bus.metricsData);
    renderDrawer();
  }

  // ===== start =====

  function bindStatic() {
    window.addEventListener("hashchange", navigate);
    document.addEventListener("visibilitychange", () => {
      if (poller === null) return;
      // Asked again while the tab is visible; while it is hidden only what is in flight finishes.
      if (document.visibilityState === "hidden") poller.suspend();
      else poller.resume();       // and at once, not at the next tick
    });
    $("#drawer-close").addEventListener("click", closeDrawer);
    $("#backdrop").addEventListener("click", closeDrawer);
    document.addEventListener("keydown", (event) => {
      // Escape closes the drawer, unless a dialog is open above it: that one takes the key.
      if (event.key === "Escape" && document.querySelector("dialog[open]") === null) closeDrawer();
    });
    for (const btn of document.querySelectorAll("#lang-switch button[data-lang]")) {
      btn.addEventListener("click", () => I18n.setLang(btn.getAttribute("data-lang")));
    }
    I18n.onChange(applyLanguage);
    syncLangSwitch();
    I18n.apply(document);
    bindDialogs();
  }

  bindStatic();
  navigate();
})();
