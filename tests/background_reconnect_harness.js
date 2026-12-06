#!/usr/bin/env node
/**
 * RC15 candidate 2 (P0-A): native-host reconnect contract of the REAL
 * transport/extension/background.js, with stubbed chrome globals, fake
 * timers and a chrome.storage.session stub shared between simulated
 * service-worker restarts. Simulation only; the real-Chrome counterpart is
 * tests/test_background_reconnect_real.py (opt-in).
 *
 * Usage: node tests/background_reconnect_harness.js
 * Prints one JSON object and exits 0 only if every check passes.
 */
"use strict";

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SRC = fs.readFileSync(path.join(__dirname, "..", "transport", "extension",
                                      "background.js"), "utf-8");
const NOT_FOUND = "Specified native messaging host not found.";
const EXITED = "Native host has exited.";

const checks = [];
function check(name, cond, detail) {
  checks.push({ name, pass: !!cond, detail: detail === undefined ? "" : JSON.stringify(detail) });
}
const flush = () => new Promise((r) => setImmediate(r));
const st = (b) => b.storage.agentRelayHostLink || {};

/** One browser profile: storage outlives workers; a worker is one vm context. */
function makeBrowser(opts = {}) {
  const storage = {};
  const browser = { storage, readFails: !!opts.readFails, workers: [] };
  browser.start = function () {
    const w = { logs: [], ports: [], timers: [], hostPosts: [], startup: [], installed: [], content: null };
    let lastError = null;
    let timerSeq = 0;
    const chrome = {
      runtime: {
        get lastError() { return lastError; },
        connectNative(name) {
          const port = { name, msg: [], disc: [], disconnected: false, posts: [],
            onMessage: { addListener(fn) { port.msg.push(fn); } },
            onDisconnect: { addListener(fn) { port.disc.push(fn); } },
            postMessage(obj) { port.posts.push(obj); w.hostPosts.push(obj); } };
          w.ports.push(port);
          return port;
        },
        onMessage: { addListener(fn) { w.content = fn; } },
        onStartup: { addListener(fn) { w.startup.push(fn); } },
        onInstalled: { addListener(fn) { w.installed.push(fn); } },
      },
      storage: opts.noStorage ? undefined : { session: {
        get(key, cb) {
          setImmediate(() => {
            if (browser.readFails) { lastError = { message: "storage unavailable" }; cb({}); lastError = null; return; }
            const out = {};
            if (key in storage) out[key] = JSON.parse(JSON.stringify(storage[key]));
            cb(out);
          });
        },
        set(obj, cb) {
          Object.keys(obj).forEach((k) => { storage[k] = JSON.parse(JSON.stringify(obj[k])); });
          if (cb) setImmediate(cb);
        },
      } },
      tabs: { query(q, cb) { cb([]); }, get(id, cb) { cb(undefined); },
              sendMessage(id, m, o, cb) { if (typeof o === "function") o(); else if (cb) cb(); },
              // candidate 4: grant lifecycle listeners (no tabs in this harness)
              onRemoved: { addListener() {} }, onReplaced: { addListener() {} },
              onUpdated: { addListener() {} } },
    };
    w.disconnect = function (port, message) {
      port.disconnected = true;
      lastError = message ? { message } : null;
      port.disc.forEach((fn) => fn());
      lastError = null;
    };
    w.hostSays = function (port, msg) { port.msg.forEach((fn) => fn(msg)); };
    w.pending = () => w.timers.filter((t) => !t.cleared && !t.fired);
    w.fireNext = function () {
      const t = w.pending().sort((a, b) => a.id - b.id)[0];
      if (!t) return null;
      t.fired = true;
      t.fn();
      return t.ms;
    };
    const sandbox = {
      chrome, URL, Date,
      console: { log(...a) { w.logs.push(a.join(" ")); } },
      setTimeout(fn, ms) { const t = { id: ++timerSeq, fn, ms }; w.timers.push(t); return t.id; },
      clearTimeout(id) { const t = w.timers.find((x) => x.id === id); if (t) t.cleared = true; },
    };
    vm.createContext(sandbox);
    vm.runInContext(SRC, sandbox, { filename: "background.js" });
    w.count = (needle) => w.logs.filter((l) => l.includes(needle)).length;
    browser.workers.push(w);
    return w;
  };
  return browser;
}

/** Drive a worker whose every port fails with ``error``; returns the backoff delays seen. */
async function failUntilStopped(w, error, limit = 20) {
  const delays = [];
  for (let i = 0; i < limit; i++) {
    await flush();
    const open = w.ports.filter((p) => !p.disconnected);
    if (open.length) { w.disconnect(open[open.length - 1], error); await flush(); }
    const ms = w.fireNext();
    if (ms === null) break;
    delays.push(ms);
  }
  return delays;
}

async function main() {
  // 1. Host not registered: 1 attempt + 5 retries with the original backoff, then stop.
  let b = makeBrowser();
  let w = b.start();
  w.startup.forEach((fn) => fn());  // lifecycle event before the state is read
  check("no_connect_before_state_is_loaded", w.ports.length === 0, w.ports.length);
  await flush();
  let delays = await failUntilStopped(w, NOT_FOUND);
  check("unregistered_backoff_is_1_2_4_8_16s", JSON.stringify(delays) === "[1000,2000,4000,8000,16000]", delays);
  check("unregistered_total_attempts_is_6", w.ports.length === 6, w.ports.length);
  check("unregistered_circuit_opens", w.count("circuit open") === 1 && st(b).open === true,
        st(b));
  check("unregistered_no_timer_left", w.pending().length === 0, w.pending().length);
  check("port_open_is_not_logged_as_connected", w.count("native host connected") === 0, w.logs);
  for (let i = 0; i < 50; i++) w.content({ type: "reply_complete", content: "x" }, { origin: "https://chatgpt.com", tab: { id: 1, url: "https://chatgpt.com/c/a" } });
  await flush();
  check("content_messages_never_trigger_reconnect", w.ports.length === 6, w.ports.length);
  check("content_messages_not_queued_for_later", w.hostPosts.length === 0, w.hostPosts.length);

  // 2. Worker restart after the circuit opened: no bypass.
  let w2 = b.start();
  await flush();
  check("worker_restart_keeps_circuit_open", w2.ports.length === 0 && w2.count("circuit open; not reconnecting") === 1,
        w2.logs);

  // 3. Authorized recovery: extension reload (onInstalled) closes the circuit, one new bounded series.
  w2.installed.forEach((fn) => fn({ reason: "update" }));
  await flush();
  check("reload_resets_and_reconnects_once", w2.ports.length === 1 && w2.count("circuit reset (extension_update)") === 1, w2.logs);
  delays = await failUntilStopped(w2, EXITED);
  check("host_start_failure_bounded_after_reset", w2.ports.length === 6 && delays.length === 5, [w2.ports.length, delays]);

  // 4. Worker restart in the middle of a series continues the count (no fresh budget).
  b = makeBrowser();
  w = b.start();
  await flush();
  for (let i = 0; i < 3; i++) { w.disconnect(w.ports[w.ports.length - 1], NOT_FOUND); await flush(); w.fireNext(); await flush(); }
  check("three_failures_recorded", st(b).reconnects === 3, st(b));
  w2 = b.start();
  await flush();
  delays = await failUntilStopped(w2, NOT_FOUND);
  check("restart_mid_series_uses_remaining_budget",
        JSON.stringify(delays) === "[8000,16000]" && w.ports.length + w2.ports.length <= 7,
        [delays, w.ports.length, w2.ports.length]);

  // 5. Confirmed communication refills the budget; an unconfirmed open port does not.
  b = makeBrowser();
  w = b.start();
  await flush();
  for (let i = 0; i < 3; i++) { w.disconnect(w.ports[w.ports.length - 1], EXITED); await flush(); w.fireNext(); await flush(); }
  let port = w.ports[w.ports.length - 1];
  check("open_port_alone_does_not_reset", st(b).reconnects === 3);
  w.hostSays(port, "garbage");
  w.hostSays(port, { no_type: true });
  check("malformed_host_message_does_not_confirm", w.count("connected (confirmed") === 0);
  w.hostSays(port, { type: "ping", nonce: "n1" });
  check("host_message_confirms_and_resets", w.count("connected (confirmed") === 1 && st(b).reconnects === 0,
        st(b));
  w.disconnect(port, EXITED);
  await flush();
  check("after_confirm_backoff_restarts_at_1s", w.pending().length === 1 && w.pending()[0].ms === 1000, w.pending());

  // 6. A host that confirms and then keeps dropping is bounded (flap limit).
  b = makeBrowser();
  w = b.start();
  await flush();
  for (let i = 0; i < 10; i++) {
    const p = w.ports[w.ports.length - 1];
    if (!p || p.disconnected) break;
    w.hostSays(p, { type: "health", nonce: "h" + i });
    w.disconnect(p, EXITED);
    await flush();
    if (w.fireNext() === null) break;
    await flush();
  }
  check("repeated_confirmed_drops_open_circuit", w.ports.length === 5 && st(b).open === true,
        [w.ports.length, st(b)]);

  // 7. Races: duplicate lifecycle events, stale callbacks, double disconnect.
  b = makeBrowser();
  w = b.start();
  w.startup.forEach((fn) => fn());
  w.installed.forEach((fn) => fn({ reason: "install" }));  // both before the state loaded
  await flush();
  check("startup_and_installed_together_open_one_port", w.ports.length === 1, w.ports.length);
  const first = w.ports[0];
  w.disconnect(first, NOT_FOUND);
  w.disconnect(first, NOT_FOUND);  // duplicate callback for the same port
  await flush();
  check("double_disconnect_schedules_one_timer", w.pending().length === 1, w.pending().length);
  w.fireNext();
  await flush();
  const second = w.ports[1];
  w.disconnect(first, NOT_FOUND);  // stale port fires again after replacement
  w.hostSays(first, { type: "ping" });  // stale message must not confirm
  await flush();
  check("stale_port_callbacks_ignored", w.ports.length === 2 && w.pending().length === 0 &&
        w.count("connected (confirmed") === 0 && !second.disconnected, [w.ports.length, w.pending().length]);
  w.installed.forEach((fn) => fn({ reason: "update" }));  // reset while a port is open
  await flush();
  check("reset_while_connected_opens_no_second_port", w.ports.length === 2, w.ports.length);

  // 8. No erroneous or repeated sends: startup queue forwards once; disconnected envelopes are dropped.
  b = makeBrowser();
  w = b.start();
  w.content({ type: "reply_complete", nonce: "early" }, { origin: "https://chatgpt.com", tab: { id: 7, url: "https://chatgpt.com/c/a" } });
  await flush();
  // Candidate 4 (P0-B, T28): an unauthorized content-script envelope is dropped at the
  // background boundary; it never enters the startup queue (was: forwarded once).
  check("unauthorized_envelope_before_state_load_never_queued", w.hostPosts.length === 0, w.hostPosts);
  w.disconnect(w.ports[0], NOT_FOUND);
  await flush();
  w.content({ type: "reply_complete", nonce: "while_down" }, { origin: "https://chatgpt.com", tab: { id: 7, url: "https://chatgpt.com/c/a" } });
  w.fireNext();
  await flush();
  w.hostSays(w.ports[1], { type: "ping", nonce: "p" });
  await flush();
  const nonces = w.hostPosts.map((m) => m.nonce);
  // T29: a reconnect never re-sends anything; the only post is the extension's own pong.
  check("nothing_resent_after_reconnect", JSON.stringify(nonces) === '["p"]', nonces);

  // 9. Storage unreadable: one attempt, no automatic retries.
  b = makeBrowser({ readFails: true });
  w = b.start();
  await flush();
  delays = await failUntilStopped(w, NOT_FOUND);
  check("unreadable_state_fails_closed", w.ports.length === 1 && delays.length === 0 && w.count("circuit open") === 1,
        [w.ports.length, delays]);

  // 10. Browser restart: session storage is cleared by Chrome, onStartup resets explicitly too.
  b = makeBrowser();
  w = b.start();
  await flush();
  await failUntilStopped(w, NOT_FOUND);
  delete b.storage.agentRelayHostLink;  // what Chrome does to storage.session on restart
  w2 = b.start();
  w2.startup.forEach((fn) => fn());
  await flush();
  check("browser_restart_gives_one_new_series", w2.ports.length === 1 && w2.count("circuit reset (browser_startup)") === 1, w2.logs);

  const allPass = checks.every((c) => c.pass);
  console.log(JSON.stringify({ all_pass: allPass, checks }));
  process.exit(allPass ? 0 : 1);
}

main().catch((e) => {
  console.log(JSON.stringify({ all_pass: false, checks: [{ name: "harness_crashed", pass: false, detail: String(e && e.stack) }] }));
  process.exit(1);
});
