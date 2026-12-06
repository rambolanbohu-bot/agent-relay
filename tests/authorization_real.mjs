// RC15 candidate 4 (P0-A / P0-B) in REAL Chrome with SYNTHETIC chat pages.
// Opt-in, driven by tests/test_authorization_real.py.
//
// Every request to https://chatgpt.com/* and https://muse.ai/* is answered by
// Puppeteer request interception with a small synthetic chat page; every other
// request is aborted. Nothing reaches the real sites, nobody logs in, no human
// check is touched. The extension is the real one (test copy only renames the
// native host to com.agentrelay.host.e2e; manifest.json unchanged, so the
// extension id stays jeelmedmciafjnfdpnjgbgipplcddhka).
//
// Env: RC15_REAL_ENTRY   pinned chrome-devtools-mcp entry (its bundled Puppeteer is used)
//      RC15_REAL_CHROME  Chrome / Chrome for Testing binary
//      AUTH_SCREENSHOT   optional: PNG path for the popup screenshot
//      AUTH_NATIVE_HOST  "1": also run the real native_host.py + adapter.py scenario (Linux)
//      CONTENT_SOURCE / BG_SOURCE  optional: test other content.js / background.js
//      AUTH_STOP_AFTER   "unauth": stop after the unauthorized phase (positive control)
//
// RC15 candidate 5 adds (skipped with AUTH_STOP_AFTER):
//  c5_lifecycle  delayed grant receipts (test copy of content.js delays the
//                activate answer or the whole activate message), stop meanwhile;
//                SPA chat switch racing an in-flight read with the background's
//                navigation listener DISABLED in the test copy (layers 1 and 2
//                must hold on their own). Both sites.
//  c5_host       (Linux, real native_host.py + adapter.py) the host process is
//                KILLED while a send waits for its confirmation and restarted by
//                the extension; the late result is refused, the send stays
//                UNCERTAIN, nothing is resent, no body is written twice; a REAL
//                service-worker stop (CDP ServiceWorker.stopAllWorkers from the
//                popup page, no debugger attached to the worker); extension reload.
// Output: one JSON document {results: {...}} on stdout.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.dirname(HERE);
const EXT_ID = "jeelmedmciafjnfdpnjgbgipplcddhka";
const HOST = "com.agentrelay.host.e2e";
const entry = process.env.RC15_REAL_ENTRY;
const thirdParty = path.join(path.dirname(path.dirname(entry)), "third_party", "index.js");
const { loadBrowser } = await import(pathToFileURL(thirdParty).href);
const { puppeteer } = await loadBrowser();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PY = process.platform === "win32" ? "python" : "python3";
const step = (name) => process.stderr.write("[auth-real] " + name + "\n");
const partial = {};

// --- synthetic chat page -------------------------------------------------------
function chatHtml(site, chatId) {
  const chatgpt = site === "chatgpt";
  // Marker of the history already in this chat before any authorization.
  const history = "SYNTH-HISTORY-" + site + "-" + chatId;
  const userTurn = (id, text) => chatgpt
    ? `<article data-message-id="${id}"><div data-message-author-role="user"><div class="bg-user-message"><div class="text-size-chat whitespace-pre-wrap">${text}</div></div></div></article>`
    : `<div data-message-item="true" data-message-role="user" data-message-side="user" data-message-id="${id}">${text}</div>`;
  const botTurn = (id, text) => chatgpt
    ? `<article data-message-id="${id}"><div data-message-author-role="assistant">${text}</div></article>`
    : `<div data-message-item="true" data-message-role="assistant" data-message-side="agent" data-message-id="${id}">${text}</div>`;
  return `<!doctype html><html><head><meta charset="utf-8"><title>synthetic ${site}</title></head><body>
<main id="chat">${userTurn("u0", "SYNTH-HISTORY-QUESTION")}${botTurn("a0", history)}</main>
<form onsubmit="return false">
  ${chatgpt ? '<textarea id="prompt-textarea"></textarea>' : "<textarea></textarea>"}
</form>
<script>
(function () {
  var chatgpt = ${chatgpt};
  window.__synth = { sends: [], turns: 0 };
  var main = document.getElementById("chat");
  var box = document.querySelector("textarea");
  var form = document.querySelector("form");
  var btn = null;
  function turn(role, text) {
    window.__synth.turns++;
    var id = (role === "user" ? "u" : "a") + window.__synth.turns;
    var wrap = document.createElement("div");
    wrap.innerHTML = role === "user" ? USER(id, text) : BOT(id, text);
    main.appendChild(wrap.firstChild);
  }
  function USER(id, t) { return ${JSON.stringify(userTurn("__ID__", "__T__"))}.replace("__ID__", id).replace("__T__", t); }
  function BOT(id, t) { return ${JSON.stringify(botTurn("__ID__", "__T__"))}.replace("__ID__", id).replace("__T__", t); }
  window.__synthBot = function (text) { turn("assistant", text); };
  box.addEventListener("input", function () {
    if (box.value && !btn && !window.__btnPending) {
      // "slowbtn" chats show the send button 1.5 s after the first input (candidate 6 pause tests).
      if (location.pathname.indexOf("slowbtn") !== -1 && !window.__btnReady) {
        window.__btnPending = true;
        setTimeout(function () { window.__btnPending = false; window.__btnReady = true;
                                 box.dispatchEvent(new Event("input")); }, 1500);
        return;
      }
      btn = document.createElement("button");
      btn.type = "button";
      if (chatgpt) btn.setAttribute("data-testid", "send-button"); else btn.setAttribute("aria-label", "Send");
      btn.addEventListener("click", function () {
        var text = box.value;
        window.__synth.sends.push(text);
        box.value = "";
        btn.remove(); btn = null;
        // "slowsend" chats render the user turn late (confirmation waits).
        var slow = location.pathname.indexOf("slowsend") !== -1 ? 2500 : 0;
        setTimeout(function () { turn("user", text); }, slow);
        setTimeout(function () { turn("assistant", "SYNTH-REPLY to " + text); }, 700 + slow);
      });
      form.appendChild(btn);
    }
  });
})();
</script></body></html>`;
}

function patchOnce(src, old, neu, what) {
  // A checkout may hold the file with CRLF line endings (.gitattributes eol=crlf).
  if (src.split(old).length !== 2 && old.includes("\n")) {
    old = old.replace(/\n/g, "\r\n");
    neu = neu.replace(/\n/g, "\r\n");
  }
  if (src.split(old).length !== 2) throw new Error(what + ": anchor not found once");
  return src.split(old).join(neu);
}

function makeExtension(dir, opts = {}) {
  fs.cpSync(path.join(REPO, "transport", "extension"), dir, { recursive: true });
  const bg = path.join(dir, "background.js");
  let src = fs.readFileSync(process.env.BG_SOURCE || bg, "utf-8");
  const decl = 'var HOST_NAME = "com.agentrelay.host";';
  if (src.split(decl).length !== 2) throw new Error("HOST_NAME declaration not found once");
  src = src.replace(decl, 'var HOST_NAME = "' + HOST + '";');
  if (opts.delayGrantGet) {
    // Test copy only: when the worker sets self.__delayGrantGet = <ms>, the FIRST
    // chrome.tabs.get of a popup grant answers that much later (candidate 6, A19).
    // The first tabs.get inside uiGrant (works for candidate 5's uiGrant too: positive control).
    const at = src.indexOf("function uiGrant(");
    const call = "chrome.tabs.get(tabId, function (tab) {";
    const k = at < 0 ? -1 : src.indexOf(call, at);
    if (k < 0) throw new Error("delayGrantGet: uiGrant tabs.get not found");
    src = src.slice(0, k) + "(self.__delayGrantGet ? function (id, cb) { var d = self.__delayGrantGet; self.__delayGrantGet = 0; " +
      "setTimeout(function () { chrome.tabs.get(id, cb); }, d); } : chrome.tabs.get.bind(chrome.tabs))(tabId, function (tab) {" +
      src.slice(k + call.length);
  }
  if (opts.noNavigationEvents) {
    // Test copy only: the background never hears about tab navigation, so the
    // live identity checks (content layer 1, background layer 2) stand alone.
    src = patchOnce(src, 'chrome.tabs.onUpdated.addListener(function (tabId, info) {\n',
                    'chrome.tabs.onUpdated.addListener(function (tabId, info) {\n  return;  // TEST COPY\n', "onUpdated");
  }
  fs.writeFileSync(bg, src);
  if (process.env.CONTENT_SOURCE) fs.copyFileSync(process.env.CONTENT_SOURCE, path.join(dir, "content.js"));
  if (opts.delayActivate) {
    // Test copy only: in chats whose path contains "delayresp" the activate
    // ANSWER is delayed 1.5 s; with "delaymsg" the whole activate message is
    // processed 1.5 s late (as if Chrome delivered it late).
    const ct = path.join(dir, "content.js");
    let c = fs.readFileSync(ct, "utf-8");
    c = patchOnce(c, "  chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {\n",
      "  chrome.runtime.onMessage.addListener(function __onMsg(msg, sender, sendResponse) {\n" +
      "    if (msg && msg.type === 'activate' && location.pathname.indexOf('delaymsg') !== -1 && !msg.__late) {\n" +
      "      var late = Object.assign({}, msg, { __late: true });\n" +
      "      setTimeout(function () { __onMsg(late, sender, sendResponse); }, 1500);\n" +
      "      return true;\n    }\n" +
      "    if (msg && msg.type === 'activate' && location.pathname.indexOf('delayresp') !== -1) {\n" +
      "      var realRespond = sendResponse;\n" +
      "      sendResponse = function (r) { setTimeout(function () { realRespond(r); }, 1500); };\n    }\n",
      "content listener");
    fs.writeFileSync(ct, c);
  }
}

function registerNativeHost(profile, root) {
  // The REAL transport/native_host.py, registered only inside this throwaway profile.
  const skill = path.join(root, "skill");
  const state = path.join(skill, "orchestrator", "state", "native_host");
  fs.mkdirSync(state, { recursive: true });
  const dir = path.join(profile, "NativeMessagingHosts");
  fs.mkdirSync(dir, { recursive: true });
  const script = path.join(root, "host.sh");
  fs.writeFileSync(script, "#!/bin/sh\nexec " + PY + " " + JSON.stringify(path.join(REPO, "transport", "native_host.py")) +
    " --state-dir " + JSON.stringify(state) + "\n");
  fs.chmodSync(script, 0o755);
  fs.writeFileSync(path.join(dir, HOST + ".json"), JSON.stringify({
    name: HOST, description: "rc15 authorization test host", path: script, type: "stdio",
    allowed_origins: ["chrome-extension://" + EXT_ID + "/"] }));
  return skill;
}

async function launch(root, { nativeHost = false, profile, ext: extOpts } = {}) {
  const ext = path.join(root, "ext");
  if (!fs.existsSync(ext)) makeExtension(ext, extOpts || {});
  profile = profile || path.join(root, "profile");
  fs.mkdirSync(profile, { recursive: true });
  const skill = nativeHost ? registerNativeHost(profile, root) : null;
  // Branded Google Chrome ignores --load-extension; the unpacked extension is installed over
  // the (pipe-only) DevTools connection instead. The manifest key keeps the extension id.
  const browser = await puppeteer.launch({
    executablePath: process.env.RC15_REAL_CHROME, headless: true, pipe: true,
    userDataDir: profile, enableExtensions: true, defaultViewport: { width: 900, height: 700 },
    args: ["--no-sandbox", "--disable-crash-reporter", "--no-first-run"],
    handleSIGINT: false, handleSIGTERM: false, handleSIGHUP: false,
  });
  let id;
  try {
    const installed = await browser.installExtension(ext);
    id = typeof installed === "string" ? installed : installed && (installed.id || installed.extensionId);
  } catch (e) {
    await browser.close().catch(() => {});
    throw e;
  }
  if (id !== EXT_ID) {
    await browser.close().catch(() => {});
    throw new Error("unexpected extension id " + JSON.stringify(id));
  }
  return { browser, profile, skill, root };
}

async function serve(page) {
  await page.setRequestInterception(true);
  page.on("request", (req) => {
    const u = new URL(req.url());
    const site = u.hostname === "chatgpt.com" ? "chatgpt" : u.hostname === "muse.ai" ? "muse" : null;
    if (site && req.resourceType() === "document") {
      req.respond({ status: 200, contentType: "text/html; charset=utf-8", body: chatHtml(site, u.pathname) });
    } else if (site) {
      req.respond({ status: 204, body: "" });
    } else {
      req.abort();   // no network for anything else
    }
  });
}

async function openChat(env, url) {
  const page = await env.browser.newPage();
  await serve(page);
  await page.goto(url, { waitUntil: "load" });
  await sleep(300);
  return page;
}

async function worker(env) {
  const target = await env.browser.waitForTarget((t) => t.type() === "service_worker" &&
    t.url().startsWith("chrome-extension://" + EXT_ID), { timeout: 20000 });
  env.swTarget = target;
  const w = await target.worker();
  if (!process.env.AUTH_NATIVE_HOST_ACTIVE) {
    // Without a native host the host side is simulated inside the worker: host
    // commands enter through onHostMessage, envelopes for the host are recorded.
    await w.evaluate(() => {
      self.__posts = [];
      sendToHost = function (o) { self.__posts.push(JSON.parse(JSON.stringify(o))); };  // eslint-disable-line no-global-assign
    });
  }
  return w;
}

let seq = 0;
async function host(w, msg, waitMs = 9000) {
  const nonce = "rn" + (++seq).toString(16).padStart(14, "0");
  await w.evaluate((m) => onHostMessage(m), Object.assign({ nonce }, msg));
  const t0 = Date.now();
  while (Date.now() - t0 < waitMs) {
    const hit = await w.evaluate((n) => self.__posts.find((p) => p.nonce === n) || null, nonce);
    if (hit) return Object.assign({ _nonce: nonce }, hit);
    await sleep(100);
  }
  return { _nonce: nonce, timeout: true };
}
const posts = (w) => w.evaluate(() => self.__posts.slice());
const tabIdOf = (w, url) => w.evaluate((u) => new Promise((r) => chrome.tabs.query({}, (ts) =>
  r((ts.find((t) => t.url === u) || {}).id || null))), url);

// Content-script state in its ISOLATED world (the page itself cannot see it).
async function diag(page) {
  const client = await page.target().createCDPSession();
  const contexts = [];
  client.on("Runtime.executionContextCreated", (e) => contexts.push(e.context));
  await client.send("Runtime.enable");
  await sleep(150);
  const ctx = contexts.find((c) => c.origin === "chrome-extension://" + EXT_ID && c.auxData && c.auxData.frameId &&
                                   c.auxData.isDefault === false);
  let out = null;
  if (ctx) {
    const r = await client.send("Runtime.evaluate", { expression: "typeof __agentRelayDiag === 'function' ? __agentRelayDiag() : 'absent'",
                                                     contextId: ctx.id, returnByValue: true });
    out = r.result.value;
  }
  await client.detach().catch(() => {});
  return out;
}
async function synth(page) {
  const read = page.evaluate(() => ({ sends: window.__synth.sends.slice(), turns: window.__synth.turns }));
  return Promise.race([read, sleep(8000).then(() => ({ error: "page_did_not_answer" }))]);
}

async function openPopup(env, w) {
  await w.evaluate(() => chrome.windows.create({ type: "popup", url: chrome.runtime.getURL("popup.html"), width: 340, height: 460 }));
  const target = await env.browser.waitForTarget((t) => t.url().endsWith("/popup.html"), { timeout: 10000 });
  const popup = await target.page();
  await popup.setViewport({ width: 330, height: 430 });
  await sleep(500);
  return popup;
}

// The user's grant, from the popup: the real button when the popup sees the
// target as the active tab; otherwise the same popup page sends the same
// request for that tab (headless focus can differ). Both go through the
// popup-only API; the path used is reported.
async function grant(env, w, page, url) {
  step("grant: front");
  await Promise.race([page.bringToFront(), sleep(5000)]);
  await sleep(200);
  step("grant: popup");
  const popup = await openPopup(env, w);
  step("grant: popup open");
  let pathUsed = "popup_button", resp = null;
  const disabled = await popup.evaluate(() => document.getElementById("grant").disabled);
  const tabHere = await popup.evaluate(() => document.getElementById("tab").textContent);
  if (!disabled) {
    await popup.click("#grant");
    // Candidate 5: the popup first shows "Authorizing…"; wait for the outcome.
    for (let i = 0; i < 150; i++) {
      resp = await popup.evaluate(() => { const m = document.getElementById("msg").textContent;
                                          return m && m !== t("pending") ? m : null; });
      if (resp) break;
      await sleep(100);
    }
  } else {
    pathUsed = "popup_api";
    const id = await tabIdOf(w, url);
    // candidate 6: the popup API names the chat it shows (the tab URL Chrome reports)
    resp = await popup.evaluate((tabId, u) => new Promise((r) => chrome.runtime.sendMessage({ type: "ui_grant", tab_id: tabId, expected_url: u }, r)), id, url);
  }
  return { popup, pathUsed, resp, tabHere };
}
const status = (popup) => popup.evaluate(() => new Promise((r) => chrome.runtime.sendMessage({ type: "ui_status" }, r)));

// --- main scenario: authorization and privacy ---------------------------------------
async function mainScenario() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "rc15-auth-"));
  const env = await launch(root);
  const R = partial.main = {};
  try {
    const A = "https://chatgpt.com/c/aaaaaaaa-1111";
    const B = "https://chatgpt.com/c/bbbbbbbb-2222";
    const M = "https://muse.ai/chat/m-0001";
    const pa = await openChat(env, A), pb = await openChat(env, B), pm = await openChat(env, M);
    let w = await worker(env);
    await sleep(500);
    // T06: page load starts nothing
    step("T06");
    R.T06 = { a: await diag(pa), b: await diag(pb), m: await diag(pm) };
    // T07: DOM updates in unauthorized private chats: nothing read, hashed, sent
    await pa.evaluate(() => window.__synthBot("SYNTH-PRIVATE-A-1"));
    await pb.evaluate(() => window.__synthBot("SYNTH-PRIVATE-B-1"));
    await sleep(4000);
    step("T07");
    R.T07 = { a: await diag(pa), b: await diag(pb), posts: await posts(w) };
    // T01/T02/T03/T04/T08 unauthorized commands
    step("T01");
    R.T01 = await host(w, { type: "send", site: "chatgpt", text: "RC15-SYNTH-T01" });
    step("T02");
    R.T02 = await host(w, { type: "send", site: "muse", text: "RC15-SYNTH-T02" });
    step("T04");
    R.T04 = await host(w, { type: "send", site: "chatgpt", text: "RC15-SYNTH-T04", tab_id: await tabIdOf(w, A) });
    step("T08");
    R.T08 = [await host(w, { type: "read_latest", site: "chatgpt" }),
             await host(w, { type: "collect_dom", site: "chatgpt", user_marker: "u", assistant_marker: "a" }),
             await host(w, { type: "health", site: "chatgpt" })];
    step("unauth_sends");
    R.unauth_sends = { a: await synth(pa), b: await synth(pb), m: await synth(pm) };
    step("unauth_diag");
    R.unauth_diag = { a: await diag(pa), b: await diag(pb) };

    // T09: the user authorizes chat A from the popup
    const g = await grant(env, w, pa, A);
    if (process.env.AUTH_STOP_AFTER === "unauth") return R;   // positive control: unauthorized phase only
    step("T09");
    R.T09 = { path: g.pathUsed, resp: g.resp, tab_text: g.tabHere, status: await status(g.popup) };
    if (process.env.AUTH_SCREENSHOT) {
      await g.popup.evaluate(() => new Promise((r) => { refresh(); setTimeout(r, 400); }));
      await g.popup.screenshot({ path: process.env.AUTH_SCREENSHOT });
    }
    await g.popup.close();
    step("T13");
    R.T13 = { a: await synth(pa), diag: await diag(pa) };
    // T11/T14: the relay send goes to A only; only the reply to it is relayed
    step("T11");
    R.T11 = await host(w, { type: "send", site: "chatgpt", text: "RC15-SYNTH-SEND-1", session_id: "P-1", tab_id: await tabIdOf(w, B) }, 20000);
    await sleep(4500);
    step("T14");
    R.T14 = await host(w, { type: "read_latest", site: "chatgpt", session_id: "P-1" });
    step("after_send");
    R.after_send = { a: await synth(pa), b: await synth(pb), diag_a: await diag(pa), diag_b: await diag(pb) };
    // T27: activity in the other private chat and later activity in A are not relayed
    await pb.evaluate(() => window.__synthBot("SYNTH-PRIVATE-B-2"));
    await pa.evaluate(() => window.__synthBot("SYNTH-PRIVATE-A-2"));
    await sleep(4000);
    step("T27");
    R.T27 = { posts: await posts(w), diag_b: await diag(pb) };
    // T17: SPA switch to another chat in the same tab
    await pa.evaluate(() => history.pushState({}, "", "/c/cccccccc-3333"));
    await sleep(800);
    step("T17");
    R.T17 = { read: await host(w, { type: "read_latest", site: "chatgpt", session_id: "P-1" }), diag: await diag(pa) };
    // T18: re-authorize, then revoke from the popup
    let g2 = await grant(env, w, pa, "https://chatgpt.com/c/cccccccc-3333");
    step("T18_grant");
    R.T18_grant = g2.resp;
    step("T18_revoke");
    R.T18_revoke = await g2.popup.evaluate((id) => new Promise((r) => chrome.runtime.sendMessage({ type: "ui_revoke", tab_id: id }, r)),
                                           await tabIdOf(w, "https://chatgpt.com/c/cccccccc-3333"));
    await g2.popup.close();
    await sleep(300);
    step("T18");
    R.T18 = { diag: await diag(pa), send: await host(w, { type: "send", site: "chatgpt", text: "RC15-SYNTH-T18" }) };
    // T19/T26: revoke while a send waits for its reply
    g2 = await grant(env, w, pa, "https://chatgpt.com/c/cccccccc-3333");
    const tabA = await tabIdOf(w, "https://chatgpt.com/c/cccccccc-3333");
    const postsBefore = (await posts(w)).length;
    await w.evaluate((m) => onHostMessage(m), { type: "send", site: "chatgpt", text: "RC15-SYNTH-SEND-RACE", nonce: "race0000000001", session_id: "P-2" });
    await sleep(350);   // the click happened, the reply arrives at 700 ms
    await g2.popup.evaluate((id) => new Promise((r) => chrome.runtime.sendMessage({ type: "ui_revoke", tab_id: id }, r)), tabA);
    await g2.popup.close();
    await sleep(5000);
    step("T19");
    R.T19 = { posts: (await posts(w)).slice(postsBefore), diag: await diag(pa), sends: await synth(pa) };
    // T10: Muse
    const gm = await grant(env, w, pm, M);
    await gm.popup.close();
    step("T10");
    R.T10 = { grant: gm.resp, send: await host(w, { type: "send", site: "muse", text: "RC15-SYNTH-MUSE-1", session_id: "P-3" }, 20000) };
    await sleep(4500);
    R.T10.read = await host(w, { type: "read_latest", site: "muse", session_id: "P-3" });
    // T16: navigate the muse tab to another site
    await pm.goto("https://example.org/", { waitUntil: "domcontentloaded" }).catch(() => {});
    await sleep(800);
    step("T16");
    R.T16 = await host(w, { type: "read_latest", site: "muse", session_id: "P-3" });
    // T15: close the authorized tab; nothing re-binds to the other ChatGPT tab
    const gb = await grant(env, w, pb, B);
    await gb.popup.close();
    step("T15 open d");
    const pd = await openChat(env, "https://chatgpt.com/c/dddddddd-4444");
    step("T15 close b");
    await pb.close();
    await sleep(500);
    step("T15");
    const t15send = await host(w, { type: "send", site: "chatgpt", text: "RC15-SYNTH-T15" });
    step("T15 synth");
    R.T15 = { send: t15send, d: await synth(pd) };
    // T20 (worker restart) and T22 (extension reload) are covered by the simulation
    // (background_js_harness.js): under Puppeteer the attached debugger keeps a stopped
    // or reloaded worker's target alive, so neither can be forced reliably here.
    // T21 below restarts the real browser on the same profile.
    step("T21 grant");
    const gd = await grant(env, w, pd, "https://chatgpt.com/c/dddddddd-4444");
    await gd.popup.close();
    R.T21_before = await host(w, { type: "send", site: "chatgpt", text: "RC15-SYNTH-BEFORE-RESTART", session_id: "P-4" }, 20000);
  } finally {
    await env.browser.close().catch(() => {});
  }
  if (process.env.AUTH_STOP_AFTER === "unauth") { fs.rmSync(root, { recursive: true, force: true }); return R; }
  // T21: browser restart on the same profile: no authorization survives
  const again = await launch(root, { profile: env.profile });
  try {
    const pe = await openChat(again, "https://chatgpt.com/c/dddddddd-4444");
    const w = await worker(again);
    await sleep(500);
    step("T21");
    R.T21 = { send: await host(w, { type: "send", site: "chatgpt", text: "RC15-SYNTH-T21" }), sends: await synth(pe) };
  } finally {
    await again.browser.close().catch(() => {});
    fs.rmSync(root, { recursive: true, force: true });
  }
  return R;
}

// --- native host scenario: real native_host.py + adapter.py (Linux) ---------------------
async function nativeHostScenario() {
  process.env.AUTH_NATIVE_HOST_ACTIVE = "1";
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "rc15-auth-nh-"));
  const env = await launch(root, { nativeHost: true });
  step("native host scenario");
  const adapter = (...args) => {
    const r = spawnSync(PY, [path.join(REPO, "transport", "adapter.py"), "--skill-root", env.skill, ...args],
                        { encoding: "utf-8", timeout: 90000 });
    try { return JSON.parse(r.stdout.trim().split("\n").pop()); } catch { return { raw: r.stdout, err: r.stderr }; }
  };
  const R = partial.native_host = {};
  try {
    const A = "https://chatgpt.com/c/eeeeeeee-5555";
    const pa = await openChat(env, A), pb = await openChat(env, "https://chatgpt.com/c/ffffffff-6666");
    const w = await worker(env);
    await sleep(3000);   // the host starts and writes its heartbeat
    step("unauth_health");
    R.unauth_health = adapter("health", "--site", "chatgpt");
    const text = path.join(root, "msg.txt");
    fs.writeFileSync(text, "RC15-SYNTH-NH-UNAUTH");
    step("unauth_send");
    R.unauth_send = adapter("send", "--site", "chatgpt", "--project-id", "P-NH", "--text-file", text);
    await pa.evaluate(() => window.__synthBot("SYNTH-PRIVATE-NH-A"));
    await sleep(4000);
    const g = await grant(env, w, pa, A);
    await g.popup.close();
    R.grant = g.resp;
    R.health = adapter("health", "--site", "chatgpt", "--project-id", "P-NH");
    R.read_before_send = adapter("read_latest", "--site", "chatgpt", "--project-id", "P-NH");
    fs.writeFileSync(text, "RC15-SYNTH-NH-SEND-1");
    R.send = adapter("send", "--site", "chatgpt", "--project-id", "P-NH", "--text-file", text);
    await sleep(4500);
    R.read = adapter("read_latest", "--site", "chatgpt", "--project-id", "P-NH");
    await pb.evaluate(() => window.__synthBot("SYNTH-PRIVATE-NH-B"));
    await sleep(4000);
    const outbox = path.join(env.skill, "orchestrator", "state", "native_host", "outbox.jsonl");
    const ledger = path.join(env.skill, "orchestrator", "state", "discussion.jsonl");
    const ob = fs.existsSync(outbox) ? fs.readFileSync(outbox, "utf-8") : "";
    const lg = fs.existsSync(ledger) ? fs.readFileSync(ledger, "utf-8") : "";
    R.outbox = { lines: ob.split("\n").filter(Boolean).length,
                 private_text: (ob + lg).includes("SYNTH-PRIVATE"), history_text: (ob + lg).includes("SYNTH-HISTORY"),
                 reply_text: ob.includes("SYNTH-REPLY to RC15-SYNTH-NH-SEND-1"),
                 reply_complete: ob.split("\n").filter((l) => l.includes('"reply_complete"')).length };
    R.sends = { a: await synth(pa), b: await synth(pb) };
    R.verify = spawnSync(PY, [path.join(REPO, "orchestrator", "file_log.py"), "verify", "--log", ledger], { encoding: "utf-8" }).stdout.trim();
  } finally {
    await env.browser.close().catch(() => {});
    fs.rmSync(root, { recursive: true, force: true });
    delete process.env.AUTH_NATIVE_HOST_ACTIVE;
  }
  return R;
}

// --- candidate 5: grant lifecycle and live identity in real Chrome ------------------------
async function popupTab(env) {
  // The popup page opened as a tab (no worker attach needed). It uses the same
  // popup-only API; its own tab is never a chat, so grants name the tab id.
  const p = await env.browser.newPage();
  await p.goto("chrome-extension://" + EXT_ID + "/popup.html", { waitUntil: "load" });
  await sleep(300);
  return p;
}
const ui = (popup, msg) => popup.evaluate((m) => new Promise((r) => chrome.runtime.sendMessage(m, r)), msg);
const tabIdFromPopup = (popup, url) => popup.evaluate((u) => new Promise((r) => chrome.tabs.query({}, (ts) =>
  r((ts.find((t) => t.url === u) || {}).id || null))), url);

async function c5LifecycleScenario() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "rc15-c5-"));
  const env = await launch(root, { ext: { delayActivate: true, noNavigationEvents: true } });
  const R = partial.c5_lifecycle = {};
  try {
    const w = await worker(env);
    const popup = await popupTab(env);
    // Delayed grant receipts, stop while waiting (both sites; and a late activate message).
    const cases = [["chatgpt_delayresp", "https://chatgpt.com/c/delayresp-0001", "chatgpt"],
                   ["muse_delayresp", "https://muse.ai/chat/delayresp-01", "muse"],
                   ["chatgpt_delaymsg", "https://chatgpt.com/c/delaymsg-00002", "chatgpt"]];
    for (const [key, url, site] of cases) {
      step("c5 " + key);
      const pg = await openChat(env, url);
      const tabId = await tabIdFromPopup(popup, url);
      const pending = ui(popup, { type: "ui_grant", tab_id: tabId, expected_url: url });
      await sleep(300);
      const stop = await ui(popup, { type: "ui_stop" });
      const grantResp = await pending;
      await sleep(2500);   // the delayed answer / message arrives now
      R[key] = { grant: grantResp, stop, status: (await ui(popup, { type: "ui_status", tab_id: tabId })).sites[site],
                 diag: await diag(pg), read: await host(w, { type: "read_latest", site }), sends: await synth(pg) };
      await pg.close();
    }
    // SPA switch racing an in-flight read, navigation events disabled (both sites).
    for (const [site, url, other] of [["chatgpt", "https://chatgpt.com/c/spa00000-0001", "/c/spa00000-0002"],
                                      ["muse", "https://muse.ai/chat/spa-000001", "/chat/spa-000002"]]) {
      step("c5 spa " + site);
      const pg = await openChat(env, url);
      const tabId = await tabIdFromPopup(popup, url);
      const g = await ui(popup, { type: "ui_grant", tab_id: tabId, expected_url: url });
      const send = await host(w, { type: "send", site, text: "RC15-C5-SPA-" + site, session_id: "P-SPA-" + site }, 20000);
      await sleep(1500);
      const control = await host(w, { type: "read_latest", site, session_id: "P-SPA-" + site });
      const send2 = await host(w, { type: "send", site, text: "RC15-C5-SPA2-" + site, session_id: "P-SPA-" + site }, 20000);
      const before = await diag(pg);
      const postsBefore = (await posts(w)).length;
      // Read immediately (the reply is not there yet: the read retries) and switch chats meanwhile.
      await w.evaluate((m) => onHostMessage(m), { type: "read_latest", site, session_id: "P-SPA-" + site, nonce: "spa" + site.padEnd(11, "0") });
      await sleep(150);
      await pg.evaluate((p) => { history.pushState({}, "", p); window.__synthBot("SYNTH-OTHER-CHAT-AFTER-SWITCH"); }, other);
      await sleep(4500);
      const after = await diag(pg);
      const newPosts = (await posts(w)).slice(postsBefore);
      const late = await host(w, { type: "read_latest", site, session_id: "P-SPA-" + site });
      R["spa_" + site] = { grant: g, send, control_found: control.found === true,
                           control_has_reply: typeof control.content === "string" && control.content.indexOf("SYNTH-REPLY") === 0,
                           send2, before, after, race: newPosts.filter((p) => p.nonce === "spa" + site.padEnd(11, "0")),
                           leaked: JSON.stringify(newPosts).includes("SYNTH-") || JSON.stringify(late).includes("SYNTH-"),
                           late };
      await pg.close();
    }
    await popup.close();
  } finally {
    await env.browser.close().catch(() => {});
    fs.rmSync(root, { recursive: true, force: true });
  }
  return R;
}

// --- candidate 5: real native host restart, worker stop, extension reload (Linux) ------------
async function c5HostScenario() {
  process.env.AUTH_NATIVE_HOST_ACTIVE = "1";
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "rc15-c5-nh-"));
  const env = await launch(root, { nativeHost: true });
  const state = path.join(env.skill, "orchestrator", "state", "native_host");
  const adapterArgs = (args) => [path.join(REPO, "transport", "adapter.py"), "--skill-root", env.skill, ...args];
  const parse = (out) => { try { return JSON.parse(out.trim().split("\n").pop()); } catch { return { raw: out }; } };
  const adapter = (...args) => parse(spawnSync(PY, adapterArgs(args), { encoding: "utf-8", timeout: 120000 }).stdout || "");
  const adapterAsync = (...args) => new Promise((resolve) => {
    const { spawn } = require_child();
    const p = spawn(PY, adapterArgs(args));
    let out = "";
    p.stdout.on("data", (d) => { out += d; });
    p.on("close", () => resolve(parse(out)));
  });
  const pid = () => { try { return JSON.parse(fs.readFileSync(path.join(state, "heartbeat.json"), "utf-8")).pid; } catch { return null; } };
  const R = partial.c5_host = {};
  const text = path.join(root, "msg.txt");
  try {
    const A = "https://chatgpt.com/c/slowsend-0001";
    const pa = await openChat(env, A);
    await sleep(3000);
    const popup = await popupTab(env);
    R.grant = await ui(popup, { type: "ui_grant", tab_id: await tabIdFromPopup(popup, A), expected_url: A });
    R.pid1 = pid();
    fs.writeFileSync(text, "RC15-C5-NH-SEND-1");
    R.send1 = adapter("send", "--site", "chatgpt", "--project-id", "P-C5", "--text-file", text);
    await sleep(4000);
    R.read1 = adapter("read_latest", "--site", "chatgpt", "--project-id", "P-C5");
    // Kill the host while send 2 waits for its confirmation (the page renders the
    // user turn 2.5 s late); Chrome's port drops, the extension restarts the host.
    fs.writeFileSync(text, "RC15-C5-NH-SEND-2");
    step("c5 host kill");
    const sending = adapterAsync("send", "--site", "chatgpt", "--project-id", "P-C5", "--text-file", text);
    for (let i = 0; i < 100; i++) {
      const s = await synth(pa);
      if (s.sends && s.sends.indexOf("RC15-C5-NH-SEND-2") !== -1) break;
      await sleep(50);
    }
    try { process.kill(R.pid1, "SIGKILL"); R.killed = true; } catch (e) { R.killed = String(e); }
    R.send2 = await sending;           // waits for the adapter's own timeout
    R.pid2 = pid();
    await sleep(3000);
    R.sends_after_restart = await synth(pa);
    R.read2 = adapter("read_latest", "--site", "chatgpt", "--project-id", "P-C5");
    // A real service-worker stop (no debugger attached to the worker).
    step("c5 worker stop");
    const cdp = await popup.target().createCDPSession();
    try {
      await cdp.send("ServiceWorker.enable");
      await cdp.send("ServiceWorker.stopAllWorkers");
      R.worker_stop = "stopAllWorkers";
    } catch (e) { R.worker_stop = "failed: " + String(e).slice(0, 200); }
    await cdp.detach().catch(() => {});
    await sleep(2500);
    R.pid_after_worker_stop = pid();
    R.status_after_worker_restart = (await ui(popup, { type: "ui_status" })).sites.chatgpt;   // wakes the worker
    await sleep(3000);
    R.pid3 = pid();
    fs.writeFileSync(text, "RC15-C5-NH-SEND-3");
    R.send3 = adapter("send", "--site", "chatgpt", "--project-id", "P-C5", "--text-file", text);
    // Extension reload: every authorization ends.
    step("c5 reload");
    await popup.evaluate(() => chrome.runtime.reload()).catch(() => {});
    await sleep(4000);
    R.after_reload = { targets: env.browser.targets().map((t) => t.type() + " " + t.url()).filter((u) => u.includes(EXT_ID)),
                       pid: pid() };
    try {
      const p2 = await popupTab(env);
      R.after_reload.status = (await ui(p2, { type: "ui_status" })).sites.chatgpt;
      await sleep(2000);
      R.after_reload.pid2 = pid();
      await p2.close();
    } catch (e) { R.after_reload.popup_error = String(e).slice(0, 200); }
    fs.writeFileSync(text, "RC15-C5-NH-SEND-4");
    R.send4 = adapter("send", "--site", "chatgpt", "--project-id", "P-C5", "--text-file", text);
    R.sends_final = await synth(pa);
    // Disk: each accepted (type, nonce) at most once; each dispatched send nonce once.
    const ob = fs.existsSync(path.join(state, "outbox.jsonl")) ? fs.readFileSync(path.join(state, "outbox.jsonl"), "utf-8") : "";
    const seen = {}, dup = [], drops = [];
    for (const line of ob.split("\n").filter(Boolean)) {
      const r = JSON.parse(line);
      if (r.direction === "extension_to_coordinator" && r.envelope && r.envelope.nonce) {
        const k = r.envelope.type + ":" + r.envelope.nonce;
        if (seen[k]) dup.push(k);
        seen[k] = true;
      }
      if (r.error === "unsolicited_envelope_dropped") drops.push(r.reason);
    }
    const jr = fs.existsSync(path.join(state, "dispatch.jsonl")) ? fs.readFileSync(path.join(state, "dispatch.jsonl"), "utf-8") : "";
    const jn = jr.split("\n").filter(Boolean).map((l) => JSON.parse(l).nonce);
    R.disk = { duplicate_accepted: dup, drops, journal_sends: jn.length, journal_unique: new Set(jn).size,
               reply2_bodies: ob.split("\n").filter((l) => l.includes("SYNTH-REPLY to RC15-C5-NH-SEND-2")).length };
  } finally {
    await env.browser.close().catch(() => {});
    fs.rmSync(root, { recursive: true, force: true });
    delete process.env.AUTH_NATIVE_HOST_ACTIVE;
  }
  return R;
}
// --- candidate 6: first-async grant race, pause + quick resume (real Chrome, simulated host) ---
async function c6LifecycleScenario() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "rc15-c6-"));
  const env = await launch(root, { ext: { delayGrantGet: true } });
  const R = partial.c6_lifecycle = {};
  try {
    const w = await worker(env);
    const popup = await popupTab(env);
    for (const [site, url, other] of [["chatgpt", "https://chatgpt.com/c/firstget-0001", "/c/firstget-0002"],
                                      ["muse", "https://muse.ai/chat/firstget-01", "/chat/firstget-02"]]) {
      step("c6 first tabs.get " + site);
      const pg = await openChat(env, url);
      const tabId = await tabIdFromPopup(popup, url);
      // A19-01: stop while the first tabs.get of the grant is still pending
      await w.evaluate(() => { self.__delayGrantGet = 1500; });
      let pending = ui(popup, { type: "ui_grant", tab_id: tabId, expected_url: url });
      await sleep(300);
      await ui(popup, { type: "ui_stop" });
      const stopRes = await pending;
      await sleep(2000);
      const afterStop = { grant: stopRes, status: (await ui(popup, { type: "ui_status" })).sites[site], diag: await diag(pg),
                          read: await host(w, { type: "read_latest", site }) };
      // A19-04a: SPA switch while the first tabs.get is pending
      await w.evaluate(() => { self.__delayGrantGet = 1500; });
      pending = ui(popup, { type: "ui_grant", tab_id: tabId, expected_url: url });
      await sleep(300);
      await pg.evaluate((p) => history.pushState({}, "", p), other);
      const switchRes = await pending;
      await sleep(1500);
      const afterSwitch = { grant: switchRes, status: (await ui(popup, { type: "ui_status" })).sites[site], diag: await diag(pg),
                            read: await host(w, { type: "read_latest", site }), sends: await synth(pg) };
      R["first_get_" + site] = { afterStop, afterSwitch };
      await pg.close();
    }
    // Pause + immediate resume while a send waits for its (late) button
    for (const [site, url] of [["chatgpt", "https://chatgpt.com/c/slowbtn0-0001"], ["muse", "https://muse.ai/chat/slowbtn-01"]]) {
      step("c6 pause " + site);
      const pg = await openChat(env, url);
      const tabId = await tabIdFromPopup(popup, url);
      const g = await ui(popup, { type: "ui_grant", tab_id: tabId, expected_url: url });
      const nonce = ("p6" + site).padEnd(14, "0");
      const before = (await posts(w)).length;
      await w.evaluate((m) => onHostMessage(m), { type: "send", site, text: "RC15-C6-PAUSED-" + site, nonce, session_id: "P-C6-" + site });
      await sleep(400);
      const paused = await ui(popup, { type: "ui_pause", paused: true });
      const resumed = await ui(popup, { type: "ui_pause", paused: false });
      await sleep(3000);
      const old = (await posts(w)).slice(before).find((x) => x.nonce === nonce) || null;
      const sendsAfterPause = await synth(pg);
      const fresh = await host(w, { type: "send", site, text: "RC15-C6-AFTER-" + site, session_id: "P-C6-" + site }, 20000);
      R["pause_" + site] = { grant: g, paused, resumed, old, sendsAfterPause, fresh, sendsFinal: await synth(pg) };
      await pg.close();
    }
    await popup.close();
  } finally {
    await env.browser.close().catch(() => {});
    fs.rmSync(root, { recursive: true, force: true });
  }
  return R;
}

// --- candidate 6: second host process, normal two-way relay (Linux, real host + adapter) ------
async function c6HostScenario() {
  process.env.AUTH_NATIVE_HOST_ACTIVE = "1";
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "rc15-c6-nh-"));
  const env = await launch(root, { nativeHost: true });
  const state = path.join(env.skill, "orchestrator", "state", "native_host");
  const parse = (out) => { try { return JSON.parse(out.trim().split("\n").pop()); } catch { return { raw: out }; } };
  const adapter = (...args) => parse(spawnSync(PY, [path.join(REPO, "transport", "adapter.py"), "--skill-root", env.skill, ...args],
                                               { encoding: "utf-8", timeout: 120000 }).stdout || "");
  const R = partial.c6_host = {};
  const text = path.join(root, "msg.txt");
  try {
    const C = "https://chatgpt.com/c/relay000-0001", M = "https://muse.ai/chat/relay-000001";
    const pc = await openChat(env, C), pm = await openChat(env, M);
    await sleep(3000);
    const popup = await popupTab(env);
    R.grants = [await ui(popup, { type: "ui_grant", tab_id: await tabIdFromPopup(popup, C), expected_url: C }),
                await ui(popup, { type: "ui_grant", tab_id: await tabIdFromPopup(popup, M), expected_url: M })];
    // A second host process on the same state directory (e.g. another Chrome profile)
    step("c6 second host");
    const second = spawnSync(PY, [path.join(REPO, "transport", "native_host.py"), "--state-dir", state],
                             { input: "", encoding: "utf-8", timeout: 60000 });
    R.second_host = { status: second.status, busy: fs.readFileSync(path.join(state, "outbox.jsonl"), "utf-8").includes('"host_busy"') };
    // Normal relay: ChatGPT -> Muse -> ChatGPT
    R.relay = [];
    for (const [i, site] of [[1, "chatgpt"], [2, "muse"], [3, "chatgpt"]]) {
      fs.writeFileSync(text, "RC15-C6-RELAY-" + i);
      const send = adapter("send", "--site", site, "--project-id", "P-C6", "--text-file", text);
      await sleep(4000);
      const read = adapter("read_latest", "--site", site, "--project-id", "P-C6");
      R.relay.push({ site, send_ok: send.ok === true, read_found: read.found === true, content: read.content || null });
    }
    R.read_again = adapter("read_latest", "--site", "chatgpt", "--project-id", "P-C6");   // the same final reply again
    R.sends = { chatgpt: await synth(pc), muse: await synth(pm) };
    const ob = fs.readFileSync(path.join(state, "outbox.jsonl"), "utf-8");
    const seen = {}, dup = [];
    for (const line of ob.split("\n").filter(Boolean)) {
      const r = JSON.parse(line);
      if (r.direction === "extension_to_coordinator" && r.envelope && r.envelope.nonce) {
        const k = r.envelope.type + ":" + r.envelope.nonce;
        if (seen[k]) dup.push(k);
        seen[k] = true;
      }
    }
    R.duplicate_accepted = dup;
    await popup.close();
  } finally {
    await env.browser.close().catch(() => {});
    fs.rmSync(root, { recursive: true, force: true });
    delete process.env.AUTH_NATIVE_HOST_ACTIVE;
  }
  return R;
}

async function loadChild() { return await import("node:child_process"); }
let childMod = null;
function require_child() { return childMod; }

const results = { platform: process.platform, chrome: null };
try {
  childMod = await loadChild();
  // AUTH_ONLY=c5_host|c5_lifecycle: run one candidate-5 scenario (development aid).
  if (process.env.AUTH_ONLY === "c5_host") results.c5_host = await c5HostScenario();
  else if (process.env.AUTH_ONLY === "c5_lifecycle") results.c5_lifecycle = await c5LifecycleScenario();
  else if (process.env.AUTH_ONLY === "c6_lifecycle") results.c6_lifecycle = await c6LifecycleScenario();
  else if (process.env.AUTH_ONLY === "c6_host") results.c6_host = await c6HostScenario();
  else results.main = await mainScenario();
  if (!process.env.AUTH_ONLY && process.env.AUTH_NATIVE_HOST === "1") results.native_host = await nativeHostScenario();
  if (!process.env.AUTH_ONLY && !process.env.AUTH_STOP_AFTER && process.env.AUTH_C5 !== "0") {
    results.c5_lifecycle = await c5LifecycleScenario();
    if (process.env.AUTH_NATIVE_HOST === "1") results.c5_host = await c5HostScenario();
    results.c6_lifecycle = await c6LifecycleScenario();
    if (process.env.AUTH_NATIVE_HOST === "1") results.c6_host = await c6HostScenario();
  }
} catch (e) {
  results.error = String(e && e.stack || e).slice(0, 2000);
  results.partial = partial;
}
process.stdout.write(JSON.stringify({ results }) + "\n", () => process.exit(0));
