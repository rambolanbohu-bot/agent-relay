/**
 * Agent Relay popup (RC15 candidate 4): the ONLY place a chat is authorized.
 *
 * The user opens a ChatGPT or Muse chat, clicks the extension icon and
 * presses "Authorize this chat". Authorizing never sends anything; the
 * collaboration is started separately from the usual Agent Relay entry.
 * No tab id, port, cookie, password or URL is ever typed in here.
 */
"use strict";

var TEXT = {
  zh: {
    title: "Agent Relay 聊天授权", run: "协作状态", grant: "授权当前聊天", revoke: "撤销当前聊天授权",
    pause: "暂停协作", resume: "继续协作", stop: "停止协作（撤销全部授权）",
    authorized: "已授权", not_authorized: "未授权", paused: "已暂停", waiting: "等待回复",
    active: "运行中", idle: "空闲", host_down: "本机组件未连接",
    tab_ok: "当前标签页：{site} 聊天，可授权", tab_here: "当前标签页：已授权的聊天",
    tab_other: "当前标签页不是 ChatGPT 或 Muse 聊天",
    tab_bad: "当前页面不能授权：{why}", granted: "已授权。授权不会自动发送任何消息。",
    granted_new: "已授权新聊天。第一条由 Agent Relay 发出的消息会确定这个聊天。",
    revoked: "已撤销授权。", stopped: "已停止协作并撤销全部授权。",
    failed: "未能授权：{why}",
    note: "只有你在这里点击授权的聊天才会被 Agent Relay 读取或发送。切换到别的聊天、关闭标签页、重启浏览器后需要重新授权。遇到真人验证（如 Cloudflare），请你自己在页面上完成。",
    lang: "English",
    why: { not_a_chat_page: "请先打开一个具体的聊天", chat_identity_unavailable: "请先打开一个具体的聊天",
           unsupported_site: "不是 ChatGPT 或 Muse", page_not_ready_reload_the_tab: "页面还没准备好，请刷新后再试",
           chat_changed: "聊天刚刚变了，请再试一次", page_did_not_activate: "页面没有响应，请刷新后再试",
           no_active_tab: "没有找到当前标签页", navigated_away: "不是 ChatGPT 或 Muse" }
  },
  en: {
    title: "Agent Relay chat authorization", run: "Collaboration", grant: "Authorize this chat",
    revoke: "Revoke this chat", pause: "Pause collaboration", resume: "Resume collaboration",
    stop: "Stop collaboration (revoke all)", authorized: "Authorized", not_authorized: "Not authorized",
    paused: "Paused", waiting: "Waiting for reply", active: "Running", idle: "Idle",
    host_down: "Local component not connected",
    tab_ok: "This tab: a {site} chat, can be authorized", tab_here: "This tab: the authorized chat",
    tab_other: "This tab is not a ChatGPT or Muse chat", tab_bad: "This page cannot be authorized: {why}",
    granted: "Authorized. Authorizing never sends a message by itself.",
    granted_new: "New chat authorized. Agent Relay's first message in it fixes which chat it is.",
    revoked: "Authorization revoked.", stopped: "Collaboration stopped; all authorizations revoked.",
    failed: "Not authorized: {why}",
    note: "Agent Relay only reads from or sends to chats you authorize here. After switching chats, closing the tab or restarting the browser, authorize again. If a human check (e.g. Cloudflare) appears, complete it yourself on the page.",
    lang: "中文",
    why: { not_a_chat_page: "open a specific chat first", chat_identity_unavailable: "open a specific chat first",
           unsupported_site: "not ChatGPT or Muse", page_not_ready_reload_the_tab: "the page is not ready; reload it and retry",
           chat_changed: "the chat just changed; try again", page_did_not_activate: "the page did not answer; reload it and retry",
           no_active_tab: "no active tab found", navigated_away: "not ChatGPT or Muse" }
  }
};
var lang = (chrome.i18n && chrome.i18n.getUILanguage && /^zh/i.test(chrome.i18n.getUILanguage())) ? "zh" : "en";
var current = { tabId: null, status: null, message: null };

function t(key, vars) {
  var s = TEXT[lang][key] || key;
  for (var k in (vars || {})) s = s.replace("{" + k + "}", vars[k]);
  return s;
}
function why(code) { return TEXT[lang].why[code] || code; }
function $(id) { return document.getElementById(id); }

function render() {
  document.querySelectorAll("[data-t]").forEach(function (el) { el.textContent = t(el.getAttribute("data-t")); });
  $("lang").textContent = t("lang");
  var st = current.status;
  if (!st) return;
  ["chatgpt", "muse"].forEach(function (k) {
    var s = st.sites[k];
    var el = $("st-" + k);
    el.textContent = s.authorized ? t("authorized") : t("not_authorized");
    el.className = s.authorized ? "ok" : "no";
  });
  var anyWaiting = st.sites.chatgpt.waiting_for_reply || st.sites.muse.waiting_for_reply;
  var anyAuth = st.sites.chatgpt.authorized || st.sites.muse.authorized;
  var run = st.host !== "connected" ? t("host_down") : st.paused ? t("paused") :
    anyWaiting ? t("waiting") : anyAuth ? t("active") : t("idle");
  $("st-run").textContent = run;
  $("st-run").className = st.paused || st.host !== "connected" ? "warn" : anyAuth ? "ok" : "no";
  var tab = st.tab;
  var canGrant = false, canRevoke = false;
  if (!tab || !tab.site) $("tab").textContent = t("tab_other");
  else if (tab.authorized_here) { $("tab").textContent = t("tab_here"); canRevoke = true; }
  else if (tab.chat_ok) { $("tab").textContent = t("tab_ok", { site: tab.site === "muse" ? "Muse" : "ChatGPT" }); canGrant = true; }
  else $("tab").textContent = t("tab_bad", { why: why(tab.reason) });
  $("grant").disabled = !canGrant;
  $("revoke").disabled = !canRevoke;
  $("pause").textContent = st.paused ? t("resume") : t("pause");
  $("pause").disabled = !anyAuth && !st.paused;
  $("stop").disabled = !anyAuth;
  $("msg").textContent = current.message || "";
}

function ask(req, cb) {
  chrome.runtime.sendMessage(req, function (resp) {
    void chrome.runtime.lastError;
    cb(resp || { ok: false, error: "no_answer" });
  });
}

// The tab the user is looking at: the active tab of the last focused normal
// browser window (the popup itself is never the target).
function activeTab(cb) {
  chrome.windows.getLastFocused({ windowTypes: ["normal"] }, function (win) {
    if (chrome.runtime.lastError || !win) { cb(null); return; }
    chrome.tabs.query({ active: true, windowId: win.id }, function (tabs) {
      cb(tabs && tabs[0] ? tabs[0].id : null);
    });
  });
}

function refresh() {
  activeTab(function (tabId) {
    current.tabId = tabId;
    ask({ type: "ui_status", tab_id: tabId }, function (st) { current.status = st.ok ? st : null; render(); });
  });
}

$("grant").addEventListener("click", function () {
  $("grant").disabled = true;
  ask({ type: "ui_grant", tab_id: current.tabId }, function (r) {
    current.message = r.ok ? (r.pending_new_chat ? t("granted_new") : t("granted")) : t("failed", { why: why(r.error) });
    refresh();
  });
});
$("revoke").addEventListener("click", function () {
  ask({ type: "ui_revoke", tab_id: current.tabId }, function () { current.message = t("revoked"); refresh(); });
});
$("pause").addEventListener("click", function () {
  ask({ type: "ui_pause", paused: !(current.status && current.status.paused) }, function () { current.message = null; refresh(); });
});
$("stop").addEventListener("click", function () {
  ask({ type: "ui_stop" }, function () { current.message = t("stopped"); refresh(); });
});
$("lang").addEventListener("click", function () { lang = lang === "zh" ? "en" : "zh"; render(); });
render();
refresh();
