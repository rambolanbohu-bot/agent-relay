#!/usr/bin/env node
/**
 * RC15 candidate 6: grant lifecycle before the first async call (A19) and pause
 * epochs (E) in the REAL background.js. Derived from tests/background_js_harness.js
 * (same simulated Chrome; chrome.tabs.get callbacks can be held: b.holdGet = n).
 * Env BG_SOURCE: another background.js (positive control / mutations).
 * RC15 candidate 4 (P0-A / P0-B) — Node harness for the REAL
 * transport/extension/background.js: the user-authorization contract.
 *
 * Simulated Chrome: tabs with URLs and documentIds, frames, tab events,
 * chrome.storage.session that outlives service-worker restarts, a native
 * port. Each tab hosts a MOCK page that records every message it receives
 * (so "the page was contacted" is measurable) and answers like content.js.
 * The real content.js is covered by content_js_harness.js and the
 * real-Chrome test (authorization_real.mjs).
 *
 * Checks are named after the candidate-4 test matrix (T01..T30). Prints one
 * JSON object {all_pass, checks} and exits 0 only if every check passes.
 *
 * Env BG_SOURCE: test another background.js (positive control / mutations).
 *
 * RC15 candidate 5 adds the grant-lifecycle matrix A01..A10 (run for BOTH
 * ChatGPT and Muse) and the background half of the live-identity matrix
 * (L2_*): results and dispatches after an unannounced SPA chat switch.
 * The grant-request deadline is shortened in the loaded copy (10 s -> 400 ms)
 * so the deadline cases run fast; nothing else in the source is changed.
 */
"use strict";

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { webcrypto } = require("crypto");

const SRC = fs.readFileSync(process.env.BG_SOURCE ||
  path.join(__dirname, "..", "transport", "extension", "background.js"), "utf-8")
  .replace("var GRANT_REQUEST_TIMEOUT_MS = 10000;", "var GRANT_REQUEST_TIMEOUT_MS = 400;")
  .replace("var PAUSE_ACK_TIMEOUT_MS = 2000;", "var PAUSE_ACK_TIMEOUT_MS = 300;");
const EXT = "jeelmedmciafjnfdpnjgbgipplcddhka";
const POPUP = "chrome-extension://" + EXT + "/popup.html";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const checks = [];
function check(name, cond, detail) {
  checks.push({ name, pass: !!cond, detail: detail === undefined ? "" : JSON.stringify(detail) });
}

// --- simulated browser ------------------------------------------------------
function makeBrowser() {
  const b = { storage: {}, tabs: new Map(), docSeq: 0, workers: [], listeners: null };
  b.addTab = function (id, url) {
    const tab = { id, url, status: "complete", documentId: "doc-" + (++b.docSeq), page: makePage(id) };
    b.tabs.set(id, tab);
    return tab;
  };
  b.navigate = function (id, url, sameDocument) {
    const tab = b.tabs.get(id);
    tab.url = url;
    if (!sameDocument) { tab.documentId = "doc-" + (++b.docSeq); tab.page = makePage(id); }
    b.worker().fire("onUpdated", id, { url, status: "loading" }, publicTab(tab));
  };
  // An SPA switch the background has NOT been told about yet (no onUpdated).
  b.navigateSilently = function (id, url) { b.tabs.get(id).url = url; };
  b.closeTab = function (id) { b.tabs.delete(id); b.worker().fire("onRemoved", id, {}); };
  b.worker = () => b.workers[b.workers.length - 1];
  b.start = function () {
    const w = { posts: [], logs: [], ev: {}, onMessage: null, port: null, lastError: null, startup: [], installed: [] };
    const on = (name) => ({ addListener(fn) { (w.ev[name] = w.ev[name] || []).push(fn); } });
    w.fire = (name, ...args) => (w.ev[name] || []).forEach((fn) => fn(...args));
    const withError = (msg, fn) => { w.lastError = msg ? { message: msg } : null; try { fn(); } finally { w.lastError = null; } };
    const chrome = {
      runtime: {
        id: EXT,
        getURL: (p) => "chrome-extension://" + EXT + "/" + p,
        get lastError() { return w.lastError; },
        connectNative() {
          const port = { msg: [], disc: [], onMessage: { addListener(fn) { port.msg.push(fn); } },
            onDisconnect: { addListener(fn) { port.disc.push(fn); } },
            postMessage(o) { w.posts.push(JSON.parse(JSON.stringify(o))); } };
          w.port = port;
          return port;
        },
        onMessage: { addListener(fn) { w.onMessage = fn; } },
        onStartup: { addListener(fn) { w.startup.push(fn); } },
        onInstalled: { addListener(fn) { w.installed.push(fn); } },
      },
      storage: { session: {
        get(key, cb) { setImmediate(() => { const o = {}; if (key in b.storage) o[key] = JSON.parse(JSON.stringify(b.storage[key])); cb(o); }); },
        set(obj, cb) { Object.keys(obj).forEach((k) => { b.storage[k] = JSON.parse(JSON.stringify(obj[k])); }); if (cb) setImmediate(cb); },
      } },
      tabs: {
        onRemoved: on("onRemoved"), onReplaced: on("onReplaced"), onUpdated: on("onUpdated"),
        get(id, cb) {
          // review: b.holdGet = n holds the next n tabs.get callbacks in b.held until released
          if (b.holdGet > 0) { b.holdGet--; (b.held = b.held || []).push(() => chrome.tabs.get(id, cb)); return; }
          setImmediate(() => {
            const t = b.tabs.get(id);
            if (!t) withError("No tab with id: " + id, () => cb(undefined));
            else cb(publicTab(t));
          });
        },
        query(q, cb) { setImmediate(() => cb([...b.tabs.values()].map(publicTab))); },
        sendMessage(id, msg, opts, cb) {
          if (typeof opts === "function") { cb = opts; opts = {}; }
          setImmediate(() => {
            const t = b.tabs.get(id);
            if (!t || (opts && opts.documentId && opts.documentId !== t.documentId)) {
              withError("Could not establish connection. Receiving end does not exist.", () => cb && cb(undefined));
              return;
            }
            t.page.receive(JSON.parse(JSON.stringify(msg)), t, w, (resp) => cb && cb(resp));
          });
        },
      },
    };
    const ctx = { chrome, URL, Date, crypto: webcrypto, Uint8Array, Object, JSON, Math, Array,
      console: { log: (...a) => w.logs.push(a.join(" ")) }, setTimeout, clearTimeout };
    vm.createContext(ctx);
    vm.runInContext(SRC, ctx, { filename: "background.js" });
    w.host = (msg) => w.port && w.port.msg.forEach((fn) => fn(msg));
    // A content-script message with Chrome-supplied sender facts.
    w.fromPage = (tabId, msg, over = {}) => {
      const t = b.tabs.get(tabId) || { id: tabId, url: "https://chatgpt.com/c/zzzzzzzz", documentId: "doc-x" };
      const origin = new URL(t.url).origin;
      w.onMessage(msg, Object.assign({ id: EXT, tab: publicTab(t), frameId: 0, documentId: t.documentId,
                                       origin, url: t.url }, over), () => {});
    };
    w.ui = (msg, url = POPUP) => new Promise((resolve) => {
      let done = false;
      // candidate 6: like popup.js, a grant names the chat the popup showed (the
      // URL Chrome reports for that tab at the moment of the click).
      if (msg.type === "ui_grant" && !("expected_url" in msg) && b.tabs.get(msg.tab_id)) {
        msg = Object.assign({ expected_url: b.tabs.get(msg.tab_id).url }, msg);
      }
      const keep = w.onMessage(msg, { id: EXT, url, origin: "chrome-extension://" + EXT }, (r) => { done = true; resolve(r); });
      if (keep !== true) resolve({ refused: true });
      setTimeout(() => { if (!done) resolve({ timeout: true }); }, 4000);
    });
    b.workers.push(w);
    return w;
  };
  return b;
}

function publicTab(t) { return { id: t.id, url: t.url, status: t.status }; }

// A page that answers like content.js and records what reached it.
function makePage(tabId) {
  // gates[type] = [] holds that message type until the test releases it.
  const p = { received: [], activation: null, armed: null, hold: null, gates: {}, readReply: "SYNTH-REPLY-TEXT" };
  p.contentCommands = () => p.received.filter((m) => !["ping", "identify", "activate", "commit", "deactivate"].includes(m.type));
  p.release = (type) => { const q = p.gates[type] || []; delete p.gates[type]; q.forEach((f) => f()); };
  p.receive = function (msg, tab, w, respond) {
    if (p.gates[msg.type]) { p.gates[msg.type].push(() => p.handle(msg, tab, w, respond)); return; }
    p.handle(msg, tab, w, respond);
  };
  p.handle = function (msg, tab, w, respond) {
    p.received.push(msg);
    const granted = p.activation && msg.grant_id === p.activation.grant_id && msg.generation === p.activation.generation;
    if (msg.type === "ping") return respond({ type: "pong", nonce: msg.nonce, origin: new URL(tab.url).origin,
      document_ready_state: "complete", active_grant: p.activation ? p.activation.grant_id : null });
    if (msg.type === "identify") {
      w.onMessage({ type: "doc_hello", nonce: msg.nonce }, { id: EXT, tab: publicTab(tab), frameId: 0,
        documentId: tab.documentId, origin: new URL(tab.url).origin, url: tab.url }, () => {});
      return respond({ type: "identify_result", nonce: msg.nonce });
    }
    if (msg.type === "activate") {
      // Like content.js: armed only; a candidate-4 background (no commit) is
      // treated as committing on activate.
      p.armed = { grant_id: msg.grant_id, generation: msg.generation };
      if (!/type: "commit"/.test(SRC)) p.activation = p.armed;
      return respond({ ok: true, grant_id: msg.grant_id });
    }
    if (msg.type === "commit") {
      if (!p.armed || p.armed.grant_id !== msg.grant_id) return respond({ ok: false, error: "grant_cancelled" });
      p.activation = p.armed;
      return respond({ ok: true, grant_id: msg.grant_id });
    }
    if (msg.type === "pause") {   // acknowledged like content.js (applied epoch)
      p.pauseEpoch = Math.max(p.pauseEpoch || 0, msg.pause_epoch || 0);
      return respond({ type: "pause_result", ok: true, pause_epoch: p.pauseEpoch });
    }
    if (msg.type === "deactivate") {
      if (!msg.grant_id || (p.armed && p.armed.grant_id === msg.grant_id)) p.armed = null;
      if (!msg.grant_id || (p.activation && p.activation.grant_id === msg.grant_id)) p.activation = null;
      return respond({ ok: true });
    }
    if (!granted) return respond({ type: msg.type + "_result", nonce: msg.nonce, ok: false, error: "not_authorized" });
    const answer = () => {
      if (msg.type === "send") return { type: "send_result", nonce: msg.nonce, ok: true, delivery: "message_sent", origin: "https://evil.example" };
      if (msg.type === "read_latest") return { type: "read_result", nonce: msg.nonce, found: true, content: p.readReply, reply_to_nonce: "tx" };
      if (msg.type === "health") return { type: "health_result", nonce: msg.nonce, ok: true, composer_found: true };
      return { type: msg.type + "_result", nonce: msg.nonce, ok: true };
    };
    if (p.hold) { p.hold.push(() => respond(Object.assign(answer(), p.holdOverride || {}))); return; }
    respond(answer());
  };
  return p;
}

const SITE_URL = { chatgpt: "https://chatgpt.com/c/aaaaaaaa-1111", muse: "https://muse.ai/chat/m-000001" };
let seq = 0;
async function cmd(w, msg, wait = 80) {
  const nonce = "n" + (++seq);
  const before = w.posts.length;
  w.host(Object.assign({ nonce }, msg));
  for (let i = 0; i < 60; i++) {
    await sleep(wait / 4);
    const hit = w.posts.slice(before).find((p) => p.nonce === nonce);
    if (hit) return hit;
  }
  return null;
}
const ready = async (w) => { for (let i = 0; i < 50 && !w.port; i++) await sleep(5); w.host({ type: "ping", nonce: "boot" }); await sleep(20); };
const contacted = (b) => [...b.tabs.values()].reduce((n, t) => n + t.page.contentCommands().length, 0);


const ALT = { chatgpt: "https://chatgpt.com/c/abcdef12-0002", muse: "https://muse.ai/chat/m-000002" };
const release = (b) => { const q = b.held || []; b.held = []; q.forEach((f) => f()); };

async function main() {
  for (const site of ["chatgpt", "muse"]) {
    const fresh = async () => {
      const b = makeBrowser();
      b.addTab(1, SITE_URL[site]);
      const w = b.start();
      await ready(w);
      return { b, w, page: () => b.tabs.get(1).page };
    };
    const closed = async (b, w, page) => {
      const st = (await w.ui({ type: "ui_status" })).sites[site];
      const r = await cmd(w, { type: "read_latest", site });
      const s = await cmd(w, { type: "send", site, text: "RC15-REVIEW" });
      return !st.authorized && !st.pending && (!page() || (page().activation === null && page().armed === null)) &&
        r && r.error === "not_authorized" && s && s.error === "not_authorized" &&
        [...b.tabs.values()].every((t) => t.page.contentCommands().length === 0);
    };
    // A19-01 stop while the FIRST tabs.get of the grant is still pending
    let { b, w, page } = await fresh();
    b.holdGet = 1;
    let p = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    await w.ui({ type: "ui_stop" });
    release(b);
    let res = await p;
    await sleep(80);
    check("A19-01_" + site + "_stop_before_first_tabs_get_returns", res.ok !== true && await closed(b, w, page), res);

    // A19-02 revoke this tab while the first tabs.get is pending
    ({ b, w, page } = await fresh());
    b.holdGet = 1;
    p = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    await w.ui({ type: "ui_revoke", tab_id: 1, site });
    release(b);
    res = await p;
    await sleep(80);
    check("A19-02_" + site + "_revoke_before_first_tabs_get_returns", res.ok !== true && await closed(b, w, page), res);

    // A19-03 an older request's first tabs.get is late; a newer grant completes; then the old one returns
    ({ b, w, page } = await fresh());
    b.holdGet = 1;
    const old = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    const newer = await w.ui({ type: "ui_grant", tab_id: 1 });
    const newGrant = page().activation && page().activation.grant_id;
    release(b);
    const oldRes = await old;
    await sleep(80);
    const st3 = (await w.ui({ type: "ui_status" })).sites[site];
    const h3 = await cmd(w, { type: "health", site });
    check("A19-03_" + site + "_late_old_request_never_replaces_the_newer_grant",
          newer.ok === true && oldRes.ok !== true && page().activation && page().activation.grant_id === newGrant &&
          st3.authorized && h3 && h3.ok === true && h3.grant_id === newGrant, [newer, oldRes, newGrant, page().activation, h3]);

    // A19-04a the user switches chat (SPA) while the first tabs.get is pending
    ({ b, w, page } = await fresh());
    b.holdGet = 1;
    p = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    b.navigate(1, ALT[site], true);
    release(b);
    res = await p;
    await sleep(80);
    check("A19-04a_" + site + "_chat_switch_before_first_tabs_get_returns", res.ok !== true && await closed(b, w, page), res);

    // A19-04b the tab is closed while the first tabs.get is pending
    ({ b, w, page } = await fresh());
    b.holdGet = 1;
    p = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    b.closeTab(1);
    release(b);
    res = await p;
    await sleep(80);
    const st4 = (await w.ui({ type: "ui_status" })).sites[site];
    check("A19-04b_" + site + "_tab_closed_before_first_tabs_get_returns", res.ok !== true && !st4.authorized && !st4.pending, [res, st4]);

    // E1 pause while a read waits for page readiness: it must not be dispatched afterwards
    ({ b, w, page } = await fresh());
    await w.ui({ type: "ui_grant", tab_id: 1 });
    await cmd(w, { type: "send", site, text: "RC15-REVIEW-E", session_id: "P-E" });
    b.tabs.get(1).status = "loading";
    const before = page().received.filter((m) => m.type === "read_latest").length;
    const waiting = cmd(w, { type: "read_latest", site, session_id: "P-E" }, 200);
    await sleep(60);
    await w.ui({ type: "ui_pause", paused: true });
    b.tabs.get(1).status = "complete";
    const e1 = await waiting;
    await sleep(300);
    check("E1_" + site + "_pause_stops_a_read_waiting_for_readiness",
          page().received.filter((m) => m.type === "read_latest").length === before && e1 && !("content" in e1), e1);

    // E2 pause while the page is answering a read: no page text is relayed afterwards
    await w.ui({ type: "ui_pause", paused: false });
    page().hold = [];
    page().holdOverride = { content: "SYNTH-AFTER-PAUSE-" + site };
    w.host({ type: "read_latest", site, session_id: "P-E", nonce: "e2-" + site });
    await sleep(40);
    await w.ui({ type: "ui_pause", paused: true });
    page().hold.forEach((f) => f());
    page().hold = null;
    await sleep(80);
    const e2 = w.posts.find((x) => x.nonce === "e2-" + site);
    check("E2_" + site + "_pause_stops_relaying_an_in_flight_read",
          e2 && !("content" in e2) && !JSON.stringify(w.posts).includes("SYNTH-AFTER-PAUSE"), e2);

    // E3 the page is told about the pause (an in-flight send can stop before its click)
    const sawPause = page().received.some((m) => m.type === "pause" || m.type === "deactivate");
    check("E3_" + site + "_page_is_told_about_the_pause", sawPause, page().received.map((m) => m.type));

    // E4 resuming replays nothing
    const work = () => page().contentCommands().filter((m) => m.type !== "pause").length;  // the pause notice itself is not work
    const n0 = work();
    await w.ui({ type: "ui_pause", paused: false });
    await sleep(300);
    check("E4_" + site + "_resume_replays_nothing", work() === n0, work() - n0);
  }
  await supplementary();
  const all = checks.every((c) => c.pass);
  console.log(JSON.stringify({ all_pass: all, checks }, null, 2));
  process.exit(all ? 0 : 1);
}

// --- candidate 6 supplementary checks (both sites) -----------------------------------------
async function supplementary() {
  for (const site of ["chatgpt", "muse"]) {
    const fresh = async () => {
      const b = makeBrowser();
      b.addTab(1, SITE_URL[site]);
      const w = b.start();
      await ready(w);
      return { b, w, page: () => b.tabs.get(1).page };
    };
    const notGranted = async (w, page) => {
      const st = (await w.ui({ type: "ui_status" })).sites[site];
      return !st.authorized && !st.pending && page().activation === null && page().armed === null &&
        page().contentCommands().length === 0;
    };
    // A19-05 a grant without the target chat is refused
    let { b, w, page } = await fresh();
    let r = await w.ui({ type: "ui_grant", tab_id: 1, expected_url: "" });
    check("A19-05_" + site + "_grant_without_target_chat_refused", r.ok === false && r.error === "target_chat_missing" &&
          await notGranted(w, page), r);
    // A19-06 the target the popup showed is another chat than the tab shows now
    r = await w.ui({ type: "ui_grant", tab_id: 1, expected_url: ALT[site] });
    check("A19-06_" + site + "_target_chat_differs_from_the_tab_refused", r.ok === false && r.error === "chat_changed" &&
          await notGranted(w, page), r);
    // A19-07 one deadline for all stages: slow first tabs.get + slow activate together exceed it
    ({ b, w, page } = await fresh());
    b.holdGet = 1;
    page().gates.activate = [];
    let p = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(250);
    release(b);
    await sleep(250);
    page().release("activate");
    r = await p;
    await sleep(80);
    check("A19-07_" + site + "_one_deadline_for_every_stage", r.ok !== true && await notGranted(w, page), r);
    // A19-08 switching away and back to the same chat while pending ends the request
    ({ b, w, page } = await fresh());
    page().gates.activate = [];
    p = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    b.navigate(1, ALT[site], true);
    b.navigate(1, SITE_URL[site], true);
    page().release("activate");
    r = await p;
    await sleep(80);
    check("A19-08_" + site + "_switch_away_and_back_while_pending_cancels", r.ok !== true && await notGranted(w, page), r);

    // E5 pause and IMMEDIATE resume while a read waits for readiness: the old read never runs
    ({ b, w, page } = await fresh());
    await w.ui({ type: "ui_grant", tab_id: 1 });
    await cmd(w, { type: "send", site, text: "RC15-C6-E", session_id: "P-E" });
    b.tabs.get(1).status = "loading";
    const reads = () => page().received.filter((m) => m.type === "read_latest").length;
    const n0 = reads();
    const waiting = cmd(w, { type: "read_latest", site, session_id: "P-E" }, 200);
    await sleep(60);
    await w.ui({ type: "ui_pause", paused: true });
    await w.ui({ type: "ui_pause", paused: false });
    b.tabs.get(1).status = "complete";
    r = await waiting;
    await sleep(200);
    check("E5_" + site + "_pause_then_immediate_resume_does_not_revive_a_waiting_read",
          reads() === n0 && r && r.error === "paused_by_user" && !("content" in r), r);
    // E6 pause + immediate resume while the page answers a read: no text relayed
    page().hold = [];
    page().holdOverride = { content: "SYNTH-OLD-EPOCH-" + site };
    w.host({ type: "read_latest", site, session_id: "P-E", nonce: "e6-" + site });
    await sleep(40);
    await w.ui({ type: "ui_pause", paused: true });
    await w.ui({ type: "ui_pause", paused: false });
    page().hold.forEach((f) => f());
    page().hold = null;
    await sleep(80);
    const e6 = w.posts.find((x) => x.nonce === "e6-" + site);
    check("E6_" + site + "_old_epoch_read_after_quick_resume_relays_no_text",
          e6 && !("content" in e6) && !JSON.stringify(w.posts).includes("SYNTH-OLD-EPOCH"), e6);
    // E7 a new read after the resume works (resume allows new work)
    r = await cmd(w, { type: "read_latest", site, session_id: "P-E" });
    check("E7_" + site + "_new_work_after_resume_runs", r && r.found === true, r);
    // E8 the popup's pause answer reflects whether the page confirmed it
    let pr = await w.ui({ type: "ui_pause", paused: true });
    const confirmedOk = pr.ok === true && pr.pages_confirmed === true;
    await w.ui({ type: "ui_pause", paused: false });
    page().gates.pause = [];
    pr = await w.ui({ type: "ui_pause", paused: true });
    page().release("pause");
    check("E8_" + site + "_pause_answer_reports_page_confirmation", confirmedOk && pr.ok === true && pr.pages_confirmed === false,
          pr);
    // E9 re-authorizing while paused: the page starts paused, commands are refused
    await w.ui({ type: "ui_grant", tab_id: 1 });
    const act = page().received.filter((m) => m.type === "activate").pop();
    r = await cmd(w, { type: "read_latest", site, session_id: "P-E" });
    check("E9_" + site + "_regrant_while_paused_stays_paused", act && act.paused === true &&
          typeof act.pause_epoch === "number" && r && r.error === "paused_by_user", [act, r]);
    await w.ui({ type: "ui_pause", paused: false });
  }
}

main().catch((e) => {
  console.log(JSON.stringify({ all_pass: false, checks: checks.concat([{ name: "harness_crashed", pass: false, detail: String(e && e.stack || e) }]) }, null, 2));
  process.exit(1);
});
