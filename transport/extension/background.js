/**
 * Agent Relay Browser Adapter — background service worker (v1.0.0-rc4-hotfix4).
 *
 * Routes messages between the content scripts (chatgpt.com / muse.ai tabs)
 * and the native host (transport/native_host.py) over Chrome Native
 * Messaging. It holds no credentials, reads no files, runs no system
 * commands, and cannot release an approval. It only forwards envelopes.
 *
 * HOTFIX 4 (P2-C + GATE-SEAMLESS-CONTINUITY): the tab a command is
 * routed to is BOUND to the discussion session. The old code took
 * tabs[0] from every query — if several tabs of the same site are
 * open, the next round could go to the WRONG session, and seamless
 * continuity fails even without new windows. Now each site (or an
 * explicit session_id when the coordinator sends one) keeps a fixed
 * tab binding; a command reuses the bound tab, verifies it still
 * exists, and only re-binds (to the first tab of a fresh query) when
 * the bound tab is gone. Content-script messages also bind their
 * sender tab, so the tab that actually talks becomes the bound tab.
 * Re-binding is logged and reported (the result carries the tab id
 * and whether it was a fresh bind), so a round that moved sessions
 * is visible in the records, never silent.
 *
 * LEAST PRIVILEGE (condition 1):
 * - Only permissions: nativeMessaging + tabs (tabs is needed for
 *   chrome.tabs.query() below; see manifest.json). RC3 added tabs.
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

// --- routing: native host -> content script ---------------------------------
// HOTFIX 4 (P2-C + GATE-SEAMLESS-CONTINUITY): the tab is BOUND to the
// discussion session. sessionTabs maps a session key — an explicit
// session_id from the coordinator when one is sent, otherwise the
// site — to a fixed tab id. A command reuses the bound tab (verified
// to still exist) and only re-binds to the first tab of a fresh
// query when the bound tab is gone. Taking tabs[0] from every query
// would send the next round to the WRONG session when several tabs
// of the same site are open. Re-binding is logged, and the result
// carries the tab id and whether it was a fresh bind, so a round
// that moved sessions is visible in the records, never silent.
var sessionTabs = {};

function sessionKey(msg, site) {
  if (msg && typeof msg.session_id === "string" && msg.session_id) {
    return msg.session_id;
  }
  return site;
}

function sendToTab(tabId, msg, rebound) {
  chrome.tabs.sendMessage(tabId, msg, function (resp) {
    if (chrome.runtime.lastError) {
      sendToHost({
        type: msg.type + "_result",
        nonce: msg.nonce || null,
        ok: false,
        error: "content_script_unreachable:" +
          chrome.runtime.lastError.message,
      });
      return;
    }
    if (resp) {
      // Tag the result with the tab it came from, so the coordinator
      // can check the round stayed in the bound session.
      resp.tab_id = tabId;
      resp.tab_rebound = !!rebound;
      if (isReadOnlyCommand(msg.type)) resp.document_readiness_verified = true;
      sendToHost(resp);
    }
  });
}

function isReadOnlyCommand(type) {
  return type === "ping" || type === "collect_dom" ||
    type === "read_latest" || type === "health" || type === "last_sent";
}

function routingError(msg, error, readiness) {
  log("routing: " + error);
  sendToHost({ type: msg.type + "_result", nonce: msg.nonce || null,
    ok: false, error: error, readiness: readiness || null });
}

function dispatchBoundTab(tab, msg, site, rebound) {
  var origin = "https://" + site;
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
    sendToTab(tab.id, msg, rebound);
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
    else sendToTab(tab.id, msg, rebound);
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
      // dispatched once after the bound tab proves it has a receiver.
      chrome.tabs.sendMessage(tab.id, { type: "ping", nonce: msg.nonce },
        function (reply) {
          if (settled) return;
          if (!chrome.runtime.lastError && reply && reply.type === "pong" &&
              reply.nonce === msg.nonce && reply.origin === origin &&
              reply.document_ready_state === "complete") finish();
          else setTimeout(checkReady, 250);
        });
    });
  }
  checkReady();
}

function routeToSession(msg, site) {
  var key = sessionKey(msg, site);
  // An explicit tab_id in the command (coordinator-directed) wins
  // over the stored binding; it is still verified to exist first.
  var explicit = msg && typeof msg.tab_id === "number" ? msg.tab_id : null;
  if (explicit !== null) {
    chrome.tabs.get(explicit, function (tab) {
      if (chrome.runtime.lastError || !tab) {
        routingError(msg, "bound_tab_missing_explicit_rebind_required");
        return;
      }
      var changed = sessionTabs[key] !== tab.id;
      sessionTabs[key] = tab.id;
      if (changed) log("explicit tab binding accepted");
      dispatchBoundTab(tab, msg, site, changed);
    });
    return;
  }
  var bound = sessionTabs[key];
  if (bound !== undefined && bound !== null) {
    chrome.tabs.get(bound, function (tab) {
      if (chrome.runtime.lastError || !tab) {
        routingError(msg, "bound_tab_missing_explicit_rebind_required");
        return;
      }
      dispatchBoundTab(tab, msg, site, false);
    });
    return;
  }
  bindFreshTab(msg, site, key);
}

function bindFreshTab(msg, site, key) {
  chrome.tabs.query({ url: "https://" + site + "/*" }, function (tabs) {
    if (!tabs || !tabs.length) {
      sendToHost({
        type: msg.type + "_result",
        nonce: msg.nonce || null,
        ok: false,
        error: "no_tab_for_site:" + site,
      });
      return;
    }
    if (tabs.length !== 1) {
      routingError(msg, "ambiguous_site_tabs_explicit_binding_required");
      return;
    }
    var tab = tabs[0];
    sessionTabs[key] = tab.id;
    log("unique matching tab bound");
    dispatchBoundTab(tab, msg, site, true);
  });
}

function onHostMessage(msg) {
  // msg is an envelope from the coordinator via the native host, e.g.
  // {type:"send", text:"...", nonce:"...", site:"chatgpt"}.
  if (!msg || typeof msg.type !== "string") return;
  var site = msg.site === "muse" ? "muse.ai" : "chatgpt.com";
  routeToSession(msg, site);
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

// --- routing: content script -> native host ---------------------------------
// reply_complete / health / read / send results from content scripts.
chrome.runtime.onMessage.addListener(function (msg, sender) {
  if (!msg || typeof msg.type !== "string") return;
  // HOTFIX 4 (P2-C): a content script that talks is in the
  // discussion tab — bind it, so later host commands reuse this
  // tab instead of re-querying. The binding key is the sender's
  // site (or the session_id the content script was told, when one
  // was sent with the command it is answering).
  if (sender && sender.tab && typeof sender.tab.id === "number") {
    var site = sender.origin
      ? sender.origin.replace(/^https?:\/\//, "").split("/")[0]
      : null;
    if (site && sessionTabs[site] === undefined) sessionTabs[site] = sender.tab.id;
  }
  // Tag the envelope with the tab's origin so provenance is bound to the
  // page origin, not just a sender field (Security-2b).
  var envelope = Object.assign({}, msg, {
    tab_origin: sender && sender.origin ? sender.origin : null,
    tab_url_host: sender && sender.tab && sender.tab.url
      ? new URL(sender.tab.url).hostname
      : null,
  });
  sendToHost(envelope);
});

// --- lifecycle ----------------------------------------------------------------
chrome.runtime.onStartup.addListener(function () {
  operatorReset("browser_startup");
});
chrome.runtime.onInstalled.addListener(function (details) {
  operatorReset("extension_" + (details && details.reason ? details.reason : "installed"));
});
loadLink(onLinkLoaded);
