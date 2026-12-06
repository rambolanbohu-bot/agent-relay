#!/usr/bin/env node
/**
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
 * The grant-request deadline is shortened in the loaded copy (10 s -> 2 s)
 * so the deadline cases run fast; nothing else in the source is changed.
 */
"use strict";

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { webcrypto } = require("crypto");

const SRC = fs.readFileSync(process.env.BG_SOURCE ||
  path.join(__dirname, "..", "transport", "extension", "background.js"), "utf-8")
  // 2 s (not 400 ms): candidate 6 made it ONE deadline for every grant stage, and a
  // normal grant exceeded 400 ms on a loaded Windows runner (CI run 47332486839, T09
  // no_longer_valid). Still below the 4 s popup-reply timeout used by A05.
  .replace("var GRANT_REQUEST_TIMEOUT_MS = 10000;", "var GRANT_REQUEST_TIMEOUT_MS = 2000;");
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

async function main() {
  // --- unauthorized --------------------------------------------------------------
  let b = makeBrowser();
  b.addTab(1, SITE_URL.chatgpt);
  let w = b.start();
  await ready(w);
  let r = await cmd(w, { type: "send", site: "chatgpt", text: "RC15-T01" });
  check("T01_single_chatgpt_tab_unauthorized_send_refused",
        r && r.ok === false && r.error === "not_authorized" && r.delivery === "not_sent" && contacted(b) === 0, r);
  b.addTab(2, SITE_URL.muse);
  r = await cmd(w, { type: "send", site: "muse", text: "RC15-T02" });
  check("T02_single_muse_tab_unauthorized_send_refused", r && r.error === "not_authorized" && contacted(b) === 0, r);
  b.addTab(3, "https://chatgpt.com/c/bbbbbbbb-2222");
  const t03 = [];
  for (const t of ["send", "read_latest", "collect_dom"]) t03.push(await cmd(w, { type: t, site: "chatgpt", text: "x", user_marker: "u", assistant_marker: "a" }));
  check("T03_several_same_site_tabs_all_refused", t03.every((x) => x && x.error === "not_authorized") && contacted(b) === 0, t03);
  r = await cmd(w, { type: "send", site: "chatgpt", text: "RC15-T04", tab_id: 1, session_id: "P-1" });
  let st = await w.ui({ type: "ui_status" });
  check("T04_host_tab_id_is_not_an_authorization",
        r && r.error === "not_authorized" && contacted(b) === 0 && st.sites.chatgpt.authorized === false, [r, st.sites]);
  w.fromPage(1, { type: "reply_complete", nonce: "x", content: "SYNTH-PRIVATE" });
  w.fromPage(1, { type: "read_result", nonce: "x", content: "SYNTH-PRIVATE" });
  await sleep(30);
  r = await cmd(w, { type: "send", site: "chatgpt", text: "RC15-T05" });
  check("T05_unauthorized_page_message_dropped_and_binds_nothing",
        !JSON.stringify(w.posts).includes("SYNTH-PRIVATE") && r.error === "not_authorized" && contacted(b) === 0, w.posts);
  const t08 = [await cmd(w, { type: "read_latest", site: "chatgpt" }), await cmd(w, { type: "collect_dom", site: "chatgpt", user_marker: "u", assistant_marker: "a" })];
  const h = await cmd(w, { type: "health", site: "chatgpt" });
  check("T08_unauthorized_read_and_collect_refused", t08.every((x) => x.error === "not_authorized" && !("content" in x)), t08);
  check("T08b_unauthorized_health_is_connection_status_only",
        h && h.authorized === false && h.error === "not_authorized" && contacted(b) === 0 &&
        [...b.tabs.values()].every((t) => t.page.received.length === 0), h);
  check("unknown_site_and_command_refused",
        (await cmd(w, { type: "send", site: "gemini", text: "x" })).error === "unknown_site" &&
        (await cmd(w, { type: "eval", site: "chatgpt" })).error === "unknown_command" && contacted(b) === 0);
  // a content script (or any non-popup sender) cannot reach the popup API
  const forged = await new Promise((res) => {
    const keep = w.onMessage({ type: "ui_grant", tab_id: 1 }, { id: EXT, tab: publicTab(b.tabs.get(1)), frameId: 0,
      url: SITE_URL.chatgpt, origin: "https://chatgpt.com", documentId: b.tabs.get(1).documentId }, () => res("answered"));
    setTimeout(() => res(keep === true ? "kept" : "refused"), 300);
  });
  st = await w.ui({ type: "ui_status" });
  check("popup_api_refuses_content_scripts", forged === "refused" && !st.sites.chatgpt.authorized, forged);

  // --- user grant ------------------------------------------------------------------
  const g1 = await w.ui({ type: "ui_grant", tab_id: 1 });
  const page1 = () => b.tabs.get(1).page;
  check("T09_popup_grant_for_current_chatgpt_chat", g1.ok === true && page1().activation !== null, g1);
  check("T13_grant_alone_sends_nothing", page1().contentCommands().length === 0, page1().received.map((m) => m.type));
  const g2 = await w.ui({ type: "ui_grant", tab_id: 2 });
  check("T10_popup_grant_for_current_muse_chat", g2.ok === true && b.tabs.get(2).page.activation !== null, g2);
  r = await cmd(w, { type: "send", site: "chatgpt", text: "RC15-T11", session_id: "P-1", tab_id: 3 });
  const sent = page1().received.filter((m) => m.type === "send");
  check("T11_send_goes_only_to_the_granted_chat",
        r && r.ok === true && sent.length === 1 && sent[0].grant_id && !("tab_id" in sent[0]) && r.tab_id === 1, [r, sent]);
  check("T11b_provenance_from_grant_not_page", r && r.origin === "https://chatgpt.com" && r.grant_id === sent[0].grant_id, r);
  r = await cmd(w, { type: "read_latest", site: "chatgpt", session_id: "P-1" });
  check("T12_other_private_chat_tab_untouched", r && r.found === true && b.tabs.get(3).page.received.length === 0, r);
  check("T23_session_mismatch_refused",
        (await cmd(w, { type: "send", site: "chatgpt", text: "x", session_id: "P-other" })).error === "session_mismatch" &&
        (await cmd(w, { type: "read_latest", site: "chatgpt" })).error === "session_mismatch");

  // --- reply_complete: only the reply to our own send, from the granted document ------------
  const gid = sent[0].grant_id, gen = sent[0].generation, sendNonce = sent[0].nonce;
  const base = { type: "reply_complete", grant_id: gid, generation: gen, content_sha256: "ab", content_len: 3 };
  const before = w.posts.length;
  w.fromPage(1, Object.assign({}, base, { nonce: "not-our-send" }));             // T27 user's own chat activity
  w.fromPage(3, Object.assign({}, base, { nonce: sendNonce }));                   // T27 other private chat
  w.fromPage(1, Object.assign({}, base, { nonce: sendNonce }), { origin: "https://muse.ai" });         // T23 origin
  w.fromPage(1, Object.assign({}, base, { nonce: sendNonce }), { documentId: "doc-forged" });         // T23 document
  w.fromPage(1, Object.assign({}, base, { nonce: sendNonce, grant_id: "f".repeat(32) }));              // T23 grant id
  w.fromPage(1, Object.assign({}, base, { nonce: sendNonce, generation: gen - 1 }));                   // T24 old generation
  w.fromPage(1, Object.assign({}, base, { nonce: sendNonce }), { frameId: 3 });                        // T25 sub-frame
  w.fromPage(1, Object.assign({}, base, { nonce: sendNonce }), { id: "other-extension" });             // foreign extension
  await sleep(40);
  check("T23_T24_T25_T27_forged_stale_subframe_and_unrelated_replies_dropped", w.posts.length === before,
        w.posts.slice(before));
  w.fromPage(1, Object.assign({}, base, { nonce: sendNonce, content: "SYNTH-FULL-TEXT" }));
  w.fromPage(1, Object.assign({}, base, { nonce: sendNonce }));  // a second report for the same send
  await sleep(40);
  const rc = w.posts.slice(before).filter((p) => p.type === "reply_complete");
  check("T27_only_the_reply_to_our_send_reaches_the_host_once_without_text",
        rc.length === 1 && rc[0].nonce === sendNonce && !("content" in rc[0]) && rc[0].origin === "https://chatgpt.com" &&
        rc[0].session_id === "P-1", rc);

  // --- revocation and invalidation -----------------------------------------------------
  page1().hold = [];
  page1().holdOverride = { content: "SYNTH-LATE-TEXT" };
  w.host({ type: "read_latest", site: "chatgpt", session_id: "P-1", nonce: "late-read" });
  await sleep(40);
  w.host({ type: "send", site: "chatgpt", session_id: "P-1", text: "x", nonce: "late-send" });
  await sleep(40);
  const rv = await w.ui({ type: "ui_revoke", tab_id: 1 });
  await sleep(20);
  check("T18_user_revoke_deactivates_the_page", rv.ok && page1().activation === null &&
        page1().received.some((m) => m.type === "deactivate"), rv);
  page1().holdOverride = { content: "SYNTH-LATE-TEXT", delivery: "uncertain", ok: false, error: "authorization_revoked_after_click" };
  page1().hold.forEach((f) => f());
  page1().hold = null;
  await sleep(40);
  const late = w.posts.find((p) => p.nonce === "late-read");
  const lateSend = w.posts.find((p) => p.nonce === "late-send");
  check("T19_answer_after_revoke_carries_no_page_text", late && late.error === "authorization_revoked" &&
        !JSON.stringify(w.posts).includes("SYNTH-LATE-TEXT") && !("content" in late), late);
  check("T26_send_in_flight_at_revoke_is_reported_uncertain", lateSend && lateSend.delivery === "uncertain" &&
        lateSend.authorization_revoked === true, lateSend);
  r = await cmd(w, { type: "send", site: "chatgpt", text: "x", session_id: "P-1" });
  check("T26b_send_after_revoke_refused", r.error === "not_authorized", r);

  // tab closed: refused, never re-bound to the other open ChatGPT tab
  await w.ui({ type: "ui_grant", tab_id: 1 });
  b.closeTab(1);
  await sleep(20);
  r = await cmd(w, { type: "send", site: "chatgpt", text: "x" });
  check("T15_closed_tab_no_automatic_rebind", r.error === "not_authorized" && b.tabs.get(3).page.received.length === 0, r);
  // navigation to another site / to another chat in the same tab / same-document SPA switch
  b.addTab(4, "https://chatgpt.com/c/cccccccc-4444");
  await w.ui({ type: "ui_grant", tab_id: 4 });
  b.navigate(4, "https://example.org/", false);
  await sleep(20);
  st = await w.ui({ type: "ui_status" });
  check("T16_navigation_to_another_site_ends_the_grant", !st.sites.chatgpt.authorized && st.sites.chatgpt.last_ended === "navigated_away", st.sites.chatgpt);
  b.navigate(4, "https://chatgpt.com/c/cccccccc-4444", false);
  await w.ui({ type: "ui_grant", tab_id: 4 });
  b.navigate(4, "https://chatgpt.com/c/dddddddd-5555", true);  // SPA: same document, other chat
  await sleep(20);
  r = await cmd(w, { type: "read_latest", site: "chatgpt" });
  st = await w.ui({ type: "ui_status" });
  check("T17_switch_to_another_chat_in_the_same_tab_ends_the_grant",
        r.error === "not_authorized" && st.sites.chatgpt.last_ended === "chat_changed" &&
        !b.tabs.get(4).page.received.some((m) => m.type === "read_latest"), [r, st.sites.chatgpt]);
  // reload: same URL, new document -> refused, grant ends
  await w.ui({ type: "ui_grant", tab_id: 4 });
  b.tabs.get(4).documentId = "doc-reloaded";
  b.tabs.get(4).page = makePage(4);
  r = await cmd(w, { type: "send", site: "chatgpt", text: "x" });
  st = await w.ui({ type: "ui_status" });
  check("reload_new_document_refused_and_grant_ends", r && r.ok === false && b.tabs.get(4).page.contentCommands().length === 0 &&
        !st.sites.chatgpt.authorized, [r, st.sites.chatgpt]);

  // candidate 5: ChatGPT's new-chat page "/" cannot be authorized at all (the
  // candidate-4 adoption window is closed); Muse needs an id-like path.
  b.addTab(5, "https://chatgpt.com/");
  let ng = await w.ui({ type: "ui_grant", tab_id: 5 });
  st = await w.ui({ type: "ui_status" });
  check("new_chat_page_cannot_be_authorized", ng.ok === false && ng.error === "new_chat_not_authorizable" &&
        !st.sites.chatgpt.authorized && b.tabs.get(5).page.received.length === 0, ng);
  b.addTab(15, "https://muse.ai/");
  b.addTab(16, "https://muse.ai/settings");
  const mr = [await w.ui({ type: "ui_grant", tab_id: 15 }), await w.ui({ type: "ui_grant", tab_id: 16 })];
  check("muse_root_and_generic_pages_cannot_be_authorized",
        mr.every((x) => x.ok === false && x.error === "chat_identity_unavailable"), mr);
  b.navigate(5, "https://chatgpt.com/c/ffffffff-7777", false);

  // pause / stop from the popup
  await w.ui({ type: "ui_grant", tab_id: 5 });
  await w.ui({ type: "ui_pause", paused: true });
  const ps = await cmd(w, { type: "send", site: "chatgpt", text: "x" });
  const ph = await cmd(w, { type: "health", site: "chatgpt" });
  await w.ui({ type: "ui_pause", paused: false });
  const pr = await cmd(w, { type: "send", site: "chatgpt", text: "x" });
  await w.ui({ type: "ui_stop" });
  st = await w.ui({ type: "ui_status" });
  check("pause_blocks_send_resume_allows_stop_revokes_all",
        ps.error === "paused_by_user" && ph.ok === true && pr.ok === true && !st.sites.chatgpt.authorized && !st.sites.muse.authorized,
        [ps, ph, pr, st.sites]);

  // --- service worker restart, browser restart, extension reload -----------------------
  await w.ui({ type: "ui_grant", tab_id: 5 });
  await w.ui({ type: "ui_grant", tab_id: 2 });
  w = b.start();   // worker restart: same storage.session, same documents
  await ready(w);
  r = await cmd(w, { type: "send", site: "chatgpt", text: "x" });
  check("T20_worker_restart_restores_a_verified_grant", r && r.ok === true, r);
  b.tabs.get(2).documentId = "doc-muse-reloaded";   // the muse page reloaded while the worker was down
  b.tabs.get(2).page = makePage(2);
  w = b.start();
  await ready(w);
  st = await w.ui({ type: "ui_status" });
  r = await cmd(w, { type: "send", site: "muse", text: "x" });
  check("T20b_worker_restart_refuses_an_unverifiable_grant",
        !st.sites.muse.authorized && r.error === "not_authorized" && b.tabs.get(2).page.contentCommands().length === 0, [st.sites, r]);
  w.startup.forEach((fn) => fn());
  await sleep(20);
  r = await cmd(w, { type: "send", site: "chatgpt", text: "x" });
  check("T21_browser_restart_never_restores_an_authorization", r.error === "not_authorized", r);
  await w.ui({ type: "ui_grant", tab_id: 5 });
  w.installed.forEach((fn) => fn({ reason: "update" }));
  await sleep(20);
  r = await cmd(w, { type: "send", site: "chatgpt", text: "x" });
  const w2 = b.start();
  await ready(w2);
  const r2 = await cmd(w2, { type: "send", site: "chatgpt", text: "x" });
  check("T22_extension_reload_invalidates_old_grants", r.error === "not_authorized" && r2.error === "not_authorized", [r, r2]);

  // --- host link down: nothing unauthorized is queued; reconnect resends nothing ---------------
  w = w2;
  const postsBefore = w.posts.length;
  w.port.disc.forEach((fn) => fn());
  w.fromPage(5, { type: "reply_complete", nonce: "q", content: "SYNTH-QUEUE" });
  await sleep(1300);   // first reconnect attempt (1 s backoff)
  w.host({ type: "ping", nonce: "after-reconnect" });
  await sleep(30);
  const afterPosts = w.posts.slice(postsBefore);
  check("T28_T29_nothing_unauthorized_queued_nothing_resent_after_reconnect",
        !JSON.stringify(afterPosts).includes("SYNTH-QUEUE") && afterPosts.filter((p) => p.type !== "pong").length === 0,
        afterPosts);

  await lifecycleMatrix();
  await liveIdentityMatrix();

  // --- static source facts --------------------------------------------------------------
  check("no_unique_tab_autobind_left_in_source", !/tabs\.query\(/.test(SRC) && !/sessionTabs/.test(SRC));
  const all = checks.every((c) => c.pass);
  console.log(JSON.stringify({ all_pass: all, checks }, null, 2));
  process.exit(all ? 0 : 1);
}

// --- candidate 5: grant lifecycle matrix A01..A10 (both sites) ----------------------------
const ALT_URL = { chatgpt: "https://chatgpt.com/c/abcdef12-0002", muse: "https://muse.ai/chat/m-000002" };
async function lifecycleMatrix() {
  for (const site of ["chatgpt", "muse"]) {
    const b = makeBrowser();
    b.addTab(1, SITE_URL[site]);
    let w = b.start();
    await ready(w);
    const page = () => b.tabs.get(1).page;
    const status = async () => (await w.ui({ type: "ui_status", tab_id: 1 })).sites[site];
    const refusedNow = async () => {
      const r = await cmd(w, { type: "read_latest", site });
      return r && r.ok === false && r.error === "not_authorized";
    };
    const settledClean = async (label) => {
      const st = await status();
      return !st.authorized && !st.pending && page().activation === null && page().armed === null &&
        (await refusedNow()) && page().contentCommands().length === 0;
    };
    const cancelled = (r) => r && r.ok === false && r.error === "authorization_cancelled";
    const fresh = () => { b.tabs.get(1).page = makePage(1); };

    // A01 stop while the request waits for the page to identify its document
    fresh(); page().gates.identify = [];
    let pending = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(20);
    await w.ui({ type: "ui_stop" });
    let res = await pending;
    page().release("identify"); await sleep(40);
    check("A01_" + site + "_stop_while_waiting_for_identify_cancels", cancelled(res) && await settledClean() &&
          !page().received.some((m) => m.type === "activate"), [res, page().received.map((m) => m.type)]);

    // A02 stop while waiting for the activate receipt; the late receipt must not revive it
    fresh(); page().gates.activate = [];
    pending = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    await w.ui({ type: "ui_stop" });
    res = await pending;
    page().release("activate"); await sleep(60);
    check("A02_" + site + "_stop_while_waiting_for_activate_receipt_no_late_grant", cancelled(res) && await settledClean(),
          [res, page().activation, page().armed]);

    // A03 user revoke while waiting for the activate receipt
    fresh(); page().gates.activate = [];
    pending = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    await w.ui({ type: "ui_revoke", tab_id: 1, site });
    res = await pending;
    page().release("activate"); await sleep(60);
    check("A03_" + site + "_revoke_while_waiting_for_activate_receipt_no_late_grant", cancelled(res) && await settledClean(), res);

    // A04 stop while waiting for the commit receipt: the uncommitted grant record is removed
    fresh(); page().gates.commit = [];
    pending = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(40);
    await w.ui({ type: "ui_stop" });
    res = await pending;
    page().release("commit"); await sleep(60);
    check("A04_" + site + "_stop_while_waiting_for_commit_removes_uncommitted_grant", cancelled(res) && await settledClean() &&
          !JSON.stringify(b.storage).includes('"state":"committing"'), res);

    // A05 the request deadline passes while the page is slow: no late grant
    fresh(); page().gates.activate = [];
    res = await w.ui({ type: "ui_grant", tab_id: 1 });
    page().release("activate"); await sleep(60);
    check("A05_" + site + "_deadline_cancels_and_late_receipt_does_not_revive",
          cancelled(res) && res.reason === "grant_request_timeout" && await settledClean(), res);

    // A06 a newer request supersedes the old one; the old one's late receipt does not disturb the new grant
    fresh(); page().gates.activate = [];
    const first = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    const heldFirst = page().gates.activate;
    page().gates = {};
    const second = await w.ui({ type: "ui_grant", tab_id: 1 });
    const firstRes = await first;
    const secondGrant = page().activation && page().activation.grant_id;
    heldFirst.forEach((f) => f()); await sleep(60);
    let st6 = await status();
    let r6 = await cmd(w, { type: "health", site });
    check("A06_" + site + "_newer_request_supersedes_old_late_callback_harmless",
          cancelled(firstRes) && firstRes.reason === "superseded" && second.ok === true && st6.authorized &&
          page().activation && page().activation.grant_id === secondGrant && r6 && r6.ok === true, [firstRes, second, st6, r6]);
    await w.ui({ type: "ui_stop" });

    // A07 the chat changes (SPA) while the request is pending
    fresh(); page().gates.activate = [];
    pending = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    b.navigate(1, ALT_URL[site], true);
    res = await pending;
    page().release("activate"); await sleep(60);
    check("A07_" + site + "_chat_change_while_pending_cancels", res.ok === false && await settledClean(), res);
    b.navigate(1, SITE_URL[site], true);

    // A08 the tab closes while the request is pending
    fresh(); page().gates.activate = [];
    pending = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    const heldPage = page();
    b.closeTab(1);
    res = await pending;
    heldPage.release("activate"); await sleep(60);
    st6 = (await w.ui({ type: "ui_status" })).sites[site];
    check("A08_" + site + "_tab_closed_while_pending_cancels", cancelled(res) && !st6.authorized && !st6.pending, [res, st6]);
    b.addTab(1, SITE_URL[site]);

    // A09 old request cancelled by stop, a new valid grant is made, then the OLD receipt arrives
    fresh(); page().gates.activate = [];
    const old = w.ui({ type: "ui_grant", tab_id: 1 });
    await sleep(30);
    const heldOld = page().gates.activate;
    page().gates = {};
    await w.ui({ type: "ui_stop" });
    const oldRes = await old;
    const now = await w.ui({ type: "ui_grant", tab_id: 1 });
    const nowGrant = page().activation && page().activation.grant_id;
    heldOld.forEach((f) => f()); await sleep(60);
    const r9 = await cmd(w, { type: "health", site });
    check("A09_" + site + "_old_callback_does_not_affect_newer_grant",
          cancelled(oldRes) && now.ok === true && page().activation && page().activation.grant_id === nowGrant &&
          (await status()).authorized && r9.ok === true, [oldRes, now, r9]);

    // A10 a command waiting for page readiness is cancelled by stop; the page never gets it,
    // and the popup never reported success for any cancelled request above
    b.tabs.get(1).status = "loading";
    const before = page().contentCommands().length;
    const waiting = cmd(w, { type: "read_latest", site }, 200);
    await sleep(60);
    await w.ui({ type: "ui_stop" });
    b.tabs.get(1).status = "complete";
    const r10 = await waiting;
    await sleep(300);
    check("A10_" + site + "_command_waiting_for_readiness_cancelled_by_stop",
          r10 && r10.ok === false && /authorization_cancelled|not_authorized/.test(r10.error) &&
          page().contentCommands().length === before && !(await status()).authorized, r10);
  }
}

// --- candidate 5: live identity, background half (L2) -------------------------------------
async function liveIdentityMatrix() {
  for (const site of ["chatgpt", "muse"]) {
    const b = makeBrowser();
    b.addTab(1, SITE_URL[site]);
    const w = b.start();
    await ready(w);
    const page = () => b.tabs.get(1).page;
    await w.ui({ type: "ui_grant", tab_id: 1 });
    // The page is answering a read; the user switches chat (SPA) and the
    // background has not yet seen any navigation event.
    page().hold = [];
    page().holdOverride = { content: "SYNTH-OTHER-CHAT-" + site };
    w.host({ type: "read_latest", site, nonce: "l2-read-" + site });
    await sleep(40);
    b.navigateSilently(1, ALT_URL[site]);
    page().hold.forEach((f) => f());
    page().hold = null;
    await sleep(60);
    const out = w.posts.find((p) => p.nonce === "l2-read-" + site);
    check("L2_" + site + "_result_after_unannounced_chat_switch_is_dropped",
          out && out.ok === false && out.error === "chat_identity_changed" &&
          !JSON.stringify(w.posts).includes("SYNTH-OTHER-CHAT-" + site), out);
    // A command after the unannounced switch never reaches the page.
    b.navigateSilently(1, SITE_URL[site]);
    await w.ui({ type: "ui_grant", tab_id: 1 });
    b.navigateSilently(1, ALT_URL[site]);
    const before = page().contentCommands().length;
    const r = await cmd(w, { type: "read_latest", site });
    check("L2_" + site + "_dispatch_after_unannounced_chat_switch_refused",
          r && r.ok === false && /chat_changed/.test(r.error) && page().contentCommands().length === before, r);
  }
}

main().catch((e) => {
  console.log(JSON.stringify({ all_pass: false, checks: checks.concat([{ name: "harness_crashed", pass: false, detail: String(e && e.stack || e) }]) }, null, 2));
  process.exit(1);
});
