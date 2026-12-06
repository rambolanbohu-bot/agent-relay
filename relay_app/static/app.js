"use strict";
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (x) => String(x ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const md = (x) => DOMPurify.sanitize(marked.parse(String(x || ""), {breaks: true}));   // AI text is untrusted
const qs = new URLSearchParams(location.search);
let LANG = qs.get("lang") || localStorage.getItem("relay.lang") || "zh";
let S = null, V = null, current = qs.has("open") ? (qs.get("open") || null) : localStorage.getItem("relay.current");
let timer = null, chatSig = "", formFilled = false;
const t = (k, vars) => { let s = k.split(".").reduce((o, x) => (o || {})[x], I18N[LANG]); if (s === undefined) s = k;
  for (const [a, b] of Object.entries(vars || {})) s = s.replaceAll("{" + a + "}", b); return s; };
const has = (k) => t(k) !== k;
const color = (id) => { let h = 0; for (const c of String(id)) h = (h * 31 + c.charCodeAt(0)) % 360; return `hsl(${h} 50% 45%)`; };
const PCOLOR = {chatgpt: "#10a37f", muse: "#7c3aed", claude: "#d97706", gemini: "#2563eb"};
const hm = (ts) => new Date(ts * 1000).toLocaleTimeString(LANG === "zh" ? "zh-CN" : "en", {hour: "2-digit", minute: "2-digit"});
const day = (ts) => new Date(ts * 1000).toLocaleDateString(LANG === "zh" ? "zh-CN" : "en", {month: "short", day: "numeric"});

async function api(path, body) {
  const opt = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json", "X-Relay-Token": window.RELAY_TOKEN}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(has("err." + j.code) ? t("err." + j.code) : (j.error || r.statusText));
  return j;
}
function note(el, msg) { el.classList.toggle("hidden", !msg); el.textContent = msg || ""; }

function applyLang() {
  document.documentElement.lang = LANG === "zh" ? "zh-CN" : "en";
  $$("[data-t]").forEach((e) => e.textContent = t(e.dataset.t));
  $$("[data-tp]").forEach((e) => e.placeholder = t(e.dataset.tp));
  $("#lang").textContent = t("lang_btn");
  $("#s-lang").value = LANG;
  chatSig = "";
  if (S) { renderSide(); fillForm(true); }
  if (V) drawMeeting();
}
function setLang(l) { LANG = l; localStorage.setItem("relay.lang", l); applyLang(); api("/api/settings", {lang: l}).catch(() => {}); }
$("#lang").onclick = () => setLang(LANG === "zh" ? "en" : "zh");
$("#s-lang").onchange = () => setLang($("#s-lang").value);

// -- people -------------------------------------------------------------------------
const prof = (id) => (S?.agents || []).find((a) => a.id === id);
const nm = (id) => id === "user" ? t("user") : id === "relay" ? t("relay") : (V?.m.people[id]?.name || prof(id)?.name || id);
const plat = (id) => V?.m.people[id]?.platform || prof(id)?.platform;
const av = (id) => { const n = nm(id), bg = id === "user" ? "#16a34a" : id === "relay" ? "#9ca3af" : (PCOLOR[plat(id)] || color(id));
  return `<span class="av" style="background:${bg}">${esc((n || "?").trim()[0] || "?").toUpperCase()}</span>`; };

// -- state / sidebar ------------------------------------------------------------------
async function refresh() {
  try { S = await api("/api/state"); } catch (e) { return; }
  if (!localStorage.getItem("relay.lang") && S.settings.lang && S.settings.lang !== LANG && !qs.get("lang")) { LANG = S.settings.lang; applyLang(); }
  renderSide();
  fillForm(false);
}
function renderSide() {
  const b = S.browser;
  $("#ver").textContent = t("version_line", {sha: (S.build?.sha || "?").slice(0, 7), build: S.build?.build || "?"});
  // this page came from another build than the process now answering: reload it
  $("#stale").classList.toggle("hidden", !S.build || S.build.build === window.RELAY_BUILD);
  $("#conn").innerHTML = b.connected ? `<span class="pill ok">● ${t("connected")}</span>` : b.connecting ? `<span class="pill busy">${t("connecting")}</span>`
    : `<span class="pill bad">○ ${t("not_connected")}</span>`;
  $("#setup").classList.toggle("hidden", b.connected);
  $("#connect-msg").textContent = !b.mcp_installed ? t("mcp_missing") : !b.node ? t("node_missing") : (!b.connected && b.error) ? t("connect_failed") : "";
  if (SEARCH) return;
  const arch = $("#show-arch").checked;
  const ms = S.meetings.filter((m) => arch || !m.archived);
  const now = Date.now() / 1000, grp = (u) => now - u < 86400 ? "today" : now - u < 7 * 86400 ? "week" : "older";
  let last = null;
  $("#list").innerHTML = ms.map((m) => { const g = grp(m.updated), head = g !== last ? `<div class="grp">${t("grp." + g)}</div>` : ""; last = g;
    return head + `<a class="mt ${m.id === current ? "on" : ""}" data-open="${esc(m.id)}"><b>${esc(m.title)}</b>
     <small>${day(m.updated)} ${hm(m.updated)} · <span class="pill ${stCls(m.status)}">${esc(t("st." + m.status))}</span>${m.archived ? " · " + t("archive") : ""}</small></a>`; }).join("")
    || `<p class="muted pad">${t("none_yet")}</p>`;
  $$("[data-open]").forEach((x) => x.onclick = () => openMeeting(x.dataset.open));
}
const stCls = (s) => ({running: "busy", budget: "warn", blocked: "bad", ended: "gray", paused: "warn"}[s] || "");
$("#show-arch").onchange = renderSide;
$("#btn-reload").onclick = () => location.reload();

let SEARCH = "", searchT = null;
$("#q").oninput = () => { clearTimeout(searchT); searchT = setTimeout(doSearch, 300); };
async function doSearch() {
  SEARCH = $("#q").value.trim();
  if (!SEARCH) return renderSide();
  const r = (await api("/api/search?q=" + encodeURIComponent(SEARCH))).results;
  const title = (id) => (S.meetings.find((m) => m.id === id) || {}).title || id;
  $("#list").innerHTML = r.map((h) => `<div class="hit" data-hit="${esc(h.meeting)}" data-no="${h.no ?? ""}"><b>${esc(title(h.meeting))}</b>${h.no ? " #" + h.no : ""}<br>${esc(h.snippet)}</div>`).join("")
    || `<p class="muted pad">${t("search_none")}</p>`;
  $$("[data-hit]").forEach((x) => x.onclick = () => openMeeting(x.dataset.hit, x.dataset.no));
}

// -- new meeting ----------------------------------------------------------------------
function fillForm(force) {
  if (formFilled && !force) return;
  const a = document.activeElement;
  if (!force && a && a.closest && a.closest("#newcard")) return;
  const st = S.settings, agents = S.agents;
  const modeV = $("#n-mode").value || st.mode || "free";
  $("#n-mode").innerHTML = S.modes.map((k) => `<option value="${k}">${esc(t("modes." + k))}</option>`).join("");
  $("#n-mode").value = modeV; modeHelp();
  const known = (id) => agents.some((x) => x.id === id) ? id : null;
  const pick = [];
  for (const i of [0, 1]) pick.push(known($("#m" + i)?.value) || (known(st.members[i]) !== pick[0] && known(st.members[i]))
    || agents.map((x) => x.id).find((id) => !pick.includes(id)) || agents[0]?.id);
  const host = $$("[name=host]").find((x) => x.checked)?.value ?? String(Math.max(0, pick.indexOf(st.host)));
  $("#n-members").innerHTML = [0, 1].map((i) => `<div><label><span>${t("member_n", {n: i + 1})}</span>
      <select id="m${i}">${agents.map((x) => `<option value="${esc(x.id)}" ${x.id === pick[i] ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
      <label><input type="radio" name="host" value="${i}" ${String(i) === host ? "checked" : ""}> ${t("host")}</label>
      <input id="d${i}" placeholder="${esc(t("duty_ph"))}" value="${esc($("#d" + i)?.value || "")}"></div>`).join("");
  drawStatus();
  const b = st.budget || {};
  if (!$("#b-chars").value) { $("#b-chars").value = b.chars; $("#b-ai").value = b.max_ai; $("#b-min").value = b.minutes; $("#b-chain").value = b.chain; }
  formFilled = true;
}
let DISC = null;
async function discover() { if (!S?.browser.connected) { DISC = null; return; } try { DISC = await api("/api/tabs"); } catch (e) { DISC = null; } drawStatus(); }
function drawStatus() {
  if (!S) return;
  $("#n-status").innerHTML = S.agents.map((a) => { const s = DISC ? DISC.profiles[a.id] : (S.browser.connected ? "checking" : "offline");
    return `<span class="pill ${{ready: "ok", login: "bad", quota: "bad", missing: "warn", unsupported: "warn"}[s] || "gray"}">${esc(a.name)}：${t("ps." + s)}</span>`; }).join(" ");
}
function modeHelp() { $("#mode-help").textContent = t("modes_help." + $("#n-mode").value); if ($("#n-mode").value === "custom") $("#rules-box").open = true; }
$("#n-mode").onchange = modeHelp;
$("#btn-start").onclick = async () => {
  const members = [$("#m0").value, $("#m1").value];
  const hi = +($$("[name=host]").find((x) => x.checked)?.value || 0);
  const budget = {chars: +$("#b-chars").value, max_ai: +$("#b-ai").value, minutes: +$("#b-min").value, chain: +$("#b-chain").value};
  const body = {goal: $("#n-goal").value, title: $("#n-title").value, mode: $("#n-mode").value, rules: $("#n-rules").value, members,
                host: members[hi], duties: {[members[0]]: $("#d0").value, [members[1]]: $("#d1").value}, budget, lang: LANG};
  $("#btn-start").setAttribute("aria-busy", "true");
  try {
    if ($("#n-save").checked) await api("/api/settings", {members, host: members[hi], mode: body.mode, budget});
    const r = await api("/api/meetings", body);
    note($("#start-err"), ""); $("#n-goal").value = ""; $("#n-title").value = "";
    await refresh(); openMeeting(r.id);
  } catch (e) { note($("#start-err"), e.message); }
  $("#btn-start").removeAttribute("aria-busy");
};
$("#btn-new").onclick = () => { current = null; V = null; localStorage.removeItem("relay.current"); showHome(); renderSide(); };
function showHome() { $("#home").classList.remove("hidden"); $("#meet").classList.add("hidden"); }
$("#btn-connect").onclick = () => connect($("#btn-connect"));
async function connect(btn) {
  btn.setAttribute("aria-busy", "true");
  try { await api("/api/connect", {mode: $("#s-url").value.trim() || undefined}); } catch (e) { $("#connect-msg").textContent = t("connect_failed") + " (" + e.message + ")"; }
  btn.removeAttribute("aria-busy"); await refresh(); drawSettings();
}

// -- meeting --------------------------------------------------------------------------
let jumpTo = null;
function openMeeting(id, no) {
  current = id; jumpTo = no ? +no : null; chatSig = ""; localStorage.setItem("relay.current", id);
  $("#home").classList.add("hidden"); $("#meet").classList.remove("hidden");
  renderSide(); poll();
}
async function poll() {
  clearTimeout(timer);
  if (!current) return;
  try { V = await api("/api/meetings/" + current); } catch (e) { current = null; V = null; localStorage.removeItem("relay.current"); showHome(); return; }
  drawMeeting();
  timer = setTimeout(poll, ["running", "budget"].includes(V.m.status) || Object.values(V.agents).some((a) => a.state === "generating") ? 1000 : 4000);
}
async function act(action, body) {
  try { const r = await api(`/api/meetings/${current}/${action}`, body || {}); poll(); refresh(); return r || true; }
  catch (e) { alert(e.message); poll(); return false; }
}
const roleOf = (id) => id === V.m.host ? `<span class="crown">♛ ${t("host_badge")}</span>` : `<span class="muted">${t("member")}</span>`;
const agCls = (s) => ({generating: "busy", sending: "busy", verifying: "busy", queued: "warn", error: "bad", uncertain: "bad", offline: "gray", idle: "ok"}[s] || "");

function drawMeeting() {
  const m = V.m, st = m.status, live = ["running", "budget"].includes(st);
  $("#m-title").textContent = m.title;
  $("#m-status").textContent = t("st." + st); $("#m-status").className = "pill " + stCls(st);
  $("#m-goal").textContent = t("modes." + m.mode) + " · " + m.goal;
  $("#btn-arch").textContent = m.archived ? t("unarchive") : t("archive");
  $("#m-members").innerHTML = m.members.map((a) => { const s = V.agents[a];
    return `<div class="mem">${av(a)}<div><b>${esc(nm(a))}</b> ${roleOf(a)}${m.people[a].duty ? `<small>${esc(m.people[a].duty)}</small>` : ""}</div>
      <span class="pill ${agCls(s.state)}" title="${esc(s.completion ? s.completion.reason : "")}" ${s.state === "generating" ? 'aria-busy="true"' : ""}>${t("ag." + s.state)}${s.queue ? " · " + s.queue : ""}</span></div>`; }).join("");
  const b = m.budget;
  $("#m-budget").textContent = t("budget_line", {n: m.ai_count, max: b.max_ai, min: V.elapsed_min, maxmin: b.minutes}) +
    (m.ai_count > b.max_ai ? t("budget_over") : "");
  $("#m-budget").title = V.latency.p95_s != null ? t("p95", {s: V.latency.p95_s}).replace(/^ · /, "") : "";
  $("#btn-pause").disabled = !live; $("#btn-resume").disabled = live || st === "ended" || st === "blocked";
  $("#btn-end").textContent = st === "ended" ? t("reopen") : t("end");
  $("#btn-summary").disabled = $("#btn-final").disabled = st === "blocked";
  $("#btn-export").href = `/api/meetings/${m.id}/export.md`;
  const spare = S.agents.filter((x) => !m.members.includes(x.id));
  $("#sel-host").innerHTML = `<option value="">${t("change_host")}</option>` + m.members.filter((a) => a !== m.host).map((a) => `<option value="${esc(a)}">${esc(nm(a))}</option>`).join("");
  $("#sel-replace").innerHTML = `<option value="">${t("replace")}</option>` + m.members.flatMap((o) => spare.map((n) =>
    `<option value="${esc(o)}|${esc(n.id)}">${esc(t("replace_with", {old: nm(o), new: n.name}))}</option>`)).join("");
  const topic = (m.topics || []).filter((x) => x.status === "open").pop();
  $("#m-topic").textContent = topic ? t("topic_now", {t: topic.title}) : "";
  drawAlerts(); drawChat(); drawOutcomes(); drawHint();
  $$("#at [data-at]").forEach((x) => x.remove());
  $("#at").insertAdjacentHTML("afterbegin", m.members.map((a) => `<button class="s outline" data-at="${esc(nm(a))}">@${esc(nm(a))}</button>`).join(""));
  $$("[data-at]").forEach((x) => x.onclick = () => { const v = $("#say").value.replace(/^@\S+\s*/, ""); $("#say").value = "@" + x.dataset.at + " " + v; $("#say").focus(); });
}

function drawAlerts() {
  const m = V.m, out = [];
  const btn = (label, attrs, cls = "") => `<button class="s ${cls}" ${attrs}>${esc(label)}</button>`;
  if (m.status === "paused" && V.pause_reason && V.pause_reason.kind !== "user")
    out.push(`<div class="note warn">${t("pr." + V.pause_reason.kind, {who: esc((V.pause_reason.agents || []).map(nm).join("、")),
      stage: esc(V.pause_reason.stage || ""), err: esc(V.pause_reason.error || "")})} ${V.pause_reason.kind === "precheck" ? "" : btn(t("resume"), 'data-x="resume"')}</div>`);
  else if (m.status === "paused" && V.pause_reason && V.pause_reason.kind === "user") out.push(`<div class="muted" style="margin:.3rem 1rem 0">${t("pr.user")}</div>`);
  if (!S.browser.connected && m.status !== "ended") out.push(`<div class="note warn">${t("a_offline")} ${btn(t("connect"), 'data-x="connect"')}</div>`);
  if (V.storage_error) out.push(`<div class="note warn">${t("a_storage")}</div>`);
  if (V.blocked) out.push(`<div class="note warn">${t("a_blocked")} ${btn(t("recover"), 'data-x="recover"')}</div>`);
  for (const a of m.members) {
    const s = V.agents[a], who = esc(nm(a));
    if (s.state === "uncertain") out.push(`<div class="note bad">${t(s.detail === "submitted_no_turn" ? "a_submitted_no_turn" : "a_uncertain", {who})} ${btn(t("arrived"), `data-unc="${esc(a)}" data-arr="1"`)} ${btn(t("not_arrived"), `data-unc="${esc(a)}" data-arr=""`, "secondary")}</div>`);
    else if (s.state === "error" && s.issue === "session_unavailable") out.push(`<div class="note warn">${t("a_session", {who})} ${btn(t("retry"), `data-retry="${esc(a)}"`)} ${btn(t("rebuild"), `data-rebuild="${esc(a)}"`, "secondary")}</div>`);
    else if (s.state === "error" && s.issue === "session_choose") out.push(`<div class="note warn">${t("a_session_choose", {who})} ${(s.session.candidates || []).map((c) =>
      btn(t("bind_this", {p: c.path}), `data-bind="${esc(a)}" data-page="${c.page}"`)).join(" ")} ${btn(t("rebuild"), `data-rebuild="${esc(a)}"`, "secondary")}</div>`);
    else if (s.state === "error") out.push(`<div class="note bad">${t(has("a_" + s.issue) ? "a_" + s.issue : "a_not_sent", {who, d: esc(has("err." + s.detail) ? t("err." + s.detail) : s.detail || "")})} ${btn(t("retry"), `data-retry="${esc(a)}"`)}</div>`);
    if (s.state === "error" && s.issue === "composer_not_clean") out.push(`<div class="note warn">${t("a_composer_not_clean", {who, d: t("cnc." + s.detail)})} ${btn(t("clear_box"), `data-clear="${esc(a)}"`)}</div>`);
    if (s.state === "error" && s.issue === "internal_error") out.push(`<div class="note bad">${t("a_internal_error", {who, d: esc(s.detail || "")})} ${btn(t("retry"), `data-retry="${esc(a)}"`)}</div>`);
    if (s.state === "error" && s.issue === "attachment_failed") out.push(`<div class="note bad">${t("a_attachment_failed", {who, d: esc(s.detail || "")})} ${btn(t("retry"), `data-retry="${esc(a)}"`)} ${btn(t("skip_files"), `data-skip="${esc(a)}"`, "secondary")}</div>`);
    if (s.attention === "choice") out.push(`<div class="note warn">${t("a_choice", {who})}</div>`);
  }
  if (m.status === "budget") out.push(`<div class="note warn">${t("a_budget")} ${btn(t("cont"), 'data-x="continue"')} ${btn(t("req_summary"), 'data-x="summary"', "secondary")} ${btn(t("req_final"), 'data-x="final"', "contrast")}</div>`);
  for (const [a, w] of Object.entries(m.warnings || {})) if (m.members.includes(a))
    out.push(w.ok ? `<div class="muted" style="margin:.3rem 1rem 0">${t("a_mode", {who: esc(nm(a)), model: esc(w.model)})}</div>`
      : `<div class="note warn">${w.model ? t("a_model", {who: esc(nm(a)), model: esc(w.model), want: esc(w.expected)}) : t("a_model_unknown", {who: esc(nm(a)), want: esc(w.expected)})}</div>`);
  if (m.status === "ended") out.push(`<div class="note gray">${t("ended_note")}</div>`);
  $("#alerts").innerHTML = out.join("");
  $$("[data-unc]").forEach((x) => x.onclick = () => act("uncertain", {agent: x.dataset.unc, arrived: !!x.dataset.arr}));
  $$("[data-retry]").forEach((x) => x.onclick = () => act("retry", {agent: x.dataset.retry}));
  $$("[data-skip]").forEach((x) => x.onclick = () => act("skip_files", {agent: x.dataset.skip}));
  $$("[data-clear]").forEach((x) => x.onclick = () => confirm(t("clear_box_q", {who: nm(x.dataset.clear)})) &&
    act("clear_composer", {agent: x.dataset.clear, confirmed: true}));
  $$("[data-bind]").forEach((x) => x.onclick = () => confirm(t("bind_confirm")) && act("bind", {agent: x.dataset.bind, page: +x.dataset.page}));
  $$("[data-rebuild]").forEach((x) => x.onclick = () => act("rebuild", {agent: x.dataset.rebuild}));
  $$("[data-x]").forEach((x) => x.onclick = () => ({connect: () => connect(x), recover: () => act("recover"), continue: () => act("continue", {}),
    resume: () => act("resume"),
    summary: () => act("request", {what: "summary"}), final: () => act("request", {what: "final"})})[x.dataset.x]());
}

const hl = (html) => { for (const a of V.m.members) { const n = esc(nm(a)); html = html.replaceAll("@" + n, `<span class="mention">@${n}</span>`); } return html; };
function files(c) {
  if (!(c.files || []).length) return "";
  return `<div>${c.files.map((f) => { const info = V.files[f] || {name: f};
    const st = Object.entries(c.fstat || {}).map(([a, s]) => `${esc(nm(a))} ${t("fs." + ((s || {})[f] || "pending"))}${(c.fwhy?.[a]?.[f]) ? "（" + esc(c.fwhy[a][f]) + "）" : ""}`).join(" · ");
    return `<span class="file" title="${esc(st)}">📎 ${esc(info.name)} <span class="muted">${esc(st)}</span></span>`; }).join("")}</div>`;
}
function deliveries(c) {
  const parts = Object.entries(c.to || {}).map(([a, s]) => `<span class="${{queued: "q", uncertain: "u", cancelled: "c"}[s] || ""}">→ ${esc(nm(a))} ${t("dl." + s)}</span>`);
  return parts.length ? `<div class="dl">${parts.join(" · ")}</div>` : "";
}
function drawChat() {
  const sig = JSON.stringify([V.chat.length, V.chat.map((c) => [c.to, c.fstat]), V.notices.length, LANG, V.m.host]);
  if (sig === chatSig) return;
  chatSig = sig;
  const box = $("#chat"), atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 120;
  const rows = V.chat.map((c) => ({t: c.t, c})).concat(V.notices.filter((e) => e.status || has("ev." + e.text) || e.agent).map((e) => ({t: e.t, e})));
  rows.sort((a, b) => a.t - b.t);
  box.innerHTML = rows.map(({c, e}) => {
    if (e) { const who = e.agent ? nm(e.agent) + "：" : "";
      return `<div class="sys"><span>${hm(e.t)} ${esc(has("ev." + e.text) ? who + t("ev." + e.text) : who + e.text)}</span></div>`; }
    if (c.from === "relay" || c.kind === "request") {
      const label = has("sys." + c.label) ? t("sys." + c.label) : c.label || "";
      return `<div class="sys" id="no-${c.no}"><span>#${c.no} ${hm(c.t)} ${esc(label)}</span>
        <details><summary class="muted">${t("show")}</summary><pre>${esc(c.text)}</pre>${deliveries(c)}</details></div>`; }
    const me = c.from === "user";
    const tags = (c.cmd ? ` <span class="pill ok">${t("cmd." + c.cmd)}</span>` : "") + (c.long ? ` <span class="pill warn">${t("long")}</span>` : "");
    return `<div class="msg ${me ? "me" : ""}" id="no-${c.no}">${av(c.from)}<div class="bub">
      <div class="who"><b>${esc(nm(c.from))}</b>${me ? "" : roleOf(c.from)}${c.former ? t("former") : ""} · #${c.no} · ${hm(c.t)}${tags}</div>
      <div class="txt ${c.kind === "final" ? "final" : ""}">${hl(md(c.text))}</div>${files(c)}${deliveries(c)}</div></div>`;
  }).join("");
  if (jumpTo && $("#no-" + jumpTo)) { $("#no-" + jumpTo).scrollIntoView({block: "center"}); jumpTo = null; }
  else if (atEnd) box.scrollTop = box.scrollHeight;
}

function drawOutcomes() {
  const arts = (V.artifacts || []).slice().reverse();
  $("#outcomes").innerHTML = `<h6>${t("outcomes")}</h6>` + (arts.map((a) => `<div class="art">
      <div class="row"><b class="grow">${esc(has("art." + a.kind) ? t("art." + a.kind) : a.kind)} ${t("version", {v: a.version})}</b>
        ${a.approved ? `<span class="pill ok">${t("approved")}</span>` : `<button class="s" data-approve="${esc(a.id)}">${t("approve")}</button>`}</div>
      <div class="muted">${esc(a.title)} · ${esc(a.by_name || a.by)} · ${hm(a.t)} · <a href="#" data-src="${a.source_no}">${t("source", {no: a.source_no})}</a></div>
      <div class="row" style="margin-top:.3rem"><button class="s outline" data-copy="${esc(a.id)}">${t("copy")}</button>
        <a class="s" href="/api/meetings/${V.m.id}/artifacts/${a.id}.md">MD</a><a class="s" href="/api/meetings/${V.m.id}/artifacts/${a.id}.txt">TXT</a></div>
      <div class="md">${md(a.content)}</div></div>`).join("") || `<p class="muted">${t("no_outcomes")}</p>`);
  $$("[data-approve]").forEach((x) => x.onclick = () => act("approve", {artifact: x.dataset.approve}));
  $$("[data-copy]").forEach((x) => x.onclick = () => { const a = V.artifacts.find((y) => y.id === x.dataset.copy);
    navigator.clipboard.writeText(a.content).then(() => x.textContent = t("copied")); });
  $$("[data-src]").forEach((x) => x.onclick = (ev) => { ev.preventDefault(); const el = $("#no-" + x.dataset.src); if (el) el.scrollIntoView({block: "center"}); });
}

$("#btn-pause").onclick = () => act("pause");
$("#btn-resume").onclick = () => act("resume");
$("#btn-summary").onclick = () => act("request", {what: "summary"});
$("#btn-final").onclick = () => act("request", {what: "final"});
$("#btn-end").onclick = () => act(V.m.status === "ended" ? "reopen" : "end");
$("#btn-rename").onclick = () => { const v = prompt(t("rename_q"), V.m.title); if (v) act("rename", {title: v}); };
$("#btn-arch").onclick = () => act("archive", {archived: !V.m.archived});
$("#btn-goal").onclick = () => { const v = prompt(t("goal_q"), V.m.goal); if (v && v !== V.m.goal) act("goal", {goal: v}); };
$("#btn-outcomes").onclick = () => $("#outcomes").classList.toggle("show");
$("#sel-host").onchange = () => { const v = $("#sel-host").value; if (v) act("host", {agent: v}); };
$("#sel-replace").onchange = () => { const v = $("#sel-replace").value; if (v) { const [o, n] = v.split("|"); act("replace", {old: o, new: n}); } };
// -- attachments: image / file, per-AI target and compatibility shown BEFORE sending -------
let FILES = [];
const IMG_EXT = [".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".heic", ".heif"];
const mb = (n) => (n / 1048576).toFixed(n < 1048576 ? 2 : 1) + " MB";
function capsOf(a) { return (S.capabilities || {})[plat(a)] || {images: [], files: [], max_mb: 20}; }
function drawHint() {
  if (!V) return;
  $("#attach-hint").innerHTML = V.m.members.map((a) => { const c = capsOf(a);
    const imgs = c.images.filter((e) => !(/heic|heif/.test(e)) || c.heic).map((e) => e.slice(1).toUpperCase() + (c.convert.includes(e) ? "*" : ""));
    return `${esc(nm(a))}：${t("hint_images")} ${imgs.join("/")} · ${t("hint_files")} ${c.files.map((e) => e.slice(1).toUpperCase()).join("/")} · ≤${c.max_mb} MB`; }).join("<br>") +
    `<br>${t("hint_convert")}`;
}
function compatLine(f) {
  return V.m.members.filter((a) => f.targets === "all" || f.targets === a).map((a) => { const c = (f.compat || {})[a] || {};
    const txt = c.action === "send" ? "✓" : c.action === "convert" ? t("will_convert", {to: (c.to || "").split("/")[1]}) : "✗ " + t("why_reject." + (c.reason || "unsupported_type"));
    return `<span class="${c.action === "reject" ? "bad" : c.action === "convert" ? "conv" : ""}">${esc(nm(a))} ${esc(txt)}</span>`; }).join(" · ");
}
function drawFiles() {
  $("#pending-files").innerHTML = FILES.map((f, i) => `<span class="pf">${f.preview ? `<img src="${f.preview}" alt="">` : "📄"}
      <span><b>${esc(f.name)}</b> · ${mb(f.size)}<br>${compatLine(f)}</span>
      <select data-tg="${i}"><option value="all">${t("to_all_ai")}</option>${V.m.members.map((a) => `<option value="${esc(a)}" ${f.targets === a ? "selected" : ""}>@${esc(nm(a))}</option>`).join("")}</select>
      <span class="x" data-rm="${i}" title="${t("remove_file")}">×</span></span>`).join("");
  $$("[data-rm]").forEach((x) => x.onclick = () => { FILES.splice(+x.dataset.rm, 1); drawFiles(); });
  $$("[data-tg]").forEach((x) => x.onchange = () => { FILES[+x.dataset.tg].targets = x.value; drawFiles(); });
}
let PICK = "image";
$("#btn-img").onclick = () => { PICK = "image"; $("#file").accept = IMG_EXT.join(","); $("#file").click(); };
$("#btn-doc").onclick = () => { PICK = "file"; $("#file").accept = ".pdf,.docx,.txt,.csv,.xlsx,.md"; $("#file").click(); };
$("#file").onchange = async () => {
  for (const f of $("#file").files) {
    if (f.size > 20 * 1048576) { alert(f.name + ": " + t("err.file_too_large")); continue; }
    try { const r = await fetch(`/api/meetings/${current}/upload`, {method: "POST", headers: {"X-Relay-Token": window.RELAY_TOKEN, "X-File-Name": encodeURIComponent(f.name)}, body: f});
      const j = await r.json(); if (!r.ok) throw new Error(has("err." + j.code) ? t("err." + j.code) : j.error);
      j.targets = "all"; if (f.type.startsWith("image/")) j.preview = URL.createObjectURL(f);
      FILES.push(j); }
    catch (e) { alert(f.name + ": " + e.message); }
  }
  $("#file").value = ""; drawFiles();
};
$("#btn-say").onclick = async () => { const v = $("#say").value.trim(); if (!v && !FILES.length) return;
  const targetsOf = (f) => f.targets === "all" ? null : [f.targets];
  const blocked = FILES.filter((f) => V.m.members.filter((a) => f.targets === "all" || f.targets === a).every((a) => ((f.compat || {})[a] || {}).action === "reject"));
  if (blocked.length && !confirm(t("all_rejected", {names: blocked.map((f) => f.name).join(", ")}))) return;
  if (await act("say", {text: v, files: FILES.map((f) => ({id: f.id, targets: targetsOf(f)}))})) { $("#say").value = ""; FILES = []; drawFiles(); chatSig = ""; } };
$("#say").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#btn-say").click(); } };

// -- settings -------------------------------------------------------------------------
$("#btn-settings").onclick = () => { $("#dlg-settings").showModal(); drawSettings(); };
$("#close-settings").onclick = () => $("#dlg-settings").close();
$("#s-connect").onclick = () => connect($("#s-connect"));
$("#s-disconnect").onclick = async () => { await api("/api/disconnect", {}); await refresh(); drawSettings(); };
$("#s-auto").onchange = () => api("/api/settings", {auto_connect: $("#s-auto").checked}).then(refresh);
$("#s-audit").onchange = () => api("/api/settings", {focus_audit: $("#s-audit").checked}).then(refresh);
$("#s-submit").onchange = () => api("/api/settings", {submit_mode: $("#s-submit").value}).then(refresh);
$("#s-inspect").onclick = async () => {
  try { const d = await api("/api/inspect", {}); $("#s-diag-out").classList.remove("hidden"); $("#s-diag-out").textContent = JSON.stringify(d, null, 1); }
  catch (e) { alert(e.message); } };
$("#s-diag").onclick = async () => { const d = await api("/api/diagnostics"); $("#s-diag-out").classList.remove("hidden");
  $("#s-diag-out").textContent = JSON.stringify(d, null, 1); };
$("#s-launch").onchange = () => api("/api/settings", {launch_chrome: $("#s-launch").checked}).then(refresh);
$("#c-add").onclick = async () => { try { await api("/api/platforms", {url: $("#c-url").value.trim(), template: $("#c-tpl").value, name: $("#c-name").value.trim()});
  await refresh(); drawSettings(); } catch (e) { alert(e.message); } };
async function drawSettings() {
  if (!S) return;
  $("#s-conn").innerHTML = $("#conn").innerHTML;
  $("#s-auto").checked = !!S.settings.auto_connect; $("#s-launch").checked = !!S.settings.launch_chrome;
  $("#s-audit").checked = !!S.settings.focus_audit; $("#s-submit").value = S.settings.submit_mode || "enter";
  $("#c-tpl").innerHTML = ["chatgpt", "muse", "claude", "gemini"].map((k) => `<option value="${k}">${esc(t("tpl") + " " + S.platforms[k].name)}</option>`).join("");
  const opts = (sel) => Object.entries(S.platforms).map(([k, p]) => `<option value="${k}" ${k === sel ? "selected" : ""}>${esc(p.name)}</option>`).join("");
  $("#s-profiles").innerHTML = S.agents.map((a) => `<div class="prof" data-prof="${esc(a.id)}">${av(a.id)}
      <input data-f="name" value="${esc(a.name)}"><input data-f="url" value="${esc(a.url)}"><select data-f="platform">${opts(a.platform)}</select>
      <div class="row"><button class="s" data-save>${t("save")}</button><button class="s secondary outline" data-del>${t("del")}</button></div></div>`).join("");
  $$("[data-prof]").forEach((row) => {
    const id = row.dataset.prof, f = (k) => row.querySelector(`[data-f=${k}]`).value;
    row.querySelector("[data-save]").onclick = async () => { try { await api("/api/agents", {id, name: f("name"), url: f("url"), platform: f("platform")}); await refresh(); drawSettings(); } catch (e) { alert(e.message); } };
    row.querySelector("[data-del]").onclick = async () => { if (confirm(t("del") + "?")) { await api("/api/agents/" + id, {delete: true}); await refresh(); drawSettings(); } };
  });
  await discover();
  const tabs = DISC ? DISC.tabs : [];
  $("#s-tabs").innerHTML = tabs.map((x, i) => `<div class="row">${esc(S.platforms[x.platform].name)} · <span class="grow">${esc(x.url)}</span>
      ${S.agents.some((a) => a.platform === x.platform) ? "" : `<button class="s outline" data-tab="${i}">${t("add_profile")}</button>`}</div>`).join("") || t("no_tabs");
  $$("[data-tab]").forEach((x) => x.onclick = async () => { const tab = tabs[+x.dataset.tab];
    try { await api("/api/agents", {platform: tab.platform, url: tab.url, name: S.platforms[tab.platform].name}); await refresh(); drawSettings(); } catch (e) { alert(e.message); } });
}
$("#s-add").onclick = async () => {
  const p = prompt("Platform: " + Object.keys(S.platforms).join(" / "), "claude"); if (!p || !S.platforms[p]) return;
  const url = prompt("URL", "https://" + S.platforms[p].hosts[0] + "/"); if (!url) return;
  try { await api("/api/agents", {platform: p, url, name: S.platforms[p].name}); await refresh(); drawSettings(); } catch (e) { alert(e.message); }
};

applyLang();
refresh().then(() => { fillForm(true); if (current) openMeeting(current); else showHome(); });
setInterval(() => { if (!document.hidden) refresh(); }, 3000);
setInterval(() => { if (!document.hidden && !$("#home").classList.contains("hidden")) discover(); }, 10000);
setTimeout(discover, 800);
