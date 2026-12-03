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
    if (box.value && !btn) {
      btn = document.createElement("button");
      btn.type = "button";
      if (chatgpt) btn.setAttribute("data-testid", "send-button"); else btn.setAttribute("aria-label", "Send");
      btn.addEventListener("click", function () {
        var text = box.value;
        window.__synth.sends.push(text);
        box.value = "";
        btn.remove(); btn = null;
        turn("user", text);
        setTimeout(function () { turn("assistant", "SYNTH-REPLY to " + text); }, 700);
      });
      form.appendChild(btn);
    }
  });
})();
</script></body></html>`;
}

function makeExtension(dir) {
  fs.cpSync(path.join(REPO, "transport", "extension"), dir, { recursive: true });
  const bg = path.join(dir, "background.js");
  const src = fs.readFileSync(process.env.BG_SOURCE || bg, "utf-8");
  const decl = 'var HOST_NAME = "com.agentrelay.host";';
  if (src.split(decl).length !== 2) throw new Error("HOST_NAME declaration not found once");
  fs.writeFileSync(bg, src.replace(decl, 'var HOST_NAME = "' + HOST + '";'));
  if (process.env.CONTENT_SOURCE) fs.copyFileSync(process.env.CONTENT_SOURCE, path.join(dir, "content.js"));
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

async function launch(root, { nativeHost = false, profile } = {}) {
  const ext = path.join(root, "ext");
  if (!fs.existsSync(ext)) makeExtension(ext);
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
    for (let i = 0; i < 40; i++) {
      resp = await popup.evaluate(() => document.getElementById("msg").textContent);
      if (resp) break;
      await sleep(100);
    }
  } else {
    pathUsed = "popup_api";
    const id = await tabIdOf(w, url);
    resp = await popup.evaluate((tabId) => new Promise((r) => chrome.runtime.sendMessage({ type: "ui_grant", tab_id: tabId }, r)), id);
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

const results = { platform: process.platform, chrome: null };
try {
  results.main = await mainScenario();
  if (process.env.AUTH_NATIVE_HOST === "1") results.native_host = await nativeHostScenario();
} catch (e) {
  results.error = String(e && e.stack || e).slice(0, 2000);
  results.partial = partial;
}
process.stdout.write(JSON.stringify({ results }) + "\n", () => process.exit(0));
