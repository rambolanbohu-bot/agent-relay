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
 */
"use strict";

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const { webcrypto } = require("crypto");

const SRC = fs.readFileSync(process.env.BG_SOURCE ||
  path.join(__dirname, "..", "transport", "extension", "background.js"), "utf-8");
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
  const p = { received: [], activation: null, hold: null, readReply: "SYNTH-REPLY-TEXT" };
  p.contentCommands = () => p.received.filter((m) => !["ping", "identify", "activate", "deactivate"].includes(m.type));
  p.receive = function (msg, tab, w, respond) {
    p.received.push(msg);
    const granted = p.activation && msg.grant_id === p.activation.grant_id && msg.generation === p.activation.generation;
    if (msg.type === "ping") return respond({ type: "pong", nonce: msg.nonce, origin: new URL(tab.url).origin,
      document_ready_state: "complete", active_grant: p.activation ? p.activation.grant_id : null });
    if (msg.type === "identify") {
      w.onMessage({ type: "doc_hello", nonce: msg.nonce }, { id: EXT, tab: publicTab(tab), frameId: 0,
        documentId: tab.documentId, origin: new URL(tab.url).origin, url: tab.url }, () => {});
      return respond({ type: "identify_result", nonce: msg.nonce });
    }
    if (msg.type === "activate") { p.activation = { grant_id: msg.grant_id, generation: msg.generation }; return respond({ ok: true, grant_id: msg.grant_id }); }
    if (msg.type === "deactivate") { p.activation = null; return respond({ ok: true }); }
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

const SITE_URL = { chatgpt: "https://chatgpt.com/c/aaaaaaaa-1111", muse: "https://muse.ai/chat/m-1" };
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

  // new-chat rule: "/" adopts the first conversation id only after our own send
  b.addTab(5, "https://chatgpt.com/");
  let ng = await w.ui({ type: "ui_grant", tab_id: 5 });
  b.navigate(5, "https://chatgpt.com/c/eeeeeeee-6666", true);   // user's own action, no relay send yet
  await sleep(20);
  st = await w.ui({ type: "ui_status" });
  check("new_chat_id_before_any_relay_send_ends_the_grant", ng.pending_new_chat === true && !st.sites.chatgpt.authorized, st.sites.chatgpt);
  b.navigate(5, "https://chatgpt.com/", true);
  await w.ui({ type: "ui_grant", tab_id: 5 });
  r = await cmd(w, { type: "send", site: "chatgpt", text: "RC15-new-chat" });
  b.navigate(5, "https://chatgpt.com/c/ffffffff-7777", true);   // the chat our send created
  await sleep(20);
  const adopted = (await w.ui({ type: "ui_status" })).sites.chatgpt.authorized;
  b.navigate(5, "https://chatgpt.com/c/99999999-8888", true);   // any later change
  await sleep(20);
  st = await w.ui({ type: "ui_status" });
  check("new_chat_adopts_only_the_id_created_by_our_send_once", r.ok && adopted && !st.sites.chatgpt.authorized, [r, adopted, st.sites.chatgpt]);

  // pause / stop from the popup
  b.navigate(5, "https://chatgpt.com/c/ffffffff-7777", false);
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

  // --- static source facts --------------------------------------------------------------
  check("no_unique_tab_autobind_left_in_source", !/tabs\.query\(/.test(SRC) && !/sessionTabs/.test(SRC));
  const all = checks.every((c) => c.pass);
  console.log(JSON.stringify({ all_pass: all, checks }, null, 2));
  process.exit(all ? 0 : 1);
}

main().catch((e) => {
  console.log(JSON.stringify({ all_pass: false, checks: checks.concat([{ name: "harness_crashed", pass: false, detail: String(e && e.stack || e) }]) }, null, 2));
  process.exit(1);
});
