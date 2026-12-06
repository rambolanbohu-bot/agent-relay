"use strict";
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const md = (t) => DOMPurify.sanitize(marked.parse(String(t || ""), {breaks: true}));   // agent text is untrusted
const qs = new URLSearchParams(location.search);
let LANG = qs.get("lang") || localStorage.getItem("relay.lang") || ((navigator.language || "en").toLowerCase().startsWith("zh") ? "zh" : "en");
let S = null, TABS = [], BINDINGS = {}, current = qs.has("open") ? (qs.get("open") || null) : localStorage.getItem("relay.current"), timer = null;
const t = (k, vars) => { let s = k.split(".").reduce((o, x) => (o || {})[x], I18N[LANG]); if (s === undefined) s = k;
  for (const [a, b] of Object.entries(vars || {})) s = s.replaceAll("{" + a + "}", b); return s; };
const color = (id) => { let h = 0; for (const c of String(id)) h = (h * 31 + c.charCodeAt(0)) % 360; return `hsl(${h} 55% 45%)`; };
const av = (id, name) => `<span class="av" style="background:${id === "user" ? "#2563eb" : id === "relay" ? "#6b7280" : color(id)}">${esc((name || "?").trim()[0] || "?").toUpperCase()}</span>`;

function applyLang() {
  document.documentElement.lang = LANG === "zh" ? "zh-CN" : "en";
  $$("[data-t]").forEach((e) => e.textContent = t(e.dataset.t));
  $$("[data-tp]").forEach((e) => e.placeholder = t(e.dataset.tp));
  $("#lang").textContent = t("lang_btn");
  if (S) { fillModes(); render(); }
}
$("#lang").onclick = () => { LANG = LANG === "zh" ? "en" : "zh"; localStorage.setItem("relay.lang", LANG); applyLang(); poll(); };

async function api(path, body) {
  const opt = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json", "X-Relay-Token": window.RELAY_TOKEN}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(t("err." + j.code) !== "err." + j.code ? t("err." + j.code) : (j.error || r.statusText)); throw e; }
  return j;
}
const errText = (m) => { const k = "err." + m; return t(k) !== k ? t(k) : m; };
function show(el, msg) { el.hidden = !msg; el.textContent = msg || ""; }

function fillModes() {
  const v = $("#mode").value || "collaborate";
  $("#mode").innerHTML = Object.keys(S.modes).map((k) => `<option value="${k}">${esc(LANG === "zh" ? S.modes_zh[k] : S.modes[k])}</option>`).join("");
  $("#mode").value = v; $("#mode-help").textContent = t("modes." + v);
}
$("#mode").onchange = () => $("#mode-help").textContent = t("modes." + $("#mode").value);

async function refresh() {
  S = await api("/api/state");
  TABS = []; BINDINGS = {};
  if (S.browser.connected) {
    try { ({tabs: TABS, bindings: BINDINGS = {}} = await api("/api/tabs")); } catch (e) { }
  }
  const platform = $("#a-platform"), previous = platform.value;
  if (platform.options.length !== Object.keys(S.platforms).length) {
    platform.replaceChildren(...Object.entries(S.platforms).map(([k, p]) => new Option(p.name, k)));
    if (S.platforms[previous]) platform.value = previous;
  }
  const tabs = $("#a-tab"), picked = tabs.value;
  tabs.replaceChildren(new Option(t("pick_tab"), ""), ...TABS.filter(x => !x.bound_to)
    .map(x => new Option(S.platforms[x.platform].name + " · " + x.url, String(x.page))));
  tabs.value = [...tabs.options].some(o => o.value === picked) ? picked : "";
  if (!$("#mode").options.length) fillModes();
  const a = document.activeElement;
  if (a && (a.closest("#found") || a.closest("#add-agent") || a.closest("#pick"))) return;   // do not wipe what the user types
  render();
}

function render() {
  const b = S.browser;
  $("#conn").innerHTML = b.connected ? `<span class="pill ok">${t("connected")}</span> <button class="small secondary" id="btn-disc">${t("disconnect")}</button>`
                                     : `<span class="pill bad">${t("not_connected")}</span>`;
  if (b.connected) $("#btn-disc").onclick = () => api("/api/disconnect", {}).then(refresh);
  $("#connect-box").hidden = b.connected;
  show($("#connect-err"), !b.mcp_installed ? t("mcp_missing") : !b.node ? t("node_missing") : (!b.connected && b.error) ? t("connect_failed") + " (" + b.error + ")" : "");
  renderSteps();
  const card = (a) => `<div class="agent">${av(a.id, a.name)}<div class="meta"><b>${esc(a.name)}</b>${a.role ? " — " + esc(a.role) : ""}
      <small>${esc(S.platforms[a.platform]?.name || a.platform)} · ${esc(t("binding." + (BINDINGS[a.id] || "offline")))}</small>
      ${S.last_issue?.[a.id] ? `<small>${esc(t("issue." + S.last_issue[a.id]))}</small>` : ""}</div>
      <button class="small outline" data-edit="${esc(a.id)}">${t("rebind_agent")}</button><button class="small outline secondary" data-del="${esc(a.id)}">×</button></div>`;
  $("#agents").innerHTML = [["available_agents", true], ["unavailable_agents", false]].map(([label, ready]) => {
    const agents = S.agents.filter(a => (BINDINGS[a.id] === "ready") === ready);
    return agents.length ? `<p class="muted">${t(label)}</p>` + agents.map(card).join("") : "";
  }).join("") || `<p class="muted">${t("no_agents")}</p>`;
  $$("[data-del]").forEach((x) => x.onclick = () => confirm(t("remove_q")) && api("/api/agents/" + x.dataset.del, {delete: true}).then(refresh));
  $$("[data-edit]").forEach((x) => x.onclick = () => { const a = S.agents.find((y) => y.id === x.dataset.edit);
    $("#add-agent").open = true; $("#a-tab").value = ""; $("#add-agent").dataset.id = a.id; $("#a-url").value = a.url; $("#a-platform").value = a.platform; $("#a-name").value = a.name; $("#a-role").value = a.role || ""; });
  const free = TABS.filter((x) => !x.bound_to);
  $("#found").innerHTML = b.connected ? `<p class="muted" style="margin-bottom:.3rem">${t("found_tabs")} <button class="small outline" id="btn-tabs">${t("refresh")}</button></p>` +
    (free.map((x, i) => `<div class="agent">${av(x.platform, S.platforms[x.platform].name)}<div class="meta"><small>${esc(x.url)}</small>
       <div class="row"><input id="fn${i}" value="${esc(suggestName(x.platform))}" style="max-width:9rem;padding:.2rem .4rem;height:auto">
       <input id="fr${i}" placeholder="${esc(t("role"))}" style="max-width:9rem;padding:.2rem .4rem;height:auto"></div></div>
       <button class="small" data-found="${i}">${t("add")}</button></div>`).join("") || `<p class="muted">${t("no_tabs")}</p>`) : "";
  if ($("#btn-tabs")) $("#btn-tabs").onclick = refresh;
  $$("[data-found]").forEach((x) => x.onclick = async () => { const i = +x.dataset.found, tab = free[i];
    try { await api("/api/agents", {url: tab.url, platform: tab.platform, page: tab.page, name: $("#fn" + i).value, role: $("#fr" + i).value}); refresh(); } catch (e) { alert(e.message); } });
  const existing = $$("#pick input");
  const picked = new Set(existing.filter(x => x.checked).map(x => x.value));
  if (!existing.length) S.agents.filter(a => BINDINGS[a.id] === "ready").slice(0, 3).forEach(a => picked.add(a.id));
  $("#pick").innerHTML = `<legend>${t("participants")}</legend>` + S.agents.map((a) =>
    `<label><input type="checkbox" value="${esc(a.id)}" ${picked.has(a.id) ? "checked" : ""}> ${esc(a.name)}</label>`).join("");
  renderSynthesizers();
  $("#history").innerHTML = S.discussions.map((d) => `<div><a href="#" data-open="${esc(d.id)}">${esc(d.question.slice(0, 60))}</a> <span class="pill">${esc(t("st." + d.status))}</span></div>`).join("") || `<small class="muted">${t("none_yet")}</small>`;
  $$("[data-open]").forEach((x) => x.onclick = (e) => { e.preventDefault(); open(x.dataset.open); });
}
function renderSynthesizers() {
  const field = $("#syn"), old = field.value;
  const selected = new Set($$("#pick input:checked").map(x => x.value));
  const candidates = S.agents.filter(a => selected.has(a.id));
  field.replaceChildren(...candidates.map(a => new Option(a.name, a.id)));
  if (selected.has(old)) field.value = old;
}
$("#pick").addEventListener("change", renderSynthesizers);

function renderSteps() {
  const b = S.browser;
  const steps = [["step_connect", b.connected], ["step_chats", Object.values(BINDINGS).includes("ready")], ["step_agents", S.agents.length >= 2],
                 ["step_question", !!$("#q").value.trim() || !!current], ["step_start", !!current]];
  $("#steps").innerHTML = steps.map(([k, ok]) => `<li class="${ok ? "done" : ""}">${ok ? "✓ " : ""}${t(k)}</li>`).join("");
}
function suggestName(p) { const base = S.platforms[p].name; let n = base, i = 2; while (S.agents.some((a) => a.name === n)) n = base + " " + i++; return n; }

$("#a-tab").onchange = () => {
  const tab = TABS.find(x => String(x.page) === $("#a-tab").value);
  if (!tab) return;
  $("#a-url").value = tab.url;
  $("#a-platform").value = tab.platform;
  if (!$("#a-name").value) $("#a-name").value = suggestName(tab.platform);
};
$("#btn-compatible").onclick = async () => {
  try {
    const url = $("#a-url").value.trim(), name = $("#a-name").value.trim();
    const r = await api("/api/platforms", {url, name, template: $("#a-platform").value});
    await refresh();
    $("#a-platform").value = r.platform;
    $("#a-tab").value = "";
  } catch (e) { alert(e.message); }
};
$("#btn-add").onclick = async () => {
  const tab = TABS.find(x => String(x.page) === $("#a-tab").value && x.url === $("#a-url").value.trim());
  try { await api("/api/agents", {id: $("#add-agent").dataset.id || undefined, page: tab?.page, url: $("#a-url").value, platform: $("#a-platform").value, name: $("#a-name").value, role: $("#a-role").value});
        for (const f of ["#a-url", "#a-name", "#a-role"]) $(f).value = ""; delete $("#add-agent").dataset.id; $("#a-tab").value = ""; $("#add-agent").open = false; refresh();
  } catch (e) { alert(e.message); }
};
$("#btn-connect").onclick = async () => {
  $("#btn-connect").setAttribute("aria-busy", "true");
  try { await api("/api/connect", {mode: $("#connect-url").value.trim() || "autoConnect"}); } catch (e) { show($("#connect-err"), t("connect_failed") + " (" + e.message + ")"); }
  $("#btn-connect").removeAttribute("aria-busy"); refresh();
};
$("#btn-start").onclick = async () => {
  const agents = $$("#pick input:checked").map((x) => x.value);
  const body = {question: $("#q").value, goal: $("#goal").value, mode: $("#mode").value, agents,
      max_rounds: +$("#rounds").value, max_minutes: +$("#minutes").value, reply_timeout_s: +$("#timeout").value, lang: $("#dlang").value,
      context_chars: +$("#ctx").value, synthesizer: agents.includes($("#syn").value) ? $("#syn").value : agents[0]};
  try {
    const specified = S.agents.filter(a => a.id !== body.synthesizer && body.question.includes("@" + a.name));
    if (specified.length && /最终|综合|final|synthesi/i.test(body.question)
       && !confirm(t("confirm_synthesizer", {who: S.agents.find(a => a.id === body.synthesizer)?.name || ""}))) return;
    const r = await confirmedAction("/api/discussions", body);
    if (!r) return;
    show($("#start-err"), ""); open(r.id);
  } catch (e) { show($("#start-err"), e.message); }
};
$("#btn-new").onclick = () => { current = null; localStorage.removeItem("relay.current"); $("#disc").hidden = true; $("#new").hidden = false; render(); };
$$("#controls [data-act]").forEach((b) => b.onclick = () => act(b.dataset.act));
$("#btn-req").onclick = async () => { if ($("#req").value.trim()) { if (await act("require", {text: $("#req").value})) $("#req").value = ""; } };
$("#req").onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) $("#btn-req").click(); };
async function confirmedAction(path, body) {
    let r = await api(path, body);
    if (r.blocked_agents) throw new Error(Object.values(r.blocked_agents)
      .filter(c => c.problem === "tab").map(c => c.name + ": " + errText(c.detail)).join("\n"));
    if (r.needs_confirm) {                      // model / banner check: the user decides, nothing is switched
      const lines = Object.values(r.needs_confirm).map((c) => c.problem === "mode" ? t("pc_mode", {who: c.name}) : c.problem === "model" ? (c.model ? t("pc_model", {who: c.name, model: c.model, want: c.expected})
        : t("pc_model_unknown", {who: c.name, want: c.expected})) : c.problem === "unavailable" ? t("pc_unavailable", {who: c.name, why: t("why." + c.detail)}) : t("pc_tab", {who: c.name}));
      if (!confirm(t("precheck_title") + "\n\n" + lines.join("\n") + "\n\n" + t("pc_continue"))) return;
      r = await api(path, Object.assign(body, {confirmed: true}));
    }
    return r;
}
async function act(action, body) {
  try { const r = await confirmedAction(`/api/discussions/${current}/${action}`, body || {}); poll(); return Boolean(r); } catch (e) { alert(e.message); poll(); return false; }
}
function open(id) { current = id; localStorage.setItem("relay.current", id); $("#new").hidden = true; $("#disc").hidden = false; poll(); }

let V = null;
async function poll() {
  clearTimeout(timer);
  if (!current) return;
  try { V = await api("/api/discussions/" + current); } catch (e) { current = null; localStorage.removeItem("relay.current"); $("#disc").hidden = true; $("#new").hidden = false; return; }
  drawDiscussion();
  timer = setTimeout(poll, ["running", "pausing"].includes(V.d.status) ? 1500 : 5000);
}
const nm = (id) => id === "user" ? t("user") : id === "relay" ? t("relay") : id === "all" ? t("all") : (V.d.names[id] || id);
const rl = (id) => V.d.roles?.[id] || "";
const rnd = (r) => (typeof r === "number" ? t("round_n", {n: r}) : t("synthesis"));
const hl = (html) => { for (const n of Object.values(V.d.names)) html = html.replaceAll("@" + esc(n), `<span class="mention">@${esc(n)}</span>`); return html; };

function drawDiscussion() {
  const d = V.d, st = d.status;
  $("#d-title").textContent = d.question;
  $("#d-status").textContent = `${t("st." + st)} · ${t("round_n", {n: d.round || 0})}${t("of")}${d.max_rounds} · ${LANG === "zh" ? S.modes_zh[d.mode] : S.modes[d.mode]}`;
  $("#d-status").className = "pill " + ({completed: "ok", failed: "bad", blocked: "warn", stopped: "bad", running: "busy"}[st] || "");
  $("#chips").innerHTML = d.agents.map((a) => { const s = V.agent_status[a].state;
    return `<span class="chip">${av(a, nm(a))}<b>${esc(nm(a))}</b>${rl(a) ? `<span class="muted">${esc(rl(a))}</span>` : ""}
      <span class="pill ${{done: "ok", error: "bad", left: "bad", thinking: "busy", waiting: "warn"}[s] || ""}" ${s === "thinking" ? 'aria-busy="true"' : ""}>${t("ag." + s)}</span></span>`; }).join("");
  $("#export").href = `/api/discussions/${d.id}/export.md`; $("#export").setAttribute("download", d.id + ".md");
  let al = "";
  if (V.blockers.length) al += `<div class="note warn">${t("recover_note")} <button class="small" id="btn-recover">${t("recover")}</button></div>`;
  for (const a of V.uncertain) al += `<div class="note warn">${t("unc_note", {who: esc(nm(a))})} <button class="small" data-unc="${esc(a)}" data-arr="1">${t("arrived")}</button> <button class="small secondary" data-unc="${esc(a)}" data-arr="">${t("not_arrived")}</button></div>`;
  const spare = V.spare_agents.map((x) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("");
  for (const [a, code] of Object.entries(d.issues || {})) if (code !== "uncertain" && !(d.dropped || {})[a]) {
    const det = String((d.issue_detail || {})[a] || ""), why = det.split(":").pop();
    const msg = code === "unavailable" ? t("issue_unavailable", {who: esc(nm(a)), why: esc(t("why." + why))}) : t(code === "no_reply" ? "issue_no_reply" : "issue_not_sent", {who: esc(nm(a))});
    al += `<div class="note bad">${msg}<div class="row" style="margin-top:.35rem"><button class="small secondary" data-drop="${esc(a)}">${t("drop")}</button>
      ${spare ? `<select data-repl="${esc(a)}" style="max-width:12rem;padding:.2rem;height:auto"><option value="">${t("replace")} ${t("choose")}</option>${spare}</select>` : ""}
      ${a === d.synthesizer ? d.agents.filter((x) => x !== a && !(d.dropped || {})[x] && !(d.issues || {})[x]).map((x) => `<button class="small outline" data-syn="${esc(x)}">${esc(nm(x))}: ${t("syn_change")}</button>`).join("") : ""}</div></div>`; }
  if (!["completed", "stopped"].includes(st) && d.agents.filter((x) => !(d.dropped || {})[x]).length > 1)
    al += `<div class="muted">${t("syn_now")} <select id="syn-pick" style="max-width:14rem;padding:.2rem;height:auto;display:inline-block">${d.agents.filter((x) => !(d.dropped || {})[x]).map((x) =>
      `<option value="${esc(x)}" ${x === d.synthesizer ? "selected" : ""}>${esc(nm(x))}</option>`).join("")}</select></div>`;
  for (const a of Object.keys(d.dropped || {})) al += `<div class="note bad">${t("left", {who: esc(nm(a))})}</div>`;
  if ((d.incomplete || []).length) al += `<div class="note warn">${t("incomplete", {who: esc(d.incomplete.map(nm).join(", "))})}</div>`;
  $("#alerts").innerHTML = al;
  if ($("#btn-recover")) $("#btn-recover").onclick = () => act("recover");
  $$("[data-unc]").forEach((b) => b.onclick = () => act("uncertain", {agent: b.dataset.unc, arrived: !!b.dataset.arr}));
  $$("[data-drop]").forEach((b) => b.onclick = () => act("drop", {agent: b.dataset.drop}));
  $$("[data-repl]").forEach((b) => b.onchange = () => b.value && act("replace", {old: b.dataset.repl, new: b.value}));
  $$("[data-syn]").forEach((b) => b.onclick = () => act("synthesizer", {agent: b.dataset.syn}));
  if ($("#syn-pick")) $("#syn-pick").onchange = () => act("synthesizer", {agent: $("#syn-pick").value});
  const synBy = (V.stream.filter((e) => e.type === "final").pop() || {}).from;
  $("#final").innerHTML = V.final ? `<h5>${t("final")}${synBy ? ` <span class="muted">— ${esc(nm(synBy))}${rl(synBy) ? " · " + esc(rl(synBy)) : ""}</span>` : ""}</h5><div class="md">${md(V.final)}</div><button class="small secondary" id="btn-copy">${t("copy")}</button>` : "";
  if (V.final) $("#btn-copy").onclick = () => navigator.clipboard.writeText(V.final).then(() => $("#btn-copy").textContent = t("copied"));
  $("#notes").innerHTML = (V.agreed.length ? `<div><h6>${t("agreed")}</h6><ul>${V.agreed.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : "") +
    (V.disagree.length ? `<div><h6>${t("disagree")}</h6><ul>${V.disagree.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : "");
  $("#stream").innerHTML = V.stream.filter((e) => e.type !== "final").map((e) => {
    if (e.from === "relay") {
      const kind = e.type === "proposal" ? "proposal" : e.type === "directed" ? "directed" : e.type === "synthesis" ? "synthesis" : "full";
      const via = (e.asked_by || []).length ? " ← " + e.asked_by.map(nm).map(esc).join(", ") : "";
      return `<div class="sys">${esc(t("relay_sent", {to: e.to.map(nm).join(", @"), kind: t("kind." + kind), round: rnd(e.round)}))}${via}
        <details><summary>${t("show_msg")}</summary><pre>${esc(e.text)}</pre></details></div>`; }
    const user = e.from === "user";
    const to = (e.to || []).filter((x) => x !== "relay");
    return `<div class="msg ${user ? "user" : ""}">${av(e.from, nm(e.from))}<div class="bubble"><div class="who"><b>${esc(nm(e.from))}</b>
       ${rl(e.from) ? `<span class="sub">${esc(rl(e.from))} · </span>` : ""}<span class="sub">${rnd(e.round)} · ${t("kind." + e.type)}</span>
       ${to.length ? `<span class="sub"> · ${user ? t("to") : t("replies_to")} ${to.map((x) => "@" + esc(nm(x))).join(" ")}</span>` : ""}
       ${(e.mentions || []).length ? `<span class="mention"> → ${e.mentions.map((x) => "@" + esc(nm(x))).join(" ")}</span>` : ""}</div>
       <div class="md">${hl(md(e.text))}</div></div></div>`; }).join("");
  $("#at-buttons").innerHTML = d.agents.filter((a) => !(d.dropped || {})[a]).map((a) => `<button class="small outline" data-at="${esc(nm(a))}">@${esc(nm(a))}</button>`).join("")
    + `<button class="small outline" data-at="${LANG === "zh" ? "所有Agent" : "All"}">@${t("all")}</button>`;
  $$("[data-at]").forEach((b) => b.onclick = () => { $("#req").value = "@" + b.dataset.at + " " + $("#req").value.replace(/^\s+/, ""); $("#req").focus(); });
  $("#events").innerHTML = (d.events || []).slice().reverse().map((e) => `<div>${new Date(e.t * 1000).toLocaleTimeString()} ${esc(e.text)}</div>`).join("");
  const live = ["running", "pausing"].includes(st);
  $('[data-act="pause"]').disabled = !live; $('[data-act="resume"]').disabled = live || ["stopped", "failed"].includes(st);
  $('[data-act="stop"]').disabled = ["stopped", "completed", "failed"].includes(st);
  $('[data-act="finish"]').disabled = ["stopped", "completed", "failed"].includes(st);
}

applyLang();
refresh().then(() => { applyLang(); if (current) open(current); });
setInterval(() => { if (!document.hidden) refresh(); }, 8000);
$("#q").oninput = () => S && renderSteps();
