// RC15 candidate 2 (P0-A): REAL Chrome check of the native-host reconnect
// contract. Opt-in, driven by tests/test_background_reconnect_real.py.
//
// Env: RC15_REAL_ENTRY  pinned chrome-devtools-mcp entry (its bundled Puppeteer is used)
//      RC15_REAL_CHROME Chrome / Chrome for Testing binary
//      BG_SOURCE        optional: a background.js to test instead of the repo one
//      SCENARIOS        optional: comma list (default: all)
// Fake native hosts are registered ONLY inside a throwaway profile
// (<profile>/NativeMessagingHosts); nothing global is touched. Test copy of the
// extension uses HOST_NAME com.agentrelay.host.e2e; manifest.json is unchanged,
// so the extension id stays jeelmedmciafjnfdpnjgbgipplcddhka.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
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
const within = (ms, p, label) => Promise.race([p, sleep(ms).then(() => ({ timeout: label }))]);

const HOSTS = {
  // Chrome starts it, it dies at once: "Native host has exited."
  exit_at_start: "import sys\nsys.exit(1)\n",
  // Speaks one valid message, then dies: confirmed link that keeps dropping.
  speak_then_exit: "import sys,json,struct,time\n" +
    "b=json.dumps({'type':'ping','nonce':'fake'}).encode()\n" +
    "sys.stdout.buffer.write(struct.pack('<I',len(b))+b); sys.stdout.buffer.flush(); time.sleep(0.3)\n",
  // Healthy: speaks once, then records every envelope it receives.
  healthy: "import sys,json,struct,os\n" +
    "log=open(os.environ.get('RECV_LOG', os.path.join(os.path.dirname(__file__),'recv.jsonl')),'a')\n" +
    "b=json.dumps({'type':'ping','nonce':'fake'}).encode()\n" +
    "sys.stdout.buffer.write(struct.pack('<I',len(b))+b); sys.stdout.buffer.flush()\n" +
    "while True:\n" +
    "    h=sys.stdin.buffer.read(4)\n" +
    "    if len(h)<4: break\n" +
    "    n=struct.unpack('<I',h)[0]; log.write(sys.stdin.buffer.read(n).decode()+'\\n'); log.flush()\n",
};

function makeExtension(dir) {
  fs.cpSync(path.join(REPO, "transport", "extension"), dir, { recursive: true });
  const bg = path.join(dir, "background.js");
  let src = process.env.BG_SOURCE ? fs.readFileSync(process.env.BG_SOURCE, "utf-8")
                                  : fs.readFileSync(bg, "utf-8");
  const decl = 'var HOST_NAME = "com.agentrelay.host";';
  if (src.split(decl).length !== 2) throw new Error("HOST_NAME declaration not found once");
  fs.writeFileSync(bg, src.replace(decl, 'var HOST_NAME = "' + HOST + '";'));
}

function makeProfile(root, hostKind) {
  const profile = path.join(root, "profile");
  fs.mkdirSync(profile, { recursive: true });
  if (hostKind !== "unregistered") {
    const dir = path.join(profile, "NativeMessagingHosts");
    fs.mkdirSync(dir, { recursive: true });
    const script = path.join(root, "host.py");
    const spawns = path.join(root, "spawns.log");
    fs.writeFileSync(script, "#!/usr/bin/env python3\nopen(" + JSON.stringify(spawns) +
      ",'a').write('x\\n')\n" + HOSTS[hostKind]);
    fs.chmodSync(script, 0o755);
    fs.writeFileSync(path.join(dir, HOST + ".json"), JSON.stringify({
      name: HOST, description: "rc15 reconnect test host", path: script, type: "stdio",
      allowed_origins: ["chrome-extension://" + EXT_ID + "/"] }));
  }
  return profile;
}

async function launch(root, hostKind, opts = {}) {
  const ext = path.join(root, "ext");
  makeExtension(ext);
  const profile = makeProfile(root, hostKind);
  const browser = await puppeteer.launch({
    executablePath: process.env.RC15_REAL_CHROME, headless: true, pipe: true,
    userDataDir: profile, enableExtensions: true,
    args: ["--no-sandbox", "--disable-crash-reporter", "--load-extension=" + ext,
           "--disable-features=DisableLoadExtensionCommandLineSwitch"],
    handleSIGINT: false, handleSIGTERM: false, handleSIGHUP: false,
    // An attached debugger keeps a worker alive; the idle test must not attach.
    targetFilter: opts.attachWorker === false ? ((t) => t.type() !== "service_worker") : undefined,
  });
  const t0 = Date.now();
  const logs = [];
  const watched = new WeakSet();
  async function watch(target) {
    if (target.type() !== "service_worker" || !target.url().startsWith("chrome-extension://" + EXT_ID)) return;
    if (watched.has(target)) return;
    watched.add(target);
    const worker = await target.worker();
    if (!worker) return;
    worker.on("console", (m) => {
      const text = m.text();
      if (text.includes("[agent-relay-adapter]")) logs.push({ t: Date.now() - t0, text });
    });
  }
  browser.on("targetcreated", (t) => { watch(t).catch(() => {}); });
  for (const t of browser.targets()) await watch(t).catch(() => {});
  async function worker() {
    const target = await browser.waitForTarget((t) => t.type() === "service_worker" &&
      t.url().startsWith("chrome-extension://" + EXT_ID), { timeout: 15000 });
    return target.worker();
  }
  async function linkState() {
    const w = await worker();
    return w.evaluate(() => new Promise((r) => chrome.storage.session.get("agentRelayHostLink",
      (x) => r(x.agentRelayHostLink || null))));
  }
  const spawns = () => { try { return fs.readFileSync(path.join(root, "spawns.log"), "utf-8").split("\n").filter(Boolean).length; } catch { return 0; } };
  return { browser, logs, worker, linkState, spawns, t0, root };
}

const count = (logs, needle) => logs.filter((l) => l.text.includes(needle)).length;
const delays = (logs) => logs.filter((l) => l.text.includes("reconnect attempt"))
  .map((l) => Number((l.text.match(/ in (\d+)ms/) || [])[1]));

async function scenario(name, hostKind, body, opts) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "rc15-reconnect-"));
  const env = await launch(root, hostKind, opts);
  try {
    return Object.assign({ scenario: name, host: hostKind }, await body(env));
  } finally {
    await env.browser.close().catch(() => {});
    fs.rmSync(root, { recursive: true, force: true });
  }
}

const SCEN = {
  async unregistered() {
    return scenario("unregistered", "unregistered", async (e) => {
      await sleep(40000);
      const quietFrom = e.logs.length;
      await sleep(8000);
      return { reconnect_delays_ms: delays(e.logs), circuit_open_lines: count(e.logs, "circuit open"),
               confirmed_lines: count(e.logs, "connected (confirmed"),
               lines_after_stop: e.logs.length - quietFrom, link: await e.linkState() };
    });
  },
  async exit_at_start() {
    return scenario("exit_at_start", "exit_at_start", async (e) => {
      await sleep(40000);
      return { host_spawns: e.spawns(), reconnect_delays_ms: delays(e.logs),
               circuit_open_lines: count(e.logs, "circuit open"), link: await e.linkState() };
    });
  },
  async repeated_drop() {
    return scenario("repeated_drop", "speak_then_exit", async (e) => {
      await sleep(15000);
      return { host_spawns: e.spawns(), confirmed_lines: count(e.logs, "connected (confirmed"),
               reconnect_delays_ms: delays(e.logs), circuit_open_lines: count(e.logs, "circuit open"),
               link: await e.linkState() };
    });
  },
  async healthy() {
    return scenario("healthy", "healthy", async (e) => {
      await sleep(4000);
      // An extension-origin page sends one envelope; the host must get it exactly once.
      const page = await e.browser.newPage();
      await page.goto("chrome-extension://" + EXT_ID + "/manifest.json");
      await page.evaluate(() => chrome.runtime.sendMessage({ type: "health_result", nonce: "real-once" }));
      await sleep(4000);
      let recv = [];
      try { recv = fs.readFileSync(path.join(e.root, "recv.jsonl"), "utf-8").split("\n").filter(Boolean).map((l) => JSON.parse(l)); } catch {}
      return { host_spawns: e.spawns(), confirmed_lines: count(e.logs, "connected (confirmed"),
               reconnect_delays_ms: delays(e.logs), link: await e.linkState(),
               envelope_received_times: recv.filter((m) => m.nonce === "real-once").length };
    });
  },
  async worker_restart() {
    // Start-failure host, so host spawns = connection attempts. After the circuit
    // opens: kill the extension renderer (a real worker death, no lifecycle event),
    // wake the worker from an extension page, then restart the browser (operator recovery).
    return scenario("worker_restart", "exit_at_start", async (e) => {
      const raw = await e.browser.target().createCDPSession();
      const workerAlive = async () => (await raw.send("Target.getTargets")).targetInfos
        .some((t) => t.type === "service_worker" && t.url.startsWith("chrome-extension://" + EXT_ID));
      await sleep(36000);
      const spawnsAtOpen = e.spawns();
      const profile = path.join(e.root, "profile");
      const killed = [];
      for (const pid of fs.readdirSync("/proc").filter((d) => /^\d+$/.test(d))) {
        let cmd = "";
        try { cmd = fs.readFileSync("/proc/" + pid + "/cmdline", "utf-8"); } catch { continue; }
        let exe = "";
        try { exe = fs.readlinkSync("/proc/" + pid + "/exe"); } catch { continue; }
        // Only Chrome's extension renderer of THIS throwaway profile (Chrome rewrites
        // its process title, so the flags are matched as text; the binary by /proc exe).
        if (/\/chrome$/.test(exe) && cmd.includes("--type=renderer") &&
            cmd.includes("--extension-process") && cmd.includes(e.root)) {
          try { process.kill(Number(pid), "SIGKILL"); killed.push(Number(pid)); } catch {}
        }
      }
      await sleep(2000);
      const goneAfterKill = !(await workerAlive());
      const page = await e.browser.newPage();
      const steps = {};
      steps.goto = await within(10000, page.goto("chrome-extension://" + EXT_ID + "/manifest.json").then(() => "ok"), "goto");
      steps.wake = await within(10000, page.evaluate(() => chrome.runtime.sendMessage(
        { type: "health_result", nonce: "wake" }).then(() => "sent", (x) => "rejected:" + String(x).slice(0, 60))), "wake");
      await sleep(2000);
      const aliveAfterWake = await workerAlive();
      await sleep(20000);
      const spawnsAfterWake = e.spawns();
      const state = await within(10000, page.evaluate(() => new Promise((r) => chrome.storage.session.get(
        "agentRelayHostLink", (x) => r(x.agentRelayHostLink || null)))), "state");
      await e.browser.close().catch(() => {});
      // Operator recovery: restart the browser on the same profile.
      const again = await puppeteer.launch({
        executablePath: process.env.RC15_REAL_CHROME, headless: true, pipe: true,
        userDataDir: profile, enableExtensions: true,
        args: ["--no-sandbox", "--disable-crash-reporter", "--load-extension=" + path.join(e.root, "ext"),
               "--disable-features=DisableLoadExtensionCommandLineSwitch"],
      });
      await sleep(36000);
      await again.close();
      return { spawns_when_circuit_opened: spawnsAtOpen, extension_renderers_killed: killed.length,
               worker_gone_after_kill: goneAfterKill, worker_alive_after_wake: aliveAfterWake,
               spawns_after_wake: spawnsAfterWake, link_after_wake: state, steps,
               spawns_after_browser_restart: e.spawns() };
    }, { attachWorker: false });
  },
};

const wanted = (process.env.SCENARIOS || Object.keys(SCEN).join(",")).split(",");
const out = [];
for (const name of wanted) out.push(await SCEN[name]());
console.log(JSON.stringify({ chrome: process.env.RC15_REAL_CHROME ? "set" : "missing", results: out }));
