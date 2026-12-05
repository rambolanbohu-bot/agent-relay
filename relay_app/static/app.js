"use strict";
const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const md = (t) => DOMPurify.sanitize(marked.parse(String(t || "")));   // agent text is untrusted
let S = null, current = localStorage.getItem("relay.current"), timer = null;

async function api(path, body) {
  const opt = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json", "X-Relay-Token": window.RELAY_TOKEN}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
function show(el, msg) { el.hidden = !msg; el.textContent = msg || ""; }

async function refresh() {
  S = await api("/api/state");
  const b = S.browser;
  $("#conn").innerHTML = b.connected
    ? `<span class="pill ok">Chrome connected</span> <button class="small secondary" id="btn-disc">Disconnect</button>`
    : `<span class="pill bad">Chrome not connected</span>`;
  if (b.connected) $("#btn-disc").onclick = () => api("/api/disconnect", {}).then(refresh);
  $("#connect-box").hidden = b.connected;
  if (!b.mcp_installed) show($("#connect-err"), "Chrome DevTools MCP is not installed: run start.bat / start.sh again.");
  else if (!b.node) show($("#connect-err"), "Node.js 20.19+ is required (https://nodejs.org).");
  else if (b.error && !b.connected) show($("#connect-err"), "Last connection attempt: " + b.error);
  else show($("#connect-err"), "");
  if (!$("#a-platform").options.length) {
    for (const [k, p] of Object.entries(S.platforms))
      $("#a-platform").add(new Option(p.name + (p.verified ? "" : " (selectors unverified)"), k));
    for (const [k, n] of Object.entries(S.modes)) $("#mode").add(new Option(n, k));
  }
  $("#agents").innerHTML = S.agents.map((a) => `<div class="agent"><b>${esc(a.name)}</b> <span class="pill">${esc(S.platforms[a.platform]?.name || a.platform)}</span>
     ${a.role ? `<small>Role: ${esc(a.role)}</small>` : ""}<small>${esc(a.url)}</small>
     <button class="small outline" data-edit="${esc(a.id)}">Edit</button> <button class="small outline secondary" data-del="${esc(a.id)}">Remove</button></div>`).join("") || "<p><small>No agents yet. Add at least two.</small></p>";
  document.querySelectorAll("[data-del]").forEach((x) => x.onclick = () => confirm("Remove this agent?") && api("/api/agents/" + x.dataset.del, {delete: true}).then(refresh));
  document.querySelectorAll("[data-edit]").forEach((x) => x.onclick = () => {
    const a = S.agents.find((y) => y.id === x.dataset.edit);
    $("#add-agent").open = true; $("#add-agent").dataset.id = a.id;
    $("#a-url").value = a.url; $("#a-platform").value = a.platform; $("#a-name").value = a.name; $("#a-role").value = a.role || "";
  });
  const picked = new Set([...document.querySelectorAll("#pick input:checked")].map((x) => x.value));
  $("#pick").innerHTML = "<legend>Participants (2 or more)</legend>" + S.agents.map((a) =>
    `<label><input type="checkbox" value="${esc(a.id)}" ${picked.has(a.id) ? "checked" : ""}> ${esc(a.name)}</label>`).join("");
  const syn = $("#syn").value;
  $("#syn").innerHTML = S.agents.map((a) => `<option value="${esc(a.id)}">${esc(a.name)}</option>`).join("");
  if (syn) $("#syn").value = syn;
  $("#history").innerHTML = S.discussions.map((d) => `<div><a href="#" data-open="${esc(d.id)}">${esc(d.question.slice(0, 70))}</a>
     <span class="pill">${esc(d.status)}</span></div>`).join("") || "<small>None yet.</small>";
  document.querySelectorAll("[data-open]").forEach((x) => x.onclick = (e) => { e.preventDefault(); open(x.dataset.open); });
}

async function loadTabs() {
  try {
    const {tabs} = await api("/api/tabs");
    $("#tab").innerHTML = '<option value="">— pick an open chat tab —</option>' +
      tabs.map((t) => `<option value="${esc(t.url)}" data-p="${esc(t.platform)}">${esc(S.platforms[t.platform].name)}: ${esc(t.url)}</option>`).join("");
  } catch (e) { alert("Connect Chrome first (" + e.message + ")"); }
}
$("#tab").onchange = () => { const o = $("#tab").selectedOptions[0]; if (o.value) { $("#a-url").value = o.value; $("#a-platform").value = o.dataset.p; if (!$("#a-name").value) $("#a-name").value = S.platforms[o.dataset.p].name; } };
$("#btn-tabs").onclick = loadTabs;
$("#btn-add").onclick = async () => {
  try {
    await api("/api/agents", {id: $("#add-agent").dataset.id || undefined, url: $("#a-url").value, platform: $("#a-platform").value, name: $("#a-name").value, role: $("#a-role").value});
    for (const f of ["#a-url", "#a-name", "#a-role"]) $(f).value = "";
    delete $("#add-agent").dataset.id; $("#add-agent").open = false; refresh();
  } catch (e) { alert(e.message); }
};
$("#btn-connect").onclick = async () => {
  $("#btn-connect").setAttribute("aria-busy", "true");
  try { await api("/api/connect", {mode: $("#connect-url").value.trim() || "autoConnect"}); }
  catch (e) { show($("#connect-err"), e.message + " — is remote debugging on, and did you click Allow in Chrome?"); }
  $("#btn-connect").removeAttribute("aria-busy"); refresh();
};
$("#btn-start").onclick = async () => {
  const agents = [...document.querySelectorAll("#pick input:checked")].map((x) => x.value);
  try {
    const r = await api("/api/discussions", {question: $("#q").value, goal: $("#goal").value, mode: $("#mode").value,
      max_rounds: +$("#rounds").value, max_minutes: +$("#minutes").value, agents, synthesizer: agents.includes($("#syn").value) ? $("#syn").value : agents[0]});
    show($("#start-err"), ""); open(r.id);
  } catch (e) { show($("#start-err"), e.message); }
};
$("#btn-new").onclick = () => { current = null; localStorage.removeItem("relay.current"); $("#disc").hidden = true; $("#new").hidden = false; };
document.querySelectorAll("#controls [data-act]").forEach((b) => b.onclick = () => act(b.dataset.act));
$("#btn-req").onclick = async () => { if ($("#req").value.trim()) { await act("require", {text: $("#req").value}); $("#req").value = ""; } };

async function act(action, body) {
  try { await api(`/api/discussions/${current}/${action}`, body || {}); } catch (e) { alert(e.message); }
  poll();
}
function open(id) { current = id; localStorage.setItem("relay.current", id); $("#new").hidden = true; $("#disc").hidden = false; poll(); }

async function poll() {
  clearTimeout(timer);
  if (!current) return;
  let v;
  try { v = await api("/api/discussions/" + current); } catch (e) { current = null; return; }
  const d = v.d, st = d.status;
  $("#d-title").textContent = d.question;
  $("#d-status").textContent = `${st} · round ${d.round || 0}/${d.max_rounds} · ${S.modes[d.mode]}`;
  $("#d-status").className = "pill " + ({completed: "ok", failed: "bad", blocked: "warn", stopped: "bad"}[st] || "");
  $("#export").href = `/api/discussions/${d.id}/export.md`; $("#export").setAttribute("download", d.id + ".md");
  let alerts = "";
  if (v.blockers.length) alerts += `<p class="warn" style="padding:.5rem">An earlier step was interrupted (for example by a crash): ${v.blockers.length} step(s) were done in the browser but not recorded. Recover records them from the log; nothing is re-sent. <button class="small" id="btn-recover">Recover</button></p>`;
  for (const a of v.uncertain) alerts += `<p class="warn" style="padding:.5rem">Not sure whether the message to <b>${esc(v.names[a] || a)}</b> arrived. Look at that chat:
      <button class="small" data-unc="${esc(a)}" data-arr="1">It arrived</button> <button class="small secondary" data-unc="${esc(a)}" data-arr="">It did not arrive</button></p>`;
  for (const [a, why] of Object.entries(d.dropped || {})) alerts += `<p class="bad" style="padding:.5rem"><b>${esc(v.names[a] || a)}</b> left: ${esc(why)}</p>`;
  if (v.rejected.length) alerts += `<p><small>${v.rejected.length} hand-written log record(s) were rejected and are ignored.</small></p>`;
  $("#alerts").innerHTML = alerts;
  if ($("#btn-recover")) $("#btn-recover").onclick = () => act("recover");
  document.querySelectorAll("[data-unc]").forEach((b) => b.onclick = () => act("uncertain", {agent: b.dataset.unc, arrived: !!b.dataset.arr}));
  $("#final").innerHTML = v.final ? `<h4>Final solution</h4><div class="md">${md(v.final)}</div>
      <button class="small secondary" id="btn-copy">Copy</button>` : "";
  if (v.final) $("#btn-copy").onclick = () => navigator.clipboard.writeText(v.final);
  $("#notes").innerHTML = (v.agreed.length ? `<div><h6>Agreed</h6><ul>${v.agreed.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : "") +
    (v.disagree.length ? `<div><h6>Open disagreements</h6><ul>${v.disagree.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : "");
  $("#rounds").innerHTML = v.rounds.slice().reverse().map((r) => `<h5>Round ${r.n}</h5>` + r.entries.map((e) =>
    `<div class="reply"><b>${esc(e.name)}</b> ${e.reply ? `<span class="pill ${e.status === "CONVERGED" ? "ok" : ""}">${esc(e.status || "replied")}</span>` : (e.sent ? '<span class="pill warn" aria-busy="true">thinking…</span>' : '<span class="pill">waiting</span>')}
     ${e.reply ? `<div class="md">${md(e.reply)}</div>` : ""}</div>`).join("")).join("");
  $("#events").innerHTML = (d.events || []).slice().reverse().map((e) => `<div>${new Date(e.t * 1000).toLocaleTimeString()} ${esc(e.text)}</div>`).join("");
  const live = ["running", "pausing"].includes(st);
  $('[data-act="pause"]').disabled = !live; $('[data-act="resume"]').disabled = live || st === "stopped";
  $('[data-act="stop"]').disabled = ["stopped", "completed", "failed"].includes(st);
  timer = setTimeout(poll, live ? 1500 : 5000);
}

refresh().then(() => { if (current) open(current); });
setInterval(refresh, 8000);
