/**
 * Agent Relay Browser Adapter — background service worker (RC15 candidate 4, extension 1.0.4).
 *
 * Routes messages between the content scripts (chatgpt.com / muse.ai tabs)
 * and the native host (transport/native_host.py) over Chrome Native
 * Messaging. It holds no credentials, reads no files, runs no system
 * commands, and cannot release an approval. It only forwards envelopes.
 *
 * RC15 CANDIDATE 4 (P0-A, P0-B): USER AUTHORIZATION. The old automatic
 * bindings are gone: a single matching tab, a tab_id from the native host and
 * a content script that talks are no longer authorizations. Only the user,
 * from the extension popup, authorizes one chat per site; every command to a
 * page and every message from a page is checked against that grant (tab,
 * top frame, Chrome documentId, chat identity from the tab URL, generation,
 * session_id). Unauthorized pages are never contacted for chat content and
 * their messages are dropped here, before any queue. See "user authorization"
 * below and docs/AUTHORIZATION-MODEL.md.
 *
 * LEAST PRIVILEGE (condition 1):
 * - Only permissions: nativeMessaging + tabs + storage. tabs gives the
 *   background the URL of a tab (chat identity, navigation events); storage
 *   is chrome.storage.session only (link state, grants). No new permission
 *   in candidate 4.
 * - Site scope: chatgpt.com and muse.ai only — never <all_urls>.
 * - Content arriving from browser pages is untrusted data: forwarded as-is,
 *   never executed.
 *
 * CONNECTION / RECOVERY (RC15 candidate 2: bounded, confirmed reconnects):
 * - Connects to the native host on startup. If the port drops before the
 *   host has spoken, it retries with backoff (1s, 2s, 4s, 8s, 16s) up to 5
 *   attempts, then opens a circuit and stops. No infinite restart loop.
 * - connectNative() returning a port proves nothing (an unregistered host
 *   still returns one and disconnects later), so the retry budget is only
 *   refilled when the host actually sends a well-formed message.
 * - A host that is confirmed and then keeps dropping is bounded too:
 *   MAX_CONFIRMED_DROPS drops within FLAP_WINDOW_MS open the circuit.
 * - The budget and circuit live in chrome.storage.session ("storage"
 *   permission), so a service-worker restart cannot reset them. Only the
 *   operator closes the circuit: reloading the extension (onInstalled) or
 *   restarting the browser (onStartup; session storage is cleared then).
 *   Pages and content scripts cannot.
 * - Reconnecting never re-sends anything: commands come from the host,
 *   and a content-script envelope that cannot be forwarded is dropped and
 *   logged (the coordinator keeps the send UNCERTAIN and reconciles).
 * - If the native host is not installed, every command returns a clear
 *   "native_host_not_connected" error so the coordinator can fall back to
 *   the browser-task mode (see transport/adapter.py) instead of hanging.
 */

"use strict";

var HOST_NAME = "com.agentrelay.host";
var MAX_RECONNECTS = 5;
var RECONNECT_BACKOFF_MS = [1000, 2000, 4000, 8000, 16000];
var MAX_CONFIRMED_DROPS = 5;
var FLAP_WINDOW_MS = 10 * 60 * 1000;
var LINK_KEY = "agentRelayHostLink";
var MAX_PENDING_TO_HOST = 20;

var port = null;
var reconnectTimer = null;
// phase: "idle" | "connecting" (port open, host not heard from yet) |
// "connected" (a host message arrived) | "backoff" | "open" (circuit open).
// Persisted: reconnects, open, drops. port/timer die with the worker.
var link = freshLink();
var linkReady = false;      // persisted state loaded; no attempt before this
var pendingReset = null;    // operator reset that arrived before linkReady
var pendingToHost = [];     // envelopes received before linkReady (sent once)

function log(msg) {
  // Service-worker console only; nothing sensitive is logged (no tokens,
  // no message content beyond length).
  console.log("[agent-relay-adapter] " + msg);
}

function freshLink() {
  return { reconnects: 0, open: false, drops: [], phase: "idle" };
}

function linkArea() {
  return chrome.storage && chrome.storage.session ? chrome.storage.session : null;
}

function saveLink() {
  var area = linkArea();
  if (!area) return;
  var value = {};
  value[LINK_KEY] = { reconnects: link.reconnects, open: link.open,
                      drops: link.drops.slice(-MAX_CONFIRMED_DROPS) };
  try { area.set(value, function () {}); } catch (e) {
    log("link state not saved: " + e.message);
  }
}

function loadLink(done) {
  var area = linkArea();
  if (!area) { done(); return; }
  function failClosed(why) {
    // Unknown history: allow this one attempt but no automatic retries.
    log("link state unreadable (" + why + "); no automatic retries this time");
    link.reconnects = MAX_RECONNECTS;
    done();
  }
  try {
    area.get(LINK_KEY, function (items) {
      if (chrome.runtime.lastError) { failClosed(chrome.runtime.lastError.message); return; }
      var saved = items && items[LINK_KEY];
      if (saved && typeof saved === "object") {
        var n = Number(saved.reconnects);
        link.reconnects = n >= 0 && n <= MAX_RECONNECTS ? Math.floor(n) : MAX_RECONNECTS;
        link.open = saved.open === true;
        link.drops = Array.isArray(saved.drops) ? saved.drops.filter(function (t) {
          return typeof t === "number"; }).slice(-MAX_CONFIRMED_DROPS) : [];
        if (link.open) link.phase = "open";
      }
      done();
    });
  } catch (e) {
    failClosed(e.message);
  }
}

function onLinkLoaded() {
  linkReady = true;
  if (pendingReset) {
    var reason = pendingReset;
    pendingReset = null;
    applyReset(reason);
  }
  if (link.open) {
    log("native host circuit open; not reconnecting (reload the extension " +
        "or restart the browser to retry)");
  } else {
    connectHost();
  }
  var queued = pendingToHost;
  pendingToHost = [];
  queued.forEach(sendToHost);  // each envelope at most once
}

function connectHost() {
  if (!linkReady || port || reconnectTimer || link.open) return;
  var p;
  try {
    p = chrome.runtime.connectNative(HOST_NAME);
  } catch (e) {
    log("native host connect threw: " + e.message);
    onLinkFailure(false, "connect threw");
    return;
  }
  port = p;
  link.phase = "connecting";
  p.onMessage.addListener(function (msg) {
    if (p !== port) return;  // late message from a replaced port
    if (link.phase !== "connected" && msg && typeof msg.type === "string") {
      confirmLink();
    }
    onHostMessage(msg);
  });
  p.onDisconnect.addListener(function () {
    var err = chrome.runtime.lastError
      ? chrome.runtime.lastError.message
      : "unknown";
    if (p !== port) return;  // stale callback: that port was already replaced
    var confirmed = link.phase === "connected";
    port = null;
    log("native host disconnected: " + err);
    onLinkFailure(confirmed, "host disconnected");
  });
  log("native host port opened; waiting for the host to speak");
}

function confirmLink() {
  link.phase = "connected";
  link.reconnects = 0;
  saveLink();
  log("native host connected (confirmed by a host message)");
}

function onLinkFailure(confirmed, reason) {
  if (reconnectTimer || link.open) return;
  if (confirmed) {
    var now = Date.now();
    link.drops = link.drops.filter(function (t) { return now - t < FLAP_WINDOW_MS; });
    link.drops.push(now);
    if (link.drops.length >= MAX_CONFIRMED_DROPS) {
      openCircuit(link.drops.length + " confirmed drops within " +
                  (FLAP_WINDOW_MS / 60000) + " min");
      return;
    }
  }
  if (link.reconnects >= MAX_RECONNECTS) {
    openCircuit(reason);
    return;
  }
  var delay = RECONNECT_BACKOFF_MS[Math.min(link.reconnects,
                                            RECONNECT_BACKOFF_MS.length - 1)];
  link.reconnects += 1;
  link.phase = "backoff";
  saveLink();
  log("reconnect attempt " + link.reconnects + " in " + delay + "ms (" + reason + ")");
  reconnectTimer = setTimeout(function () {
    reconnectTimer = null;
    connectHost();
  }, delay);
}

function openCircuit(reason) {
  link.open = true;
  link.phase = "open";
  saveLink();
  log("giving up reconnecting after " + link.reconnects + " attempts (" + reason +
      "); circuit open, coordinator must fall back");
}

function operatorReset(reason) {
  // Only browser lifecycle events call this (extension reload/update,
  // browser start): actions of whoever controls this browser profile.
  if (!linkReady) { pendingReset = reason; return; }
  applyReset(reason);
  connectHost();
}

function applyReset(reason) {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  var phase = port ? link.phase : "idle";
  link = freshLink();
  link.phase = phase;
  saveLink();
  log("native host circuit reset (" + reason + ")");
}

function hostConnected() {
  return !!port;
}

// --- user authorization (RC15 candidate 4, P0-A / P0-B) -------------------------
// Nothing in a chat page may be read, observed, sent to or relayed unless the
// USER authorized that exact chat from the extension popup. There is no other
// source of authorization:
//  - a single matching tab is NOT an authorization (the old unique-tab bind is gone);
//  - a tab_id or session_id sent by the native host is NOT an authorization;
//  - a content script talking to the background is NOT an authorization;
//  - the orchestrator can only bind an already-granted chat to its session_id,
//    never create, move or widen a grant.
// A grant pins: the site, the tab, the document (Chrome's documentId: a reload or
// a cross-document navigation is a new document), the chat identity derived from
// the tab URL Chrome reports (never from the page), a generation number, the
// collaboration session_id (bound on first use), and an expiry. It lives only in
// chrome.storage.session (memory, this browser session): it survives a service
// worker restart, and is gone after an extension reload or a browser restart.
var GRANTS_KEY = "agentRelayGrants";
var GRANT_TTL_MS = 12 * 60 * 60 * 1000;
var IDENTIFY_TIMEOUT_MS = 3000;
var SITES = {
  chatgpt: { host: "chatgpt.com", origin: "https://chatgpt.com" },
  muse: { host: "muse.ai", origin: "https://muse.ai" }
};
// Host -> extension commands that touch a chat page. Everything else is refused.
var PAGE_COMMANDS = { send: true, read_latest: true, collect_dom: true, health: true };
var POPUP_PATH = "popup.html";

var grants = {};            // site key -> grant (at most one chat per site)
var genCounter = 0;         // generations are never reused (persisted)
var paused = false;         // user pause from the popup: no send, no read
var lastRevoked = {};       // site key -> {reason, at} (status only)
var grantsReady = false;
var grantsCleared = false;  // lifecycle reset happened while loading
var whenGrantsReady = [];   // tab events / host commands that arrived early
var pendingIdentify = {};   // nonce -> {tabId, done}

function randomHex(bytes) {
  var a = new Uint8Array(bytes);
  crypto.getRandomValues(a);
  return Array.prototype.map.call(a, function (b) { return ("0" + b.toString(16)).slice(-2); }).join("");
}

function siteOfUrl(url) {
  var origin;
  try { origin = new URL(url).origin; } catch (_) { return null; }
  for (var k in SITES) if (SITES[k].origin === origin) return k;
  return null;
}

// Chat identity from the URL Chrome reports for the tab (local only; never
// logged, never sent to the host). ChatGPT: the conversation id in the path; the
// new-chat page "/" has no id yet (see grantMatchesUrl). Muse: the path; the
// root page cannot identify a chat and is refused.
function chatIdentity(siteKey, url) {
  var u;
  try { u = new URL(url); } catch (_) { return { ok: false, reason: "url_unavailable" }; }
  if (!SITES[siteKey] || u.origin !== SITES[siteKey].origin) return { ok: false, reason: "navigated_away" };
  var p = u.pathname;
  if (siteKey === "chatgpt") {
    var m = p.match(/^\/(?:g\/[A-Za-z0-9_-]+\/)?c\/([A-Za-z0-9-]{8,})\/?$/);
    if (m) return { ok: true, key: "chatgpt:" + m[1], pending: false };
    if (p === "/") return { ok: true, key: null, pending: true };
    return { ok: false, reason: "not_a_chat_page" };
  }
  var path = p.replace(/\/+$/, "");
  if (!path) return { ok: false, reason: "chat_identity_unavailable" };
  return { ok: true, key: "muse:" + path, pending: false };
}

// "ok", or why the tab no longer shows the authorized chat. The only accepted
// change: a grant made on ChatGPT's new-chat page ("/", no id yet) adopts the
// FIRST conversation id that page gets, and only after Agent Relay dispatched a
// send under this grant (our message is what creates the chat). Any other
// change, including a second one, ends the grant.
function grantMatchesUrl(g, url) {
  var id = chatIdentity(g.site, url);
  if (!id.ok) return id.reason;
  if (g.chat_pending) {
    if (id.pending) return "ok";
    if (id.key && g.send_dispatched && !g.adopted) {
      g.chat_key = id.key;
      g.chat_pending = false;
      g.adopted = true;
      saveGrants();
      log("authorized new chat received its conversation id");
      return "ok";
    }
    return "chat_changed";
  }
  return id.key === g.chat_key ? "ok" : "chat_changed";
}

function validGrant(siteKey) {
  var g = grants[siteKey];
  if (!g || g.state !== "active") return null;
  if (Date.now() > g.expires_at) { revoke(siteKey, "expired"); return null; }
  return g;
}

function saveGrants() {
  var area = linkArea();
  if (!area) return;
  var value = {};
  value[GRANTS_KEY] = { grants: grants, gen: genCounter, paused: paused };
  try { area.set(value, function () {}); } catch (e) { log("grants not saved: " + e.message); }
}

function clearGrants(reason) {
  for (var k in grants) notifyDeactivate(grants[k]);
  grants = {};
  paused = false;
  grantsCleared = true;
  genCounter += 1;
  saveGrants();
  log("all chat authorizations cleared (" + reason + ")");
}

function loadGrants(done) {
  var area = linkArea();
  function finish() {
    grantsReady = true;
    var queued = whenGrantsReady;
    whenGrantsReady = [];
    queued.forEach(function (fn) { fn(); });
    done();
  }
  if (!area) { finish(); return; }
  try {
    area.get(GRANTS_KEY, function (items) {
      var saved = !chrome.runtime.lastError && items && items[GRANTS_KEY];
      if (saved && typeof saved === "object" && !grantsCleared) {
        genCounter = Math.max(genCounter, Number(saved.gen) || 0);
        paused = saved.paused === true;
        var list = saved.grants && typeof saved.grants === "object" ? saved.grants : {};
        for (var k in list) {
          var g = list[k];
          if (SITES[k] && g && g.state === "active" && g.site === k && typeof g.tab_id === "number" &&
              typeof g.document_id === "string" && typeof g.grant_id === "string") grants[k] = g;
        }
      }
      // Service-worker restart: keep a grant only if its tab still shows the
      // same chat in the same document; otherwise it is gone (never guessed).
      var keys = Object.keys(grants);
      var left = keys.length;
      if (!left) { finish(); return; }
      keys.forEach(function (k) {
        revalidate(k, function () { if (--left === 0) finish(); });
      });
    });
  } catch (e) {
    grants = {};
    finish();
  }
}

function revalidate(siteKey, done) {
  var g = grants[siteKey];
  chrome.tabs.get(g.tab_id, function (tab) {
    if (chrome.runtime.lastError || !tab) { revoke(siteKey, "restore_tab_missing"); done(); return; }
    var why = grantMatchesUrl(g, tab.url);
    if (why !== "ok") { revoke(siteKey, "restore_" + why); done(); return; }
    tabMessage(g, { type: "ping", nonce: "restore" }, function (reply, err) {
      if (err || !reply || reply.type !== "pong" || reply.active_grant !== g.grant_id) {
        revoke(siteKey, "restore_document_changed");
      }
      done();
    });
  });
}

function afterGrantsReady(fn) {
  if (grantsReady) fn(); else whenGrantsReady.push(fn);
}

function revoke(siteKey, reason) {
  var g = grants[siteKey];
  if (!g) return;
  delete grants[siteKey];
  genCounter += 1;
  lastRevoked[siteKey] = { reason: reason, at: Date.now() };
  saveGrants();
  notifyDeactivate(g);
  log("authorization ended for " + siteKey + " (" + reason + ")");
  sendToHost({ type: "authorization_event", site: siteKey, event: "revoked", reason: reason });
}

function notifyDeactivate(g) {
  try {
    chrome.tabs.sendMessage(g.tab_id, { type: "deactivate", grant_id: g.grant_id },
      { frameId: 0, documentId: g.document_id }, function () { void chrome.runtime.lastError; });
  } catch (_) { /* tab gone */ }
}

// Every message to a granted page targets the top frame of the granted
// DOCUMENT: if the page reloaded or navigated to a new document, Chrome refuses
// delivery instead of handing the command to a different page.
function tabMessage(g, msg, cb) {
  try {
    chrome.tabs.sendMessage(g.tab_id, msg, { frameId: 0, documentId: g.document_id }, function (resp) {
      var err = chrome.runtime.lastError ? chrome.runtime.lastError.message || "error" : null;
      cb(resp, err);
    });
  } catch (e) {
    cb(undefined, e.message || "error");
  }
}

function forEachGrantOnTab(tabId, fn) {
  Object.keys(grants).forEach(function (k) { if (grants[k].tab_id === tabId) fn(k, grants[k]); });
}

chrome.tabs.onRemoved.addListener(function (tabId) {
  afterGrantsReady(function () { forEachGrantOnTab(tabId, function (k) { revoke(k, "tab_closed"); }); });
});
chrome.tabs.onReplaced.addListener(function (addedId, removedId) {
  afterGrantsReady(function () { forEachGrantOnTab(removedId, function (k) { revoke(k, "tab_replaced"); }); });
});
chrome.tabs.onUpdated.addListener(function (tabId, info) {
  if (!info || typeof info.url !== "string") return;
  var url = info.url;
  afterGrantsReady(function () {
    forEachGrantOnTab(tabId, function (k, g) {
      var why = grantMatchesUrl(g, url);
      if (why !== "ok") revoke(k, why);
    });
  });
});

// --- routing: native host -> content script ---------------------------------
function resultType(type) {
  return type === "read_latest" ? "read_result" : type + "_result";
}

function routingError(msg, error, readiness) {
  log("routing: " + error);
  var out = { type: resultType(msg.type), nonce: msg.nonce || null,
    ok: false, error: error, readiness: readiness || null };
  if (msg.type === "send") out.delivery = "not_sent";
  if (msg.type === "read_latest") out.found = false;
  if (error === "not_authorized") out.authorized = false;
  sendToHost(out);
}

function sendToTab(tabId, msg, g, siteKey) {
  tabMessage(g, msg, function (resp, err) {
    if (err) {
      // The granted document is gone (reload / new document): the grant ends.
      if (/document|frame|Receiving end|Could not establish|No tab/i.test(err)) revoke(siteKey, "document_changed");
      sendToHost({
        type: resultType(msg.type),
        nonce: msg.nonce || null,
        ok: false,
        delivery: msg.type === "send" ? "uncertain" : undefined,
        error: "content_script_unreachable:" + err,
      });
      return;
    }
    if (!resp) return;
    var current = validGrant(siteKey);
    var still = current && current.grant_id === msg.grant_id && current.generation === msg.generation;
    if (!still && msg.type !== "send") {
      // Revoked while the page was answering: never relay page data.
      sendToHost({ type: resultType(msg.type), nonce: msg.nonce || null, ok: false, found: false,
                   error: "authorization_revoked" });
      return;
    }
    var out = Object.assign({}, resp);
    // Only a read_latest result may carry chat text (the reply to our send).
    if (msg.type !== "read_latest") delete out.content;
    if (msg.type === "send" && !still) out.authorization_revoked = true;
    // Provenance comes from the grant, never from what the page says.
    out.origin = SITES[siteKey].origin;
    out.tab_id = tabId;
    out.grant_id = msg.grant_id;
    out.tab_rebound = false;
    if (msg.session_id) out.session_id = msg.session_id;
    if (isReadOnlyCommand(msg.type)) out.document_readiness_verified = true;
    sendToHost(out);
  });
}

function isReadOnlyCommand(type) {
  return type === "collect_dom" || type === "read_latest" || type === "health";
}

function dispatchBoundTab(tab, msg, siteKey, g) {
  var origin = SITES[siteKey].origin;
  function originState(value) {
    if (typeof value !== "string" || !value) return "unavailable";
    try {
      var actual = new URL(value).origin;
      return actual === origin ? "match" : actual === "null" ? "opaque" : "mismatch";
    } catch (_) { return "unavailable"; }
  }
  function describe(current) {
    return {
      committed_origin: originState(current.url),
      pending_navigation: Boolean(current.pendingUrl),
      tab_state: current.status === "complete" ? "complete" :
        current.status === "loading" ? "loading" : "unknown"
    };
  }
  var readiness = describe(tab);
  if (readiness.committed_origin !== "match") {
    routingError(msg, "bound_tab_origin_mismatch", readiness);
    return;
  }
  if (!isReadOnlyCommand(msg.type)) {
    sendToTab(tab.id, msg, g, siteKey);
    return;
  }

  var settled = false;
  var deadline = setTimeout(function () {
    if (settled) return;
    settled = true;
    routingError(msg, "content_script_not_ready", readiness);
  }, 6000);
  function finish(error) {
    if (settled) return;
    settled = true;
    clearTimeout(deadline);
    if (error) routingError(msg, error, readiness);
    else sendToTab(tab.id, msg, g, siteKey);
  }
  function checkReady() {
    if (settled) return;
    chrome.tabs.get(tab.id, function (current) {
      if (settled) return;
      if (chrome.runtime.lastError || !current ||
          current.url !== tab.url || originState(current.url) !== "match") {
        finish("bound_tab_changed");
        return;
      }
      readiness = describe(current);
      if (readiness.tab_state !== "complete" || readiness.pending_navigation) {
        setTimeout(checkReady, 250);
        return;
      }
      // Only the readiness ping is polled. The requested command is
      // dispatched once after the granted document proves it has a receiver.
      tabMessage(g, { type: "ping", nonce: msg.nonce }, function (reply, err) {
        if (settled) return;
        if (!err && reply && reply.type === "pong" && reply.nonce === msg.nonce &&
            reply.active_grant === g.grant_id && reply.document_ready_state === "complete") finish();
        else setTimeout(checkReady, 250);
      });
    });
  }
  checkReady();
}

function onHostMessage(msg) {
  // msg is an envelope from the coordinator via the native host, e.g.
  // {type:"send", text:"...", nonce:"...", site:"chatgpt", session_id:"P-1"}.
  if (!msg || typeof msg.type !== "string") return;
  afterGrantsReady(function () { routeHostCommand(msg); });
}

function routeHostCommand(msg) {
  if (msg.type === "ping") {
    // Liveness of the extension; answered here, no page is contacted.
    sendToHost({ type: "pong", nonce: msg.nonce || null, origin: null, extension: "alive",
                 authorized: authSummary() });
    return;
  }
  if (!PAGE_COMMANDS[msg.type]) { routingError(msg, "unknown_command"); return; }
  var siteKey = msg.site === "chatgpt" || msg.site === "muse" ? msg.site : null;
  if (!siteKey) { routingError(msg, "unknown_site"); return; }
  if (typeof msg.tab_id !== "undefined") log("host tab_id ignored (never an authorization)");
  var g = validGrant(siteKey);
  if (!g) {
    if (msg.type === "health") {
      // Connection status only; no page is touched without a grant.
      sendToHost({ type: "health_result", nonce: msg.nonce || null, ok: false, authorized: false,
                   error: "not_authorized", extension: "alive" });
      return;
    }
    routingError(msg, "not_authorized");
    return;
  }
  if (paused && (msg.type === "send" || msg.type === "read_latest")) {
    routingError(msg, "paused_by_user");
    return;
  }
  var sid = typeof msg.session_id === "string" && msg.session_id ? msg.session_id : null;
  if (msg.type !== "health") {
    if (g.session_id && sid !== g.session_id) { routingError(msg, "session_mismatch"); return; }
    if (!g.session_id && sid) { g.session_id = sid; saveGrants(); }
  }
  chrome.tabs.get(g.tab_id, function (tab) {
    if (chrome.runtime.lastError || !tab) {
      revoke(siteKey, "tab_closed");
      routingError(msg, "authorized_tab_missing");
      return;
    }
    var why = grantMatchesUrl(g, tab.url);
    if (why !== "ok") {
      revoke(siteKey, why);
      routingError(msg, "authorization_invalid:" + why);
      return;
    }
    var cmd = {};
    for (var k in msg) if (k !== "tab_id") cmd[k] = msg[k];
    cmd.grant_id = g.grant_id;
    cmd.generation = g.generation;
    if (msg.type === "send") {
      g.send_dispatched = true;
      g.active_send = typeof msg.nonce === "string" ? msg.nonce : null;
      g.last_activity = Date.now();
      saveGrants();
    }
    dispatchBoundTab(tab, cmd, siteKey, g);
  });
}

function authSummary() {
  var out = {};
  for (var k in SITES) out[k] = !!validGrant(k);
  return out;
}

function sendToHost(obj) {
  if (!linkReady) {
    if (pendingToHost.length < MAX_PENDING_TO_HOST) pendingToHost.push(obj);
    else log("cannot forward to host: startup queue full, envelope dropped");
    return;
  }
  if (!hostConnected()) {
    log("cannot forward to host: not connected");
    return;
  }
  try {
    port.postMessage(obj);
  } catch (e) {
    log("postMessage to host failed: " + e.message);
  }
}

// --- content script / popup -> background --------------------------------------
// Only two kinds of senders exist: the popup (the user's own clicks) and the
// content scripts. Everything a content script sends is checked against the
// grant with Chrome's own sender facts (tab, frame, document, origin, URL);
// nothing it claims about itself is trusted, and nothing it sends can create
// or move a grant. An unverified message is dropped here, before any queue.
chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
  if (!msg || typeof msg.type !== "string" || !sender || sender.id !== chrome.runtime.id) return;
  if (msg.type.indexOf("ui_") === 0) {
    if (sender.url !== chrome.runtime.getURL(POPUP_PATH)) {
      log("ui request refused: not from the extension popup");
      return;
    }
    afterGrantsReady(function () { handleUi(msg, sendResponse); });
    return true;
  }
  if (!sender.tab || typeof sender.tab.id !== "number") return;
  if (msg.type === "doc_hello") { onDocHello(msg, sender); return; }
  if (msg.type === "reply_complete") { afterGrantsReady(function () { onReplyComplete(msg, sender); }); return; }
  log("content message dropped (type not accepted)");
});

function onDocHello(msg, sender) {
  var wait = typeof msg.nonce === "string" ? pendingIdentify[msg.nonce] : null;
  if (!wait || wait.tabId !== sender.tab.id || sender.frameId !== 0 ||
      typeof sender.documentId !== "string") return;
  delete pendingIdentify[msg.nonce];
  wait.done(sender.documentId, sender.tab.url);
}

function verifyContentSender(msg, sender) {
  var siteKey = siteOfUrl(sender.origin || "");
  if (!siteKey) return { error: "unknown_origin" };
  var g = validGrant(siteKey);
  if (!g) return { error: "not_authorized" };
  if (sender.tab.id !== g.tab_id) return { error: "other_tab" };
  if (sender.frameId !== 0) return { error: "not_top_frame" };
  if (sender.documentId !== g.document_id) return { error: "other_document" };
  if (msg.grant_id !== g.grant_id || msg.generation !== g.generation) return { error: "stale_generation" };
  var why = grantMatchesUrl(g, sender.tab.url || sender.url || "");
  if (why !== "ok") { revoke(siteKey, why); return { error: why }; }
  return { g: g, siteKey: siteKey };
}

function onReplyComplete(msg, sender) {
  var v = verifyContentSender(msg, sender);
  if (v.error) { log("content message dropped (" + v.error + ")"); return; }
  var g = v.g;
  // Only the reply to the send Agent Relay just made in this chat.
  if (!g.active_send || msg.nonce !== g.active_send) {
    log("content message dropped (no matching relay send)");
    return;
  }
  g.active_send = null;
  g.last_activity = Date.now();
  saveGrants();
  sendToHost({
    type: "reply_complete",
    nonce: msg.nonce,
    origin: SITES[v.siteKey].origin,
    sender: v.siteKey,
    grant_id: g.grant_id,
    session_id: g.session_id || null,
    dom_id: typeof msg.dom_id === "string" ? msg.dom_id.slice(0, 128) : null,
    content_sha256: typeof msg.content_sha256 === "string" ? msg.content_sha256 : null,
    content_len: typeof msg.content_len === "number" ? msg.content_len : null,
    tab_id: g.tab_id,
  });
}

// --- popup requests (the only way a grant is made) -------------------------------
function handleUi(msg, reply) {
  if (msg.type === "ui_status") { uiStatus(msg.tab_id, reply); return; }
  if (msg.type === "ui_grant") { uiGrant(msg.tab_id, reply); return; }
  if (msg.type === "ui_revoke") {
    var done = 0;
    forEachGrantOnTab(msg.tab_id, function (k) { revoke(k, "revoked_by_user"); done++; });
    if (SITES[msg.site] && grants[msg.site]) { revoke(msg.site, "revoked_by_user"); done++; }
    reply({ ok: true, revoked: done });
    return;
  }
  if (msg.type === "ui_pause") {
    paused = msg.paused === true;
    saveGrants();
    log(paused ? "collaboration paused by the user" : "collaboration resumed by the user");
    sendToHost({ type: "authorization_event", event: paused ? "paused" : "resumed", reason: "user" });
    reply({ ok: true, paused: paused });
    return;
  }
  if (msg.type === "ui_stop") {
    Object.keys(grants).forEach(function (k) { revoke(k, "stopped_by_user"); });
    paused = false;
    saveGrants();
    reply({ ok: true });
    return;
  }
  reply({ ok: false, error: "unknown_request" });
}

function uiStatus(tabId, reply) {
  var sites = {};
  for (var k in SITES) {
    var g = validGrant(k);
    sites[k] = { authorized: !!g, session_bound: !!(g && g.session_id),
                 waiting_for_reply: !!(g && g.active_send), since: g ? g.created_at : null,
                 last_ended: lastRevoked[k] ? lastRevoked[k].reason : null };
  }
  var base = { ok: true, sites: sites, paused: paused, host: link.phase };
  if (typeof tabId !== "number") { reply(base); return; }
  chrome.tabs.get(tabId, function (tab) {
    if (chrome.runtime.lastError || !tab) { reply(base); return; }
    var siteKey = siteOfUrl(tab.url || "");
    var id = siteKey ? chatIdentity(siteKey, tab.url) : { ok: false, reason: "unsupported_site" };
    var g = siteKey ? validGrant(siteKey) : null;
    base.tab = { site: siteKey, chat_ok: id.ok, reason: id.ok ? null : id.reason,
                 authorized_here: !!(g && g.tab_id === tabId && grantMatchesUrl(g, tab.url) === "ok") };
    reply(base);
  });
}

function uiGrant(tabId, reply) {
  if (typeof tabId !== "number") { reply({ ok: false, error: "no_active_tab" }); return; }
  chrome.tabs.get(tabId, function (tab) {
    if (chrome.runtime.lastError || !tab) { reply({ ok: false, error: "no_active_tab" }); return; }
    var siteKey = siteOfUrl(tab.url || "");
    if (!siteKey) { reply({ ok: false, error: "unsupported_site" }); return; }
    var id = chatIdentity(siteKey, tab.url);
    if (!id.ok) { reply({ ok: false, error: id.reason }); return; }
    // Learn the document from Chrome (sender.documentId of the page's answer).
    var nonce = randomHex(16);
    var timer = setTimeout(function () {
      if (!pendingIdentify[nonce]) return;
      delete pendingIdentify[nonce];
      reply({ ok: false, error: "page_not_ready_reload_the_tab" });
    }, IDENTIFY_TIMEOUT_MS);
    pendingIdentify[nonce] = { tabId: tabId, done: function (documentId, urlNow) {
      clearTimeout(timer);
      var again = chatIdentity(siteKey, urlNow || "");
      if (!again.ok || again.key !== id.key) { reply({ ok: false, error: "chat_changed" }); return; }
      if (grants[siteKey]) revoke(siteKey, "replaced_by_new_grant");
      genCounter += 1;
      var now = Date.now();
      var g = { grant_id: randomHex(16), site: siteKey, tab_id: tabId, document_id: documentId,
                chat_key: id.key, chat_pending: id.pending, adopted: false, generation: genCounter,
                state: "active", session_id: null, created_at: now, expires_at: now + GRANT_TTL_MS,
                send_dispatched: false, active_send: null, last_activity: null };
      tabMessage(g, { type: "activate", grant_id: g.grant_id, generation: g.generation }, function (resp, err) {
        if (err || !resp || resp.ok !== true || resp.grant_id !== g.grant_id) {
          reply({ ok: false, error: "page_did_not_activate" });
          return;
        }
        grants[siteKey] = g;
        saveGrants();
        log("chat authorized by the user for " + siteKey);
        sendToHost({ type: "authorization_event", site: siteKey, event: "granted", reason: "user" });
        reply({ ok: true, site: siteKey, pending_new_chat: g.chat_pending });
      });
    } };
    chrome.tabs.sendMessage(tabId, { type: "identify", nonce: nonce }, { frameId: 0 }, function () {
      if (chrome.runtime.lastError && pendingIdentify[nonce]) {
        delete pendingIdentify[nonce];
        clearTimeout(timer);
        reply({ ok: false, error: "page_not_ready_reload_the_tab" });
      }
    });
  });
}

// --- lifecycle ----------------------------------------------------------------
chrome.runtime.onStartup.addListener(function () {
  // A browser restart never restores an old authorization (session storage is
  // cleared by Chrome too); the user grants again.
  clearGrants("browser_startup");
  operatorReset("browser_startup");
});
chrome.runtime.onInstalled.addListener(function (details) {
  clearGrants("extension_" + (details && details.reason ? details.reason : "installed"));
  operatorReset("extension_" + (details && details.reason ? details.reason : "installed"));
});
// Link state and grants load in parallel; nothing connects or routes before both.
(function () {
  var left = 2;
  function one() { if (--left === 0) onLinkLoaded(); }
  loadLink(one);
  loadGrants(one);
})();
