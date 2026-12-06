#!/usr/bin/env node
// RC15 candidate 6 (E, page side): pause epochs in the REAL content.js. Derived from
// tests/content_js_harness.js (same stubs). Run with HARNESS_ONLY=identity HARNESS_SITE=chatgpt|muse;
// CONTENT_SOURCE=<content.js> tests another copy (positive control / mutations).
/**
 * Agent Relay Skill v1.0.0-rc4-hotfix6 — Node harness for
 * transport/extension/content.js (FIX 1 + FIX 4, HOTFIX 2 TASK 1 + 2,
 * HOTFIX 3 TASK 1, HOTFIX 4 DEFECT 1 + 2 + 3 and P2, HOTFIX 5 P2,
 * HOTFIX 6 B2/B3/B4 + ROUND 25 collector).
 *
 * Loads the REAL content.js with stubbed browser globals (window,
 * document, chrome, Event, MutationObserver) and checks the contract:
 *  - ping / health / read_latest echo the request nonce (FIX 1);
 *  - read_latest only accepts nodes that positively identify as
 *    assistant replies ([data-message-author-role='assistant']).
 *    A user message rendered as an <article> is NEVER reported as a
 *    reply; with only user articles, read_latest reports found:false
 *    (HOTFIX 2 TASK 1);
 *  - read_latest finds a reply whose own innerText is empty but
 *    whose textContent holds the text, and a reply whose role
 *    attribute sits on an empty wrapper while the turn container
 *    (parent) holds the text — WITHOUT reintroducing the generic
 *    "article" fallback (HOTFIX 4 DEFECT 2). A role node whose
 *    parent is MAIN still reports found:false (the parent walk
 *    never reaches the whole conversation);
 *  - the completion watch reports the assistant reply and never a
 *    user message (HOTFIX 2 TASK 1);
 *  - send returns ok:true + delivery:"message_sent" only after a NEW
 *    user message node appears in the DOM with the composer cleared,
 *    and reports the new node's data-message-id (FIX 4 + HOTFIX 2
 *    TASK 2: MESSAGE_SENT, not RESPONSE_COMPLETED);
 *  - a send of text that already exists in history, where the
 *    composer clears but NO new node appears, returns ok:false +
 *    delivery:"uncertain" (HOTFIX 2 TASK 2);
 *  - an old user message node whose content changes IN PLACE (same
 *    dom_id, new text, NO new node) is NOT treated as a new message:
 *    the send returns ok:false + delivery:"uncertain" (HOTFIX 3
 *    TASK 1 — ChatGPT's adversarial test: old node "old-id" with
 *    its text changed in place must not produce message_sent);
 *  - a send whose message was genuinely delivered but the user-node
 *    check missed it is confirmed via the corroborating signal —
 *    composer cleared AND the AI started replying (a new assistant
 *    reply block appeared, or the stop button appeared) — and
 *    reports confirmation:"reply_started" (HOTFIX 4 DEFECT 1);
 *  - a slow page render (the new user node appears after 6.5s) is
 *    still confirmed within the longer 10s timeout (HOTFIX 4
 *    DEFECT 1 + DEFECT 3; the old 5s timeout gave up first);
 *  - a send whose text the page re-renders with different
 *    whitespace is still confirmed by the normalised text match
 *    (HOTFIX 4 DEFECT 1);
 *  - a send whose button is disabled until React syncs (enabled
 *    after 1.2s) waits for the input state before clicking and is
 *    confirmed (HOTFIX 4 P2 / DEFECT 3);
 *  - a send whose button does NOT exist while the composer is empty
 *    and only appears after text is typed is confirmed: doSend
 *    fills first, waits (on actual DOM state) for the button, then
 *    clicks once (HOTFIX 4 P2-A — the ATTEMPT-07 order bug); and
 *    when the button NEVER appears after the input, the result is
 *    not_sent (never clicked), not UNCERTAIN;
 *  - a send whose button EXISTS but NEVER enables after the input
 *    returns not_sent with send_button_never_enabled and NEVER
 *    clicks (HOTFIX 5 P2 — the ATTEMPT-08 failure: Hotfix4
 *    clicked the disabled button, a DOM no-op, and the
 *    confirmation timed out as UNCERTAIN); a send whose fill does
 *    not stick returns not_sent with composer_input_not_accepted
 *    immediately (fast-fail) and never clicks (HOTFIX 5 P2);
 *  - health with an EMPTY composer (no send button — the normal
 *    state before typing) reports ok:true (HOTFIX 4 P2-A; the old
 *    rule wrongly required the button too);
 *  - read_latest retries briefly when no assistant node is found
 *    on the first check, so a reply that is still rendering is
 *    found (HOTFIX 4 DEFECT 2 / P2-B);
 *  - a send that cannot be confirmed returns ok:false +
 *    delivery:"uncertain" and never auto-resends (FIX 4);
 *  - the send / read_latest listeners keep the async response
 *    channel open (return true) so the ACK is not lost.
 *  - HOTFIX 6 (B2/B3): multi-strategy recognition. A user node
 *    carrying an ALTERNATE role attribute (data-author-role), a
 *    node whose role attribute sits on an empty wrapper whose
 *    turn ARTICLE holds the text, a user turn with NO role marker
 *    at all (found via the sent-text anchor), and an assistant
 *    reply found via the turn-after-user-turn fallback are all
 *    recognised; the ATTEMPT-09 exact scenario (message delivered
 *    + reply present, primary selectors missing both) is now
 *    recognised. A bare turn echoing the sent text is NEVER
 *    reported as a reply. Unconfirmed sends and not-found reads
 *    carry a de-sensitized diagnostic inventory (never message
 *    content);
 *  - HOTFIX 6 (B4, ROUND 25): a hidden tab's send records a
 *    button time series (before input, after input, during the
 *    wait, at timeout / button found) with visibilityState, so
 *    the four button states are distinguishable;
 *  - HOTFIX 6 (ROUND 25): the optional read-only de-sensitized
 *    DOM collector (collect_dom) finds both test markers, reports
 *    the role-selector counts and the node structures, never
 *    returns message content, and proves the key diagnostic
 *    (found=true with role count 0).
 *
 * The stub DOM simulates the chat app: the send button's click()
 * clears the composer and appends a user message element — unless
 * simulateApp is false (nothing happens), "clear-only" (composer
 * clears but no new node appears — the duplicate-text trap),
 * "mutate-old" (composer clears and the EXISTING old node's text
 * changes in place to the sent text, but NO new node appears — the
 * HOTFIX 3 TASK 1 trap), "slow" (composer clears at once, the new
 * user node appears after 6.5s), "reply-only" (composer clears and
 * an assistant reply appears, but NO user node — the HOTFIX 4
 * DEFECT 1 trap), "streaming-only" (composer clears and the stop
 * button appears, but NO user node and NO reply text yet), or
 * "normalize" (the new user node is appended with whitespace
 * collapsed). This is a simulation of the page, not real
 *
 * Usage: node tests/content_js_harness.js
 * Prints one JSON object to stdout and exits 0 only if every check
 * passes. Run via tests/test_content_js.py.
 */
"use strict";

const fs = require("fs");
const path = require("path");
const vm = require("vm");

// --- stub DOM -------------------------------------------------------------
let composerPresent = true; // toggle for the missing-composer test
// true: click() appends a new user message; false: nothing happens;
// "clear-only": composer clears but NO new node appears;
// "mutate-old": composer clears and the EXISTING old node's text
// changes in place to the sent text, but NO new node appears;
// "slow": composer clears at once, the new user node appears after
// 6.5s; "reply-only": composer clears and an assistant reply
// appears, but NO user node; "streaming-only": composer clears and
// the stop button appears, but NO user node and NO reply text yet;
// "normalize": the new user node is appended with whitespace
// collapsed.
let simulateApp = true;
// The send button is DYNAMIC: it does not exist while the composer
// is empty — it only appears after text is typed (ATTEMPT-07).
// sendButtonPresent=false models that state. When
// sendButtonAppearsAfterInput is true, an input event on the
// composer makes the button appear after 200ms (React rendering).
let sendButtonPresent = true;
let sendButtonAppearsAfterInput = false;
// HOTFIX 5 (P2, ATTEMPT-08): sendButtonClicks counts every
// click() invocation, including no-ops on a disabled button (a
// real DOM click on a disabled button does nothing, but the call
// still happened — and that is exactly the Hotfix4 bug: it
// clicked a disabled button and the confirmation then timed out
// as UNCERTAIN instead of an honest not_sent). fillSticks=false
// models an input the page never accepts: the native setter runs
// but the composer's value does not change, so composerHasText
// is false right after the fill.
let sendButtonClicks = 0;
let fillSticks = true;
// The stop button (streaming indicator): present only while a reply
// is streaming.
let stopButtonPresent = false;
const userMessages = []; // {innerText, getAttribute, id} — role=user
const userArticles = []; // <article> nodes — user messages rendered
                          // as articles (the HOTFIX 2 TASK 1 trap)
const replyBlocks = []; // {innerText, getAttribute, id} — assistant
// HOTFIX 6 (B2/B3): alternate role-attribute nodes and role-less
// turn nodes, for the multi-strategy recognition tests. The
// content script must find a user/assistant node whose role marker
// is an ALTERNATE attribute (data-author-role), or a turn with no
// role marker at all (found only via the sent-text anchor or the
// turn-after-user-turn fallback).
const userAltMessages = []; // role=user via data-author-role
const replyAltBlocks = []; // role=assistant via data-author-role
const observedBubbles = [];
const bareTurns = []; // turns with data-message-id but NO role marker
// HOTFIX 6: where the click handler appends the new user node.
// "primary" (default): userMessages with the primary role attr;
// "alt": userAltMessages with data-author-role='user';
// "turn": a role node on an empty wrapper whose parent is a turn
//   ARTICLE holding the text (the turn-container walk);
// "bare": bareTurns, a turn with no role marker at all.
let userNodeRoleMode = "primary";
// HOTFIX 6 (B4): how long after the input event the send button
// appears (React rendering). 200ms by default; the hidden-tab
// test sets it to 8000ms.
let sendButtonAppearDelayMs = 200;
let messageCounter = 0; // fresh data-message-id for appended nodes

function makeNode(text, messageId, opts) {
  // opts: {textContent, parentElement, tagName} — lets a test model a
  // node whose innerText is empty but whose textContent holds the
  // text, or a role attribute on an empty wrapper whose turn
  // container (parentElement) holds the text.
  // HOTFIX 6: opts.roleAttr / opts.roleValue model a node carrying
  // an ALTERNATE role attribute (e.g. data-author-role='user');
  // opts.classes models the class list (for the DOM collector).
  opts = opts || {};
  return {
    innerText: text,
    textContent: ("textContent" in opts) ? opts.textContent : text,
    parentElement: opts.parentElement || null,
    tagName: opts.tagName || "DIV",
    id: "",
    _mid: messageId || null,
    classList: opts.classes ? opts.classes.slice() : [],
    getAttribute(name) {
      if (name === "data-message-id") return this._mid;
      if (opts.roleAttr && name === opts.roleAttr) return opts.roleValue;
      return null;
    },
    hasAttribute(name) {
      return this.getAttribute(name) !== null;
    },
  };
}

function observedBubble(text, quoted = false) {
  const leaf = makeNode(text, null, {
    classes: ["text-size-chat", "whitespace-pre-wrap"],
  });
  leaf.closest = () => quoted ? {} : null;
  const bubble = makeNode(text, null, {
    classes: ["bg-user-message", "text-user-message"],
  });
  bubble.querySelectorAll = (selector) =>
    selector === ".text-size-chat.whitespace-pre-wrap" ? [leaf] : [];
  bubble.closest = () => quoted ? {} : null;
  return bubble;
}

const textareaProto = {};
Object.defineProperty(textareaProto, "value", {
  configurable: true,
  // content.js calls this setter via the native-setter trick; it only
  // needs `set` to exist and to assign on the element.
  // HOTFIX 5 (P2): when fillSticks is false the setter runs but
  // the value does not stick — the page never accepted the input.
  set(v) { if (fillSticks) { this.value = v; } },
});

const composer = {
  tagName: "TEXTAREA",
  value: "",
  disabled: false,
  dispatchEvent(ev) {
    this._events = this._events || [];
    this._events.push(ev.type);
    // HOTFIX 4 (P2-A): the send button appears only after text is
    // typed. When the "button-after-input" mode is on, an input
    // event on the composer makes the button appear after a short
    // delay (React rendering the button).
    if (ev.type === "input" && sendButtonAppearsAfterInput &&
        !sendButtonPresent) {
      setTimeout(() => { sendButtonPresent = true; },
                 sendButtonAppearDelayMs);
    }
  },
  getAttribute() { return null; },
  id: "",
};

const stopButton = {
  tagName: "BUTTON",
  disabled: false,
  click() {},
  dispatchEvent() {},
  getAttribute() { return null; },
  id: "",
};

const sendButton = {
  tagName: "BUTTON",
  disabled: false,
  click() {
    // HOTFIX 5 (P2): count every click() invocation, then be a
    // no-op when disabled — a real DOM click on a disabled button
    // does nothing (the ATTEMPT-08 failure: Hotfix4 clicked the
    // disabled button, nothing was submitted, the text stayed in
    // the composer, and confirmation timed out as UNCERTAIN).
    sendButtonClicks += 1;
    if (this.disabled) return;
    // Simulate the chat app accepting the message: it clears the
    // composer and appends the new user message to the history.
    if (simulateApp === false) return;
    const text = composer.value;
    composer.value = "";
    if (simulateApp === "clear-only") return; // no new node appears
    if (simulateApp === "mutate-old") {
      // HOTFIX 3 TASK 1 trap: change the EXISTING old node's text
      // in place to the sent text, but append NO new node. The old
      // (dom_id, text) pair check wrongly treated this as a new
      // message; the new dom_id-identity rule must not.
      if (userMessages.length > 0) userMessages[0].innerText = text;
      return;
    }
    if (simulateApp === "slow") {
      // Composer clears at once; the new user node appears after
      // 6.5s (a slow page render — the HOTFIX 4 DEFECT 1 trap).
      setTimeout(() => {
        messageCounter += 1;
        userMessages.push(makeNode(
          text, "msg-" + messageCounter,
          { roleAttr: "data-message-author-role", roleValue: "user" }));
      }, 6500);
      return;
    }
    if (simulateApp === "reply-only") {
      // Composer clears and an assistant reply appears, but NO
      // user node — the HOTFIX 4 DEFECT 1 corroborating-signal trap.
      // The reply node carries its role attribute (as in a real
      // DOM), so the Hotfix6 text-anchor strategy can tell it
      // apart from a user node: a reply whose text contains the
      // sent text must never be mistaken for the sent message.
      messageCounter += 1;
      replyBlocks.push(makeNode(
        "AI reply to: " + text, "msg-a" + messageCounter,
        { roleAttr: "data-message-author-role",
          roleValue: "assistant" }));
      return;
    }
    if (simulateApp === "streaming-only") {
      // Composer clears and the stop button appears, but NO user
      // node and NO reply text yet.
      stopButtonPresent = true;
      return;
    }
    if (simulateApp === "normalize") {
      // The page re-renders the sent text with different
      // whitespace; the new node carries the collapsed text.
      messageCounter += 1;
      userMessages.push(makeNode(
        text.replace(/\s+/g, " ").trim(), "msg-" + messageCounter,
        { roleAttr: "data-message-author-role", roleValue: "user" }));
      return;
    }
    // HOTFIX 6: where the new user node lands depends on the
    // recognition mode under test (primary / alternate role
    // attribute / role on an empty wrapper whose turn ARTICLE
    // holds the text / no role marker at all). Role nodes carry
    // their role attribute (as in a real DOM) so the text-anchor
    // strategy can tell a user node from an assistant node.
    messageCounter += 1;
    if (userNodeRoleMode === "observed") {
      observedBubbles.push(observedBubble(text));
      return;
    }
    if (userNodeRoleMode === "alt") {
      userAltMessages.push(makeNode(
        text, "msg-" + messageCounter,
        { roleAttr: "data-author-role", roleValue: "user" }));
      return;
    }
    if (userNodeRoleMode === "turn") {
      const turn = makeNode(text, "msg-" + messageCounter + "-turn",
                            { tagName: "ARTICLE" });
      userMessages.push(makeNode(
        "", null,
        { parentElement: turn,
          roleAttr: "data-message-author-role", roleValue: "user" }));
      return;
    }
    if (userNodeRoleMode === "bare") {
      bareTurns.push(makeNode(text, "msg-" + messageCounter));
      return;
    }
    userMessages.push(makeNode(
      text, "msg-" + messageCounter,
      { roleAttr: "data-message-author-role", roleValue: "user" }));
  },
  dispatchEvent() {},
  getAttribute() { return null; },
  id: "",
};

const container = {
  tagName: "MAIN",
  // The collector scopes its queries to main when the element
  // supports querySelectorAll (as in a real DOM); delegate to the
  // document stub so the harness exercises that path.
  querySelectorAll(sel) { return documentStub.querySelectorAll(sel); },
};

const documentStub = {
  readyState: "complete",
  body: { tagName: "BODY" },
  // HOTFIX 6 (B4): the tab visibility state. Tests set this to
  // "hidden" for the minimised-tab scenarios; the content script
  // reads it via document.visibilityState.
  visibilityState: "visible",
  querySelector(sel) {
    if (sel === "#prompt-textarea") return composerPresent ? composer : null;
    if (sel === "form textarea") return composerPresent ? composer : null;
    if (sel === "textarea") return composerPresent ? composer : null;
    if (sel === "button[data-testid='send-button']") return sendButtonPresent ? sendButton : null;
    if (sel === "button[aria-label='Send prompt']") return sendButtonPresent ? sendButton : null;
    if (sel === "form button[type='submit']") return sendButtonPresent ? sendButton : null;
    if (sel === "button[data-testid='stop-button']") return stopButtonPresent ? stopButton : null;
    // muse.ai (identity mode, HARNESS_SITE=muse): Muse's send button selector.
    if (SITE_KEY === "muse" && sel === "button[aria-label='Send']") return sendButtonPresent ? sendButton : null;
    if (sel === "main") return container;
    if (sel === "[contenteditable='true']") return null;
    return null;
  },
  querySelectorAll(sel) {
    // HOTFIX 6: the content script queries with a comma-joined
    // selector (queryUnion) for multi-strategy recognition. A real
    // DOM returns document order; the stub concatenates the parts
    // in selector order and dedupes by identity. Test scenarios
    // are built so that order matches document order.
    if (sel.indexOf(",") !== -1) {
      const out = [];
      for (const part of sel.split(",")) {
        for (const el of this.querySelectorAll(part.trim())) {
          if (out.indexOf(el) === -1) out.push(el);
        }
      }
      return out;
    }
    if (sel === "[data-message-author-role='assistant']") return replyBlocks;
    if (sel === "[data-message-author-role='user']") return userMessages;
    if (sel === "[data-author-role='assistant']" ||
        sel === "[data-role='assistant']" ||
        sel === "[data-sender='assistant']") return replyAltBlocks;
    if (sel === "[data-author-role='user']" ||
        sel === "[data-role='user']" ||
        sel === "[data-sender='user']") return userAltMessages;
    if (sel === ".bg-user-message") return observedBubbles;
    if (sel === "article") return userArticles;
    if (sel === "[data-message-id]") {
      // Every turn in the conversation, in the order the stub's
      // arrays are concatenated (test scenarios are built so this
      // matches document order). Turns are the nodes carrying a
      // data-message-id; role nodes on empty wrappers are not
      // turns themselves (their turn ARTICLE is).
      const out = [];
      for (const arr of [userMessages, replyBlocks, userArticles,
                         userAltMessages, replyAltBlocks, bareTurns]) {
        for (const el of arr) {
          if (el._mid !== null && el._mid !== undefined &&
              out.indexOf(el) === -1) out.push(el);
        }
      }
      return out;
    }
    if (sel === "*") {
      // Every node the stub knows about (the DOM collector's
      // descendant scan). Turn ARTICLEs that are only reachable as
      // a parentElement are not listed here — the collector's
      // structure walk reaches them via parentElement.
      const out = [];
      for (const arr of [userMessages, replyBlocks, userArticles,
                         userAltMessages, replyAltBlocks, bareTurns]) {
        for (const el of arr) {
          if (out.indexOf(el) === -1) out.push(el);
        }
      }
      return out;
    }
    return [];
  },
  addEventListener() {},
};

// MutationObserver stub: the content script's completion watch
// observes the chat container; tests fire the callback on demand.
class MutationObserverStub {
  constructor(cb) {
    this.cb = cb;
    MutationObserverStub.instances.push(this);
  }
  observe() {}
  disconnect() {}
}
MutationObserverStub.instances = [];
MutationObserverStub.fireAll = function () {
  MutationObserverStub.instances.forEach((o) => o.cb());
};

const sentMessages = []; // chrome.runtime.sendMessage records

// RC15 candidate 5: HARNESS_SITE=muse runs the page as muse.ai; the live
// location (pathname) is what content.js checks the chat identity against.
const SITE_KEY = process.env.HARNESS_SITE === "muse" ? "muse" : "chatgpt";
const PATHS = SITE_KEY === "muse" ? { a: "/chat/m-harness01", b: "/chat/m-harness02" }
                                  : { a: "/c/harness-0001", b: "/c/harness-0002" };
const CHAT_KEY = SITE_KEY === "muse" ? "muse:" + PATHS.a : "chatgpt:harness-0001";
const windowStub = {
  location: SITE_KEY === "muse" ? { hostname: "muse.ai", origin: "https://muse.ai", pathname: PATHS.a }
                                : { hostname: "chatgpt.com", origin: "https://chatgpt.com", pathname: PATHS.a },
  HTMLTextAreaElement: { prototype: textareaProto },
  HTMLInputElement: { prototype: {} },
  MutationObserver: MutationObserverStub,
  // crypto intentionally undefined: sha256Hex resolves null (hash
  // unavailable) — the coordinator re-hashes on receipt.
};
// Identity mode (candidate 5): a controllable digest, so a chat switch can
// happen WHILE a hash is pending (globalThis.__digestGate = [] holds it).
if (process.env.HARNESS_ONLY === "identity") {
  windowStub.crypto = { subtle: { digest(alg, data) {
    return new Promise((resolve) => {
      const done = () => resolve(new Uint8Array(32).buffer);
      if (Array.isArray(globalThis.__digestGate)) globalThis.__digestGate.push(done); else done();
    });
  } } };
}

let onMessageListener = null;
const chromeStub = {
  runtime: {
    onMessage: {
      addListener(fn) { onMessageListener = fn; },
    },
    sendMessage(msg) { sentMessages.push(msg); },
    // candidate 4: the content script only obeys its own extension's background
    id: "harness-ext",
  },
};

function EventStub(type, opts) {
  this.type = type;
  this.bubbles = !!(opts && opts.bubbles);
}

// --- load the real content script ------------------------------------------
globalThis.window = windowStub;
globalThis.document = documentStub;
globalThis.chrome = chromeStub;
globalThis.Event = EventStub;
// content.js calls the bare `new MutationObserver(...)` constructor,
// so it must exist as a global, not only on window.
globalThis.MutationObserver = MutationObserverStub;

// CONTENT_SOURCE: test another content.js (positive control / mutation tests).
const contentPath = process.env.CONTENT_SOURCE || path.join(__dirname, "..", "transport", "extension",
                              "content.js");
const src = fs.readFileSync(contentPath, "utf-8");
vm.runInThisContext(src.replace(/\}\)\(\);\s*$/,
  "globalThis.__harnessTx = function () { tx = { a: activation, nonce: \"harness-tx\", preEls: [], clicked: true }; }; globalThis.__harnessStartWatch = function (n) { tx = { a: activation, nonce: n, preEls: [], clicked: true }; startCompletionWatch(activation, n); }; globalThis.confirmObservedBubble = confirmObservedBubble; globalThis.confirmMarkerCorroboratedBubble = confirmMarkerCorroboratedBubble; globalThis.resetRC14Anchor = function () { lastConfirmedUserTurn = null; }; globalThis.__harnessAnchor = function (el) { lastConfirmedUserTurn = el; }; })();"),
  { filename: "content.js" });

if (typeof onMessageListener !== "function") {
  console.log(JSON.stringify({
    all_pass: false,
    checks: [{ name: "listener_registered", pass: false,
               detail: "content.js did not register onMessage listener" }],
  }, null, 2));
  process.exit(1);
}

// --- dispatch helper --------------------------------------------------------
function dispatch(msg) {
  let response;
  let responded = false;
  const sendResponse = (resp) => { response = resp; responded = true; };
  // candidate 4: every page command carries the grant the background added.
  // candidate 5: "activate" carries the chat identity and expiry and only
  // arms the page; the harness commits right after it (as the background
  // does after re-verifying the tab) unless no_commit is set.
  // A bare {type:"deactivate"} stays bare (ends whatever is active) so the
  // harness can re-activate "g-harness" afterwards; content.js remembers a
  // NAMED deactivated grant id as dead (candidate 5), exactly as it should.
  if (msg.type !== "deactivate") msg = Object.assign({ grant_id: "g-harness", generation: 1 }, msg);
  if (msg.type === "activate") {
    msg = Object.assign({ chat_key: CHAT_KEY, expires_at: Date.now() + 3600 * 1000 }, msg);
  }
  const ret = onMessageListener(msg, { id: "harness-ext" }, sendResponse);
  if (msg.type === "activate" && !msg.no_commit && response && response.ok) {
    onMessageListener({ type: "commit", grant_id: msg.grant_id, generation: msg.generation },
                      { id: "harness-ext" }, () => {});
  }
  return {
    ret,
    respondedNow: () => responded,
    wait: (timeoutMs = 8000) => new Promise((resolve) => {
      const t0 = Date.now();
      (function poll() {
        if (responded) return resolve(response);
        if (Date.now() - t0 > timeoutMs) return resolve(undefined);
        setTimeout(poll, 20);
      })();
    }),
  };
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// --- checks -----------------------------------------------------------------
const checks = [];
function check(name, cond, detail) {
  checks.push({ name, pass: !!cond, detail: detail || "" });
}

// --- candidate 4 (P0-B): revocation stops observing, reading and reporting -----------
async function authChecks() {
    replyBlocks.length = 0;
    userArticles.length = 0;
    sentMessages.length = 0;
    const diag0 = globalThis.__agentRelayDiag();
    // T18: the user revokes while the reply watch runs: nothing is reported, the watch is gone
    __harnessStartWatch("w-rev");
    replyBlocks.push(makeNode("SYNTH-REPLY-AFTER-REVOKE", "msg-rev"));
    await dispatch({ type: "deactivate" }).wait();
    MutationObserverStub.fireAll();
    await sleep(3600);
    const diag1 = globalThis.__agentRelayDiag();
    check("T18_revoke_stops_the_watch_and_reports_nothing",
          sentMessages.length === 0 && diag1.watching === false && diag1.active === false &&
          diag1.counts.reply_reads === diag0.counts.reply_reads, JSON.stringify({ diag0, diag1, sentMessages }));
    const r = await dispatch({ type: "read_latest", nonce: "n-after-revoke" }).wait();
    const s = await dispatch({ type: "send", text: "after revoke", nonce: "n-send-after-revoke" }).wait();
    check("T18b_commands_after_revoke_refused_without_reading",
          r.error === "not_authorized" && s.error === "not_authorized" && s.delivery === "not_sent" &&
          globalThis.__agentRelayDiag().counts.reply_reads === diag0.counts.reply_reads, JSON.stringify([r, s]));
    // T19: revoke while the settle timer is pending (async callback after revoke)
    await dispatch({ type: "activate", grant_id: "g-harness", generation: 2 }).wait();
    __harnessStartWatch("w-race");
    replyBlocks.push(makeNode("SYNTH-REPLY-RACE", "msg-race"));
    MutationObserverStub.fireAll();          // settle timer armed (3 s)
    await sleep(500);
    await dispatch({ type: "deactivate" }).wait();
    await sleep(3400);
    check("T19_pending_timer_after_revoke_transmits_nothing", sentMessages.length === 0, JSON.stringify(sentMessages));
    // T24: a command with the previous generation is refused after re-activation
    await dispatch({ type: "activate", grant_id: "g-harness", generation: 3 }).wait();
    const old = await dispatch({ type: "health", nonce: "n-old-gen", generation: 2 }).wait();
    check("T24_old_generation_refused", old.error === "not_authorized", JSON.stringify(old));
    // only the extension's own background is obeyed (not a page / other tab)
    let answered = false;
    const keep = onMessageListener({ type: "read_latest", grant_id: "g-harness", generation: 3, nonce: "n-tab" },
                                   { id: "harness-ext", tab: { id: 9 } }, () => { answered = true; });
    const keep2 = onMessageListener({ type: "read_latest", grant_id: "g-harness", generation: 3, nonce: "n-other" },
                                    { id: "other-extension" }, () => { answered = true; });
    check("only_own_background_is_obeyed", keep === false && keep2 === false && !answered);
    await dispatch({ type: "deactivate" }).wait();
    replyBlocks.length = 0;
    userArticles.length = 0;
  }

// --- candidate 5 (P0-B layer 1 + P0-A page side): live chat identity ----------------------
// Every B check switches the page's chat (SPA: same document, new location)
// at a different step and requires that NOTHING of the new chat is read,
// hashed or forwarded: the counters below must not move after the switch.
function snap() {
  const c = globalThis.__agentRelayDiag().counts;
  return { reads: c.reply_reads, hashes: c.hashes, sent: sentMessages.length, clicks: sendButtonClicks };
}
function delta(a, b) { return { reads: b.reads - a.reads, hashes: b.hashes - a.hashes, sent: b.sent - a.sent, clicks: b.clicks - a.clicks }; }
const zero = (d) => d.reads === 0 && d.hashes === 0 && d.sent === 0;
let identGen = 100;
async function fresh(opts) {
  opts = opts || {};
  replyBlocks.length = 0; userMessages.length = 0; userArticles.length = 0; sentMessages.length = 0;
  globalThis.__digestGate = null;
  simulateApp = true; sendButtonPresent = true; sendButtonAppearsAfterInput = false; sendButtonAppearDelayMs = 200;
  composer.value = ""; stopButtonPresent = false;
  windowStub.location.pathname = PATHS.a;
  await dispatch({ type: "deactivate" }).wait();
  identGen += 1;
  await dispatch(Object.assign({ type: "activate", grant_id: "g-ident", generation: identGen }, opts)).wait();
  if (!opts.no_tx) {
    __harnessTx();
    // Muse relays a reply only after a confirmed relay send (its anchor).
    if (SITE_KEY === "muse") {
      const u = makeNode("SYNTH-RELAY-SENT", "msg-u" + identGen, { roleAttr: "data-message-author-role", roleValue: "user" });
      userMessages.push(u);
      __harnessAnchor(u);
    }
  }
  return identGen;
}
const go = (which) => { windowStub.location.pathname = PATHS[which]; };
// On Muse the page's verified reply node is a message item with role
// "assistant" on the agent side (content.js museExact).
const assistant = (text, id) => {
  const n = makeNode(text, id, { roleAttr: "data-message-author-role", roleValue: "assistant" });
  if (SITE_KEY === "muse") {
    const base = n.getAttribute.bind(n);
    const extra = { "data-message-item": "true", "data-message-role": "assistant", "data-message-side": "agent" };
    n.getAttribute = (name) => (name in extra ? extra[name] : base(name));
  }
  return n;
};
const cmdOf = (gen, m) => Object.assign({ grant_id: "g-ident", generation: gen }, m);

async function identityChecks() {
  const S = SITE_KEY;
  let gen = await fresh();
  replyBlocks.push(assistant("SYNTH-SAME-CHAT-REPLY", "msg-b00"));
  let r = await dispatch(cmdOf(gen, { type: "read_latest", nonce: "b00" })).wait();
  check("B00_" + S + "_control_same_chat_read_works", r && r.found === true && r.content === "SYNTH-SAME-CHAT-REPLY",
        JSON.stringify(r));

  // B01 the chat switched before the read arrived
  gen = await fresh();
  replyBlocks.push(assistant("SYNTH-OTHER-CHAT-B01", "msg-b01"));
  go("b");
  let s0 = snap();
  r = await dispatch(cmdOf(gen, { type: "read_latest", nonce: "b01" })).wait();
  check("B01_" + S + "_switch_before_read_nothing_read", r && r.found === false && !("content" in r) && zero(delta(s0, snap())),
        JSON.stringify([r, delta(s0, snap())]));

  // B02 the chat switches during the read retry loop; the new chat's reply appears
  gen = await fresh();
  s0 = snap();
  let pending = dispatch(cmdOf(gen, { type: "read_latest", nonce: "b02" }));
  await sleep(300);
  go("b");
  replyBlocks.push(assistant("SYNTH-OTHER-CHAT-B02", "msg-b02"));
  r = await pending.wait();
  check("B02_" + S + "_switch_during_read_retry_nothing_read", r && r.found === false && !("content" in r) &&
        zero(delta(s0, snap())), JSON.stringify([r, delta(s0, snap())]));

  // B03 the chat switches while the reply hash is pending
  gen = await fresh();
  replyBlocks.push(assistant("SYNTH-SAME-CHAT-B03", "msg-b03"));
  globalThis.__digestGate = [];
  pending = dispatch(cmdOf(gen, { type: "read_latest", nonce: "b03" }));
  await sleep(50);
  go("b");
  s0 = snap();
  globalThis.__digestGate.forEach((f) => f()); globalThis.__digestGate = null;
  r = await pending.wait();
  check("B03_" + S + "_switch_during_hash_result_dropped", r && r.found === false && !("content" in r) &&
        zero(delta(s0, snap())), JSON.stringify([r, delta(s0, snap())]));

  // B04 the chat switches before the completion observer fires
  gen = await fresh();
  __harnessStartWatch("w-b04");
  go("b");
  s0 = snap();
  replyBlocks.push(assistant("SYNTH-OTHER-CHAT-B04", "msg-b04"));
  MutationObserverStub.fireAll();
  await sleep(3400);
  check("B04_" + S + "_switch_before_observer_callback_nothing_reported", zero(delta(s0, snap())) &&
        globalThis.__agentRelayDiag().watching === false, JSON.stringify([delta(s0, snap()), sentMessages]));

  // B05 the chat switches while the settle timer is pending
  gen = await fresh();
  __harnessStartWatch("w-b05");
  replyBlocks.push(assistant("SYNTH-B05", "msg-b05"));
  MutationObserverStub.fireAll();
  await sleep(500);
  go("b");
  s0 = snap();
  await sleep(3200);
  check("B05_" + S + "_switch_during_settle_timer_nothing_reported", zero(delta(s0, snap())), JSON.stringify(delta(s0, snap())));

  // B06 the chat switches while the reply_complete hash is pending
  gen = await fresh();
  __harnessStartWatch("w-b06");
  replyBlocks.push(assistant("SYNTH-B06", "msg-b06"));
  globalThis.__digestGate = [];
  MutationObserverStub.fireAll();
  await sleep(3300);
  go("b");
  s0 = snap();
  (globalThis.__digestGate || []).forEach((f) => f()); globalThis.__digestGate = null;
  await sleep(100);
  check("B06_" + S + "_switch_during_completion_hash_nothing_sent", zero(delta(s0, snap())) && sentMessages.length === 0,
        JSON.stringify([delta(s0, snap()), sentMessages]));

  // B07 the chat switches while the send waits for its button: never clicked
  gen = await fresh({ no_tx: true });
  sendButtonPresent = false; sendButtonAppearsAfterInput = true; sendButtonAppearDelayMs = 800;
  s0 = snap();
  pending = dispatch(cmdOf(gen, { type: "send", text: "SYNTH-RELAY-B07", nonce: "b07" }));
  await sleep(300);
  go("b");
  r = await pending.wait();
  let d = delta(s0, snap());
  check("B07_" + S + "_switch_before_click_never_clicked", r && r.ok === false && r.delivery === "not_sent" &&
        r.error === "authorization_revoked" && d.clicks === 0 && d.sent === 0, JSON.stringify([r, d]));

  // B08 the chat switched before the send arrived: nothing typed, nothing clicked
  gen = await fresh({ no_tx: true });
  go("b");
  s0 = snap();
  r = await dispatch(cmdOf(gen, { type: "send", text: "SYNTH-RELAY-B08", nonce: "b08" })).wait();
  d = delta(s0, snap());
  check("B08_" + S + "_switch_before_send_nothing_typed", r && r.delivery === "not_sent" && composer.value === "" &&
        d.clicks === 0 && zero(d), JSON.stringify([r, d, composer.value]));

  // B09 the chat switches while the send confirmation runs: stops at once, UNCERTAIN, no reply report
  gen = await fresh({ no_tx: true });
  simulateApp = false;
  const t0 = Date.now();
  pending = dispatch(cmdOf(gen, { type: "send", text: "SYNTH-RELAY-B09", nonce: "b09" }));
  await sleep(500);
  go("b");
  s0 = snap();
  r = await pending.wait(12000);
  d = delta(s0, snap());
  check("B09_" + S + "_switch_during_confirmation_stops_uncertain", r && r.ok === false && r.delivery === "uncertain" &&
        /authorization_revoked/.test(r.error || "") && Date.now() - t0 < 9000 && d.reads === 0 && d.sent === 0,
        JSON.stringify([r && r.error, r && r.delivery, Date.now() - t0, d]));

  // B10 switching away ends the activation for good: switching back does not revive it
  gen = await fresh();
  replyBlocks.push(assistant("SYNTH-B10", "msg-b10"));
  go("b");
  await dispatch({ type: "ping", nonce: "b10-ping" }).wait();
  go("a");
  s0 = snap();
  r = await dispatch(cmdOf(gen, { type: "read_latest", nonce: "b10" })).wait();
  check("B10_" + S + "_switch_away_and_back_stays_ended", r && r.error === "not_authorized" && zero(delta(s0, snap())),
        JSON.stringify(r));

  // B11 an expired grant reads nothing
  gen = await fresh({ expires_at: Date.now() + 200 });
  replyBlocks.push(assistant("SYNTH-B11", "msg-b11"));
  await sleep(300);
  s0 = snap();
  r = await dispatch(cmdOf(gen, { type: "read_latest", nonce: "b11" })).wait();
  check("B11_" + S + "_expired_grant_reads_nothing", r && r.error === "not_authorized" && zero(delta(s0, snap())), JSON.stringify(r));

  // B12 activate for a chat the page no longer shows is refused; nothing is armed
  replyBlocks.length = 0;
  await dispatch({ type: "deactivate" }).wait();
  go("b");
  const a12 = await dispatch({ type: "activate", grant_id: "g-b12", generation: 900 }).wait();
  s0 = snap();
  r = await dispatch({ type: "read_latest", grant_id: "g-b12", generation: 900, nonce: "b12" }).wait();
  const dg = globalThis.__agentRelayDiag();
  check("B12_" + S + "_activate_for_another_chat_refused", a12 && a12.ok === false && a12.error === "chat_changed" &&
        !dg.active && !dg.armed && r.error === "not_authorized" && zero(delta(s0, snap())), JSON.stringify([a12, dg, r]));
  go("a");

  // --- page side of the grant lifecycle (P0-A) ---
  await dispatch({ type: "deactivate" }).wait();
  replyBlocks.push(assistant("SYNTH-ARMED", "msg-armed"));
  await dispatch({ type: "activate", grant_id: "g-arm", generation: 901, no_commit: true }).wait();
  s0 = snap();
  r = await dispatch({ type: "read_latest", grant_id: "g-arm", generation: 901, nonce: "arm" }).wait();
  check("AP1_" + S + "_armed_page_reads_nothing_before_commit", globalThis.__agentRelayDiag().armed === true &&
        r.error === "not_authorized" && zero(delta(s0, snap())), JSON.stringify(r));
  await sleep(5300);
  const c1 = await new Promise((res) => onMessageListener({ type: "commit", grant_id: "g-arm", generation: 901 },
    { id: "harness-ext" }, res));
  check("AP2_" + S + "_armed_page_disarms_without_commit", !globalThis.__agentRelayDiag().armed &&
        !globalThis.__agentRelayDiag().active && c1.ok === false, JSON.stringify(c1));
  await dispatch({ type: "deactivate", grant_id: "g-dead" }).wait();
  const late = await dispatch({ type: "activate", grant_id: "g-dead", generation: 902 }).wait();
  check("AP3_" + S + "_late_activate_for_cancelled_grant_refused", late.ok === false && late.error === "grant_cancelled" &&
        !globalThis.__agentRelayDiag().armed && !globalThis.__agentRelayDiag().active, JSON.stringify(late));
  await dispatch({ type: "activate", grant_id: "g-x", generation: 903, no_commit: true }).wait();
  await dispatch({ type: "deactivate", grant_id: "g-x" }).wait();
  const c2 = await new Promise((res) => onMessageListener({ type: "commit", grant_id: "g-x", generation: 903 },
    { id: "harness-ext" }, res));
  check("AP4_" + S + "_commit_after_cancel_refused", c2.ok === false && !globalThis.__agentRelayDiag().active, JSON.stringify(c2));
  replyBlocks.length = 0;
}


async function main() {
  const S = SITE_KEY;
  const pause = (gen, on, epoch) => dispatch(Object.assign({ type: "pause", grant_id: "g-ident", generation: gen, paused: on },
    typeof epoch === "number" ? { pause_epoch: epoch } : {})).wait(500);
  // P1 a send still waiting for its button when the user pauses: never clicked
  let gen = await fresh({ no_tx: true });
  sendButtonPresent = false; sendButtonAppearsAfterInput = true; sendButtonAppearDelayMs = 800;
  let s0 = snap();
  let pending = dispatch(cmdOf(gen, { type: "send", text: "SYNTH-RELAY-P1", nonce: "p1" }));
  await sleep(300);
  await pause(gen, true);
  let r = await pending.wait(12000);
  let d = delta(s0, snap());
  check("P1_" + S + "_pause_before_click_never_clicks", r && r.ok === false && r.delivery === "not_sent" && d.clicks === 0,
        JSON.stringify([r && r.error, r && r.delivery, d]));
  // P2 a read still retrying when the user pauses: no text
  gen = await fresh();
  pending = dispatch(cmdOf(gen, { type: "read_latest", nonce: "p2" }));
  await sleep(300);
  await pause(gen, true);
  replyBlocks.push(assistant("SYNTH-AFTER-PAUSE", "msg-p2"));
  r = await pending.wait();
  check("P2_" + S + "_pause_during_read_returns_no_text", r && !("content" in r) && r.found !== true, JSON.stringify(r));
  // P3 control: after resuming, a new send works (nothing replayed, nothing lost)
  gen = await fresh({ no_tx: true });
  await pause(gen, true);
  await pause(gen, false);
  s0 = snap();
  r = await dispatch(cmdOf(gen, { type: "send", text: "SYNTH-RELAY-P3", nonce: "p3" })).wait(12000);
  d = delta(s0, snap());
  check("P3_" + S + "_resume_then_new_send_works_once", r && r.ok === true && d.clicks === 1, JSON.stringify([r && r.error, d]));
  // P4 pause and IMMEDIATE resume while a send waits for its button: the old send never clicks
  await sleep(1000);            // no button timer of an earlier check may still be pending
  gen = await fresh({ no_tx: true });
  sendButtonPresent = false; sendButtonAppearsAfterInput = false;   // the button appears only when set below
  s0 = snap();
  pending = dispatch(cmdOf(gen, { type: "send", text: "SYNTH-RELAY-P4", nonce: "p4", pause_epoch: 0 }));
  await sleep(300);
  await pause(gen, true, 1);
  await pause(gen, false, 2);
  sendButtonPresent = true;     // the button is ready right after the quick resume
  r = await pending.wait(12000);
  d = delta(s0, snap());
  check("P4_" + S + "_quick_resume_does_not_revive_a_pending_send", r && r.delivery === "not_sent" &&
        r.error === "paused_by_user" && d.clicks === 0, JSON.stringify([r && r.error, d]));
  sendButtonPresent = true; sendButtonAppearsAfterInput = false;
  r = await dispatch(cmdOf(gen, { type: "send", text: "SYNTH-RELAY-P4b", nonce: "p4b", pause_epoch: 2 })).wait(12000);
  check("P4b_" + S + "_new_send_after_resume_works_once", r && r.ok === true && delta(s0, snap()).clicks === 1,
        JSON.stringify([r && r.error, delta(s0, snap())]));
  // P5 the resume notice arrives BEFORE the stale pause notice: the stale one is ignored
  gen = await fresh({ no_tx: true });
  await pause(gen, false, 2);
  await pause(gen, true, 1);
  s0 = snap();
  r = await dispatch(cmdOf(gen, { type: "send", text: "SYNTH-RELAY-P5", nonce: "p5", pause_epoch: 2 })).wait(12000);
  check("P5_" + S + "_out_of_order_pause_notice_ignored", r && r.ok === true && delta(s0, snap()).clicks === 1,
        JSON.stringify([r && r.error, globalThis.__agentRelayDiag()]));
  // P6 pause while the reply hash is being computed: no text
  gen = await fresh();
  replyBlocks.push(assistant("SYNTH-HASHING-P6", "msg-p6"));
  globalThis.__digestGate = [];
  pending = dispatch(cmdOf(gen, { type: "read_latest", nonce: "p6", pause_epoch: 0 }));
  await sleep(60);
  await pause(gen, true, 1);
  globalThis.__digestGate.forEach((f) => f()); globalThis.__digestGate = null;
  r = await pending.wait();
  check("P6_" + S + "_pause_during_hash_returns_no_text", r && !("content" in r) && r.error === "paused_by_user", JSON.stringify(r));
  // P7 clicked, then paused before the confirmation: the outcome is reported, nothing is resent
  gen = await fresh({ no_tx: true });
  simulateApp = "slow";
  s0 = snap();
  pending = dispatch(cmdOf(gen, { type: "send", text: "SYNTH-RELAY-P7", nonce: "p7", pause_epoch: 0 }));
  for (let i = 0; i < 100 && delta(s0, snap()).clicks === 0; i++) await sleep(30);
  await pause(gen, true, 1);
  r = await pending.wait(15000);
  d = delta(s0, snap());
  check("P7_" + S + "_paused_after_click_reports_outcome_never_resends", r && d.clicks === 1 &&
        (r.delivery === "message_sent" || r.delivery === "uncertain"), JSON.stringify([r && r.delivery, r && r.error, d]));
  simulateApp = true;
  // P8 a command from an older epoch than the page already knows is refused
  gen = await fresh({ no_tx: true });
  await pause(gen, true, 3);
  await pause(gen, false, 4);
  s0 = snap();
  r = await dispatch(cmdOf(gen, { type: "send", text: "SYNTH-RELAY-P8", nonce: "p8", pause_epoch: 1 })).wait(12000);
  check("P8_" + S + "_command_from_an_older_epoch_refused", r && r.delivery === "not_sent" && r.error === "paused_by_user" &&
        delta(s0, snap()).clicks === 0, JSON.stringify([r && r.error, delta(s0, snap())]));
  const ok = checks.every((c) => c.pass);
  console.log(JSON.stringify({ all_pass: ok, site: S, checks }, null, 2));
  process.exitCode = ok ? 0 : 1;
}
main();
