/**
 * Agent Relay Browser Adapter — background service worker (RC15 candidate 6, extension 1.0.6).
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
 * RC15 CANDIDATE 5 (P0-A, P0-B): AUTHORIZATION LIFECYCLE AND LIVE IDENTITY.
 * - A popup grant is a REQUEST with its own id, epochs and deadline:
 *   UNAUTHORIZED -> PENDING -> (armed) -> ACTIVE -> REVOKED / EXPIRED /
 *   CANCELLED. Stop, revoke, a newer request, the tab closing or navigating,
 *   and the deadline cancel it; every async callback re-checks it
 *   (requestLive) and a cancelled request can never become a grant later.
 * - Two-phase activation: "activate" only ARMS the page (it still reads
 *   nothing); the grant is stored and the page is told to "commit" only after
 *   the tab is re-verified; an armed page that gets no commit disarms itself.
 * - Before dispatching a command and again before relaying its result, the
 *   tab's CURRENT url must still be the granted chat; a result that comes back
 *   from a chat that changed is dropped (never queued, cached or forwarded).
 * - ChatGPT's new-chat page "/" is no longer authorizable (the Candidate 4
 *   "adopt the first conversation id" window is removed). Muse needs an
 *   id-like path segment.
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
// Candidate 6 (E): every pause or resume starts a new pause epoch. A command
// carries the epoch it was dispatched in; anything from an earlier epoch is
// cancelled for good, so a quick resume cannot revive a task begun before the
// pause. Persisted (monotonic) so a worker restart never goes back.
var pauseEpoch = 0;
var PAUSE_ACK_TIMEOUT_MS = 2000;
var lastRevoked = {};       // site key -> {reason, at} (status only)
var grantsReady = false;
var grantsCleared = false;  // lifecycle reset happened while loading
var whenGrantsReady = [];   // tab events / host commands that arrived early
var pendingIdentify = {};   // nonce -> {tabId, req, done}
// Candidate 5 (P0-A): grant requests. A request is valid only while it is the
// site's current request, no stop/revoke happened since it began (epochs),
// and its deadline has not passed.
var GRANT_REQUEST_TIMEOUT_MS = 10000;
var pendingGrant = {};      // site key -> current request
var authEpoch = 0;          // bumped by stop and lifecycle resets
var siteEpoch = { chatgpt: 0, muse: 0 };  // bumped by a user revoke of the site
// Review A: a request exists from the moment the popup asks, BEFORE the first
// asynchronous call; its epochs are captured then and never re-read later.
var grantSeq = 0;                          // order of user requests (newest wins)
var earlyGrant = {};                       // seq -> request whose site is not known yet
var siteLatestSeq = { chatgpt: 0, muse: 0 };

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
// logged, never sent to the host). content.js liveChatKey() applies the SAME
// rules to the page's live location. ChatGPT: the conversation id in the path;
// the new-chat page "/" has no id and is refused (candidate 5). Muse: the path,
// and only when its last segment looks like an id (letters/digits/-/_, at
// least 6 characters, at least one digit); the root and generic pages are
// refused. Whether Muse can show another chat under the same path is NOT
// proven: see docs/KNOWN-LIMITATIONS.md and the UAT gate.
function museChatKey(pathname) {
  var path = String(pathname || "").replace(/\/+$/, "");
  var segs = path.split("/").filter(function (x) { return x; });
  if (!segs.length) return null;
  var last = segs[segs.length - 1];
  if (!/^[A-Za-z0-9_-]{6,}$/.test(last) || !/[0-9]/.test(last)) return null;
  return "muse:" + path;
}

function chatIdentity(siteKey, url) {
  var u;
  try { u = new URL(url); } catch (_) { return { ok: false, reason: "url_unavailable" }; }
  if (!SITES[siteKey] || u.origin !== SITES[siteKey].origin) return { ok: false, reason: "navigated_away" };
  var p = u.pathname;
  if (siteKey === "chatgpt") {
    var m = p.match(/^\/(?:g\/[A-Za-z0-9_-]+\/)?c\/([A-Za-z0-9-]{8,})\/?$/);
    if (m) return { ok: true, key: "chatgpt:" + m[1], pending: false };
    if (p === "/") return { ok: false, reason: "new_chat_not_authorizable" };
    return { ok: false, reason: "not_a_chat_page" };
  }
  var key = museChatKey(p);
  if (!key) return { ok: false, reason: "chat_identity_unavailable" };
  return { ok: true, key: key, pending: false };
}

// "ok", or why the tab no longer shows the authorized chat. Any change ends
// the grant (candidate 5: no adoption of a new conversation id).
function grantMatchesUrl(g, url) {
  var id = chatIdentity(g.site, url);
  if (!id.ok) return id.reason === "new_chat_not_authorizable" ? "chat_changed" : id.reason;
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
  value[GRANTS_KEY] = { grants: grants, gen: genCounter, paused: paused, pause_epoch: pauseEpoch };
  try { area.set(value, function () {}); } catch (e) { log("grants not saved: " + e.message); }
}

function clearGrants(reason) {
  authEpoch += 1;
  cancelAllRequests(reason);
  for (var k in grants) notifyDeactivate(grants[k]);
  grants = {};
  paused = false;
  pauseEpoch += 1;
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
        pauseEpoch = Math.max(pauseEpoch, Number(saved.pause_epoch) || 0);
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
  cancelRequestsOnTab(tabId, "tab_closed");
  afterGrantsReady(function () { forEachGrantOnTab(tabId, function (k) { revoke(k, "tab_closed"); }); });
});
chrome.tabs.onReplaced.addListener(function (addedId, removedId) {
  cancelRequestsOnTab(removedId, "tab_replaced");
  afterGrantsReady(function () { forEachGrantOnTab(removedId, function (k) { revoke(k, "tab_replaced"); }); });
});
chrome.tabs.onUpdated.addListener(function (tabId, info) {
  if (!info || typeof info.url !== "string") return;
  var url = info.url;
  Object.keys(earlyGrant).forEach(function (k) {
    if (earlyGrant[k] && earlyGrant[k].tabId === tabId) cancelEarly(earlyGrant[k], "chat_changed");
  });
  Object.keys(pendingGrant).forEach(function (k) {
    var r = pendingGrant[k];
    // Candidate 6: ANY navigation of the tab ends a pending request, also a
    // switch away and back to the same chat (the request is not resumed).
    if (r && r.tabId === tabId) cancelRequest(r, "chat_changed");
  });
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
    if (err || !resp) { relayResult(tabId, msg, g, siteKey, resp, err); return; }
    // Candidate 5 (P0-B, layer 2): the result is relayed only if, NOW, the
    // grant is still the one the command was dispatched under and the tab
    // still shows that chat. Otherwise page data is dropped here (nothing is
    // queued, cached or forwarded) and the grant ends.
    chrome.tabs.get(tabId, function (tab) {
      var why = chrome.runtime.lastError || !tab ? "tab_closed" : grantMatchesUrl(g, tab.url);
      var current = validGrant(siteKey);
      var still = current === g && current.grant_id === msg.grant_id &&
        current.generation === msg.generation && why === "ok";
      if (!still && why !== "ok" && grants[siteKey] === g) revoke(siteKey, why);
      if (!still && msg.type !== "send") {
        sendToHost({ type: resultType(msg.type), nonce: msg.nonce || null, ok: false, found: false,
                     error: why !== "ok" ? "chat_identity_changed" : "authorization_revoked" });
        return;
      }
      relayResult(tabId, msg, g, siteKey, resp, null, still);
    });
  });
}

function relayResult(tabId, msg, g, siteKey, resp, err, stillOk) {
  (function () {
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
    var still = stillOk === true && current === g && current.grant_id === msg.grant_id &&
      current.generation === msg.generation;
    if (!still && msg.type !== "send") {
      // Revoked while the page was answering: never relay page data.
      sendToHost({ type: resultType(msg.type), nonce: msg.nonce || null, ok: false, found: false,
                   error: "authorization_revoked" });
      return;
    }
    if ((paused || msg.pause_epoch !== pauseEpoch) && msg.type === "read_latest") {
      // Review E: paused while the page was answering: no page text is relayed.
      sendToHost({ type: "read_result", nonce: msg.nonce || null, ok: false, found: false, error: "paused_by_user" });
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
  })();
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
    if (validGrant(siteKey) !== g || g.grant_id !== msg.grant_id || g.generation !== msg.generation) {
      finish("authorization_cancelled");
      return;
    }
    if ((paused || msg.pause_epoch !== pauseEpoch) && (msg.type === "send" || msg.type === "read_latest")) {
      finish("paused_by_user");
      return;
    }
    chrome.tabs.get(tab.id, function (current) {
      if (settled) return;
      if (validGrant(siteKey) !== g) { finish("authorization_cancelled"); return; }
      if (chrome.runtime.lastError || !current ||
          current.url !== tab.url || originState(current.url) !== "match") {
        finish("bound_tab_changed");
        return;
      }
      if (grantMatchesUrl(g, current.url) !== "ok") {
        revoke(siteKey, "chat_changed");
        finish("chat_identity_changed");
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
    // The grant may have ended while the tab was looked up.
    if (validGrant(siteKey) !== g) { routingError(msg, "authorization_cancelled"); return; }
    cmd.grant_id = g.grant_id;
    cmd.generation = g.generation;
    cmd.chat_key = g.chat_key;
    cmd.pause_epoch = pauseEpoch;
    if (msg.type === "send") {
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
    // Candidate 5: page data is never queued (only content-free control
    // envelopes may wait for the link).
    if (obj && (typeof obj.content !== "undefined" || obj.type !== "authorization_event")) {
      log("cannot forward to host yet: envelope dropped (not queued)");
      return;
    }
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
  wait.done(sender.documentId, sender.tab.url || "");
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
  if (msg.type === "ui_grant") { uiGrant(msg.tab_id, reply, msg.expected_url); return; }
  if (msg.type === "ui_revoke") {
    var done = 0;
    // Candidate 5: a revoke also cancels any grant still being made for this
    // tab or site (waiting for identify, activate or commit).
    Object.keys(earlyGrant).forEach(function (k) {
      if (earlyGrant[k] && earlyGrant[k].tabId === msg.tab_id) { cancelEarly(earlyGrant[k], "revoked_by_user"); done++; }
    });
    Object.keys(pendingGrant).forEach(function (k) {
      var r = pendingGrant[k];
      if (r && (r.tabId === msg.tab_id || k === msg.site)) {
        siteEpoch[k] += 1;
        cancelRequest(r, "revoked_by_user");
        done++;
      }
    });
    forEachGrantOnTab(msg.tab_id, function (k) { siteEpoch[k] += 1; });
    if (SITES[msg.site]) siteEpoch[msg.site] += 1;
    forEachGrantOnTab(msg.tab_id, function (k) { revoke(k, "revoked_by_user"); done++; });
    if (SITES[msg.site] && grants[msg.site]) { revoke(msg.site, "revoked_by_user"); done++; }
    reply({ ok: true, revoked: done });
    return;
  }
  if (msg.type === "ui_pause") {
    paused = msg.paused === true;
    pauseEpoch += 1;
    saveGrants();
    log(paused ? "collaboration paused by the user" : "collaboration resumed by the user");
    sendToHost({ type: "authorization_event", event: paused ? "paused" : "resumed", reason: "user" });
    // From here on the background dispatches and relays nothing of an earlier
    // epoch. The pages are told too (a send still before its click stops); the
    // popup is answered once every granted page confirmed, or after a timeout
    // with pages_confirmed:false (a click already under way may then end UNCERTAIN).
    var epoch = pauseEpoch, keys = Object.keys(grants), left = keys.length, confirmed = 0, answered = false;
    function answer() {
      if (answered) return;
      answered = true;
      reply({ ok: true, paused: paused, pause_epoch: epoch, pages_confirmed: confirmed === keys.length });
    }
    if (!left) { answer(); return; }
    setTimeout(answer, PAUSE_ACK_TIMEOUT_MS);
    keys.forEach(function (k) {
      var pg = grants[k];
      tabMessage(pg, { type: "pause", grant_id: pg.grant_id, generation: pg.generation, paused: paused,
                       pause_epoch: epoch }, function (resp, err) {
        if (!err && resp && resp.ok === true && resp.pause_epoch >= epoch) confirmed++;
        if (--left === 0) answer();
      });
    });
    return;
  }
  if (msg.type === "ui_stop") {
    authEpoch += 1;
    cancelAllRequests("stopped_by_user");
    Object.keys(grants).forEach(function (k) { revoke(k, "stopped_by_user"); });
    paused = false;
    pauseEpoch += 1;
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
                 pending: !!pendingGrant[k],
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

// Candidate 5 (P0-A): the grant request lifecycle.
//   PENDING   request made; waiting for the page to identify its document
//   (armed)   the page got "activate" and is armed but still reads nothing
//   ACTIVE    re-verified, stored, the page committed
//   CANCELLED stop / revoke / newer request / tab closed or navigated /
//             deadline / page refused; the popup is told so, never "success"
// requestLive(req) is checked after EVERY asynchronous step.
function requestLive(req) {
  return !!req && !req.done && pendingGrant[req.site] === req && req.authEpoch === authEpoch &&
    req.siteEpoch === siteEpoch[req.site] && Date.now() < req.deadline;
}

function cancelRequest(req, reason) {
  if (!req || req.done) return;
  req.done = true;
  req.state = "cancelled";
  clearTimeout(req.timer);
  if (pendingGrant[req.site] === req) delete pendingGrant[req.site];
  if (req.nonce) delete pendingIdentify[req.nonce];
  if (req.g) {
    // Disarm the page (it remembers the grant id as dead, so a late
    // "activate" cannot arm it again) and drop an uncommitted grant record.
    notifyDeactivate(req.g);
    if (grants[req.site] === req.g) {
      delete grants[req.site];
      genCounter += 1;
      saveGrants();
    }
  }
  log("authorization request cancelled for " + req.site + " (" + reason + ")");
  req.reply({ ok: false, error: "authorization_cancelled", reason: reason });
}

function cancelAllRequests(reason) {
  Object.keys(earlyGrant).forEach(function (k) { cancelEarly(earlyGrant[k], reason); });
  Object.keys(pendingGrant).forEach(function (k) { cancelRequest(pendingGrant[k], reason); });
}

function cancelEarly(e, reason) {
  if (!e || e.done) return;
  e.done = true;
  delete earlyGrant[e.seq];
  e.reply({ ok: false, error: "authorization_cancelled", reason: reason });
}

function cancelRequestsOnTab(tabId, reason) {
  Object.keys(earlyGrant).forEach(function (k) {
    if (earlyGrant[k] && earlyGrant[k].tabId === tabId) cancelEarly(earlyGrant[k], reason);
  });
  Object.keys(pendingGrant).forEach(function (k) {
    if (pendingGrant[k] && pendingGrant[k].tabId === tabId) cancelRequest(pendingGrant[k], reason);
  });
}

function failRequest(req, error) {
  if (!req || req.done) return;
  req.done = true;
  req.state = "failed";
  clearTimeout(req.timer);
  if (pendingGrant[req.site] === req) delete pendingGrant[req.site];
  if (req.nonce) delete pendingIdentify[req.nonce];
  if (req.g) {
    notifyDeactivate(req.g);
    if (grants[req.site] === req.g) { delete grants[req.site]; genCounter += 1; saveGrants(); }
  }
  req.reply({ ok: false, error: error });
}

function uiGrant(tabId, reply, expectedUrl) {
  if (typeof tabId !== "number") { reply({ ok: false, error: "no_active_tab" }); return; }
  // Candidate 6 (A): the target chat is REQUIRED and fixed at the click: the URL
  // Chrome gave the popup for the tab the user looked at. Without it, refuse.
  if (typeof expectedUrl !== "string" || !expectedUrl) { reply({ ok: false, error: "target_chat_missing" }); return; }
  var targetSite = siteOfUrl(expectedUrl);
  if (!targetSite) { reply({ ok: false, error: "unsupported_site" }); return; }
  var target = chatIdentity(targetSite, expectedUrl);
  if (!target.ok) { reply({ ok: false, error: target.reason }); return; }
  // One deadline for every stage of this request; registered before any async call.
  var early = { seq: ++grantSeq, tabId: tabId, site: targetSite, chat_key: target.key, authEpoch: authEpoch,
                siteEpochs: { chatgpt: siteEpoch.chatgpt, muse: siteEpoch.muse },
                deadline: Date.now() + GRANT_REQUEST_TIMEOUT_MS, done: false, reply: reply };
  earlyGrant[early.seq] = early;
  siteLatestSeq[targetSite] = early.seq;          // the newest click for this site wins
  setTimeout(function () { cancelEarly(early, "grant_request_timeout"); }, GRANT_REQUEST_TIMEOUT_MS);
  chrome.tabs.get(tabId, function (tab) {
    if (early.done) return;                       // cancelled (and answered) meanwhile
    delete earlyGrant[early.seq];
    early.done = true;
    if (chrome.runtime.lastError || !tab) { reply({ ok: false, error: "no_active_tab" }); return; }
    var siteKey = siteOfUrl(tab.url || "");
    if (!siteKey) { reply({ ok: false, error: "unsupported_site" }); return; }
    var id = chatIdentity(siteKey, tab.url);
    if (!id.ok) { reply({ ok: false, error: id.reason }); return; }
    // The chat the user saw when clicking must still be the one in the tab.
    if (siteKey !== early.site || id.key !== early.chat_key) { reply({ ok: false, error: "chat_changed" }); return; }
    if (early.authEpoch !== authEpoch || early.siteEpochs[siteKey] !== siteEpoch[siteKey] ||
        Date.now() >= early.deadline) {
      reply({ ok: false, error: "authorization_cancelled", reason: "no_longer_valid" });
      return;
    }
    if (siteLatestSeq[siteKey] !== early.seq) {   // a newer user request for this site exists
      reply({ ok: false, error: "authorization_cancelled", reason: "superseded" });
      return;
    }
    if (pendingGrant[siteKey]) cancelRequest(pendingGrant[siteKey], "superseded");
    var req = { request_id: randomHex(16), site: siteKey, tabId: tabId, chat_key: id.key, seq: early.seq,
                authEpoch: early.authEpoch, siteEpoch: early.siteEpochs[siteKey], state: "pending",
                deadline: early.deadline, done: false, g: null,
                nonce: randomHex(16), reply: reply, timer: null };
    pendingGrant[siteKey] = req;
    req.timer = setTimeout(function () { cancelRequest(req, "grant_request_timeout"); },
                           Math.max(0, early.deadline - Date.now()));
    // Learn the document from Chrome (sender.documentId of the page's answer).
    pendingIdentify[req.nonce] = { tabId: tabId, req: req, done: function (documentId, urlNow) {
      if (!requestLive(req)) { cancelRequest(req, "no_longer_valid"); return; }
      var again = chatIdentity(siteKey, urlNow || "");
      if (!again.ok || again.key !== req.chat_key) { failRequest(req, "chat_changed"); return; }
      genCounter += 1;
      var now = Date.now();
      var g = { grant_id: randomHex(16), site: siteKey, tab_id: tabId, document_id: documentId,
                chat_key: req.chat_key, generation: genCounter, request_id: req.request_id,
                state: "armed", session_id: null, created_at: now, expires_at: now + GRANT_TTL_MS,
                active_send: null, last_activity: null };
      req.g = g;
      req.state = "armed";
      tabMessage(g, { type: "activate", grant_id: g.grant_id, generation: g.generation,
                      pause_epoch: pauseEpoch, paused: paused,
                      chat_key: g.chat_key, expires_at: g.expires_at }, function (resp, err) {
        if (!requestLive(req)) { cancelRequest(req, "no_longer_valid"); notifyDeactivate(g); return; }
        if (err || !resp || resp.ok !== true || resp.grant_id !== g.grant_id) {
          failRequest(req, resp && resp.error === "chat_changed" ? "chat_changed" : "page_did_not_activate");
          return;
        }
        chrome.tabs.get(tabId, function (now2) {
          if (!requestLive(req)) { cancelRequest(req, "no_longer_valid"); notifyDeactivate(g); return; }
          if (chrome.runtime.lastError || !now2) { failRequest(req, "no_active_tab"); return; }
          if (grantMatchesUrl(g, now2.url) !== "ok") { failRequest(req, "chat_changed"); return; }
          if (grants[siteKey] && (grants[siteKey].request_seq || 0) > req.seq) {
            failRequest(req, "authorization_cancelled");
            return;
          }
          g.request_seq = req.seq;
          if (grants[siteKey]) revoke(siteKey, "replaced_by_new_grant");
          g.state = "committing";
          grants[siteKey] = g;
          saveGrants();
          tabMessage(g, { type: "commit", grant_id: g.grant_id, generation: g.generation }, function (cr, cerr) {
            if (!requestLive(req) || grants[siteKey] !== g) { cancelRequest(req, "no_longer_valid"); return; }
            if (cerr || !cr || cr.ok !== true || cr.grant_id !== g.grant_id) {
              failRequest(req, cr && cr.error === "chat_changed" ? "chat_changed" : "page_did_not_activate");
              return;
            }
            g.state = "active";
            req.state = "active";
            req.done = true;
            clearTimeout(req.timer);
            delete pendingGrant[siteKey];
            saveGrants();
            log("chat authorized by the user for " + siteKey);
            sendToHost({ type: "authorization_event", site: siteKey, event: "granted", reason: "user" });
            reply({ ok: true, site: siteKey });
          });
        });
      });
    } };
    chrome.tabs.sendMessage(tabId, { type: "identify", nonce: req.nonce }, { frameId: 0 }, function () {
      if (chrome.runtime.lastError && pendingIdentify[req.nonce]) {
        failRequest(req, "page_not_ready_reload_the_tab");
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
