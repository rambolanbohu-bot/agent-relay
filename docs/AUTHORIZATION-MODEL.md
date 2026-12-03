# 用户授权与聊天隐私模型(RC15 Candidate 4,扩展 1.0.4)

本文说明 Agent Relay 何时可以读取或操作一个聊天页面。适用于 `transport/extension/background.js`、`content.js`、`popup.html/js`、`transport/native_host.py`、`transport/adapter.py`。

## 1. 原则

只有**用户本人**在扩展弹窗里点击"授权当前聊天"的那个聊天,才会被读取或发送。下面这些都**不是**授权:

- 某个站点只开了一个标签页;
- Native Host 或编排器发来的 `tab_id`、`session_id`;
- 内容脚本主动发来的任何消息;
- MCP 诊断(MCP 不是授权来源,普通使用不需要 MCP);
- 页面标题、同站、同标签页、最近活跃的页面。

授权不等于发送:授权本身什么也不发。开始协作是另一个步骤(现有的 Agent Relay 入口)。

## 2. 授权记录(只存在 `chrome.storage.session`)

| 字段 | 含义 |
|---|---|
| `grant_id` | 每次授权随机生成的 128 位标识 |
| `site` | `chatgpt` 或 `muse` |
| `tab_id` | 用户授权时所在的标签页 |
| `document_id` | Chrome 提供的文档标识(页面重新加载或跨文档导航后会变) |
| `chat_key` | 聊天身份,来自 Chrome 报告的标签页 URL(见第 4 节),只在本地使用 |
| `generation` | 代际编号,每次授权、撤销都递增,不会重复使用 |
| `session_id` | 协作会话,第一次带 `session_id` 的命令绑定,之后必须一致 |
| `expires_at` | 12 小时后失效 |
| `active_send` | 本次授权下 Agent Relay 刚发出的那条消息的 nonce |

每个站点最多一个授权。`chrome.storage.session` 只在内存中,浏览器关闭即清空,不写磁盘,不上传。聊天 URL 不写日志,不发给 Native Host。

## 3. 状态机

```
            用户点击"授权当前聊天"(弹窗)
  未授权 ───────────────────────────────▶ 已授权(激活该文档的内容脚本)
    ▲                                       │
    │  撤销 / 停止协作 / 关闭标签页 / 替换标签页 / 导航到别的站点 /
    │  同一标签页切换到别的聊天 / 页面重新加载(新文档) / 过期 /
    │  浏览器重启 / 扩展重新加载 / 恢复时无法核实
    └───────────────────────────────────────┘
  已授权 ──(第一条带 session_id 的命令)──▶ 已授权并绑定协作会话(之后别的 session_id 一律拒绝)
  已授权 ──(弹窗"暂停")──▶ 暂停:拒绝 send 与 read_latest,health 照常
```

**Service Worker 休眠与重启**:授权从 `chrome.storage.session` 读回后,逐个重新核实——标签页仍在、URL 仍是同一个聊天、向原 `document_id` 发 ping 能收到同一个 `grant_id`。任何一项不成立就作废,不猜测。

**浏览器重启、扩展重新加载**:`onStartup` / `onInstalled` 清空全部授权,用户必须重新授权。重新连接 Native Host 不会补发旧消息,也不会恢复旧授权。

## 4. 聊天身份与导航失效

- **ChatGPT**:身份是路径里的会话 ID(`/c/<id>`、`/g/<gpt>/c/<id>`)。新聊天页 `/` 还没有 ID,这时授权记为"待定"。**唯一允许的变化**:在 Agent Relay 已经在这个授权下发出消息之后,该页第一次得到的会话 ID 被采纳;此前用户自己让页面得到 ID,或之后任何再次变化,都会结束授权。
- **Muse**:身份是路径。根路径 `/` 无法识别聊天,拒绝授权。
- 其他页面(例如 ChatGPT 的设置页)拒绝授权。
- 每条命令发送前都用 `chrome.tabs.get` 重新比对 URL;`chrome.tabs.onUpdated` 发现 URL 变化立即核对(SPA 内切换聊天也会触发)。
- 每条发往页面的消息都指定 `frameId: 0` 和授权时的 `documentId`;页面重新加载后 Chrome 会拒绝投递,授权随之结束。

## 5. 双向数据边界

**Host → 扩展**(`background.js`):

1. 只接受 `send`、`read_latest`、`collect_dom`、`health`、`ping`;其他命令 `unknown_command`。
2. `site` 必须是 `chatgpt` 或 `muse`,否则 `unknown_site`(旧代码会默认当作 ChatGPT)。
3. 没有有效授权:`send`/`read_latest`/`collect_dom` 返回 `not_authorized`,不接触任何页面;`health` 只返回连接状态(`authorized:false`),不检查页面 DOM;`ping` 由后台自己回答。
4. Host 给的 `tab_id` 被丢弃,只记一行日志。
5. 发往页面的命令带上 `grant_id` 和 `generation`;内容脚本再核对一次。
6. 页面的回答在转交 Host 前再核对一次授权:授权已撤销时,`read_latest` 的结果被替换成 `authorization_revoked`(不含正文);只有 `read_latest` 的结果可以带正文;`origin` 一律由授权决定,不用页面自报的值。

**页面 → 扩展**(`background.js` 的 `runtime.onMessage`):

- 只接受两类发送者:扩展弹窗(`sender.url` 必须是 `popup.html`)和内容脚本。
- 内容脚本只能发 `doc_hello`(授权时让 Chrome 告诉后台文档 ID)和 `reply_complete`。
- `reply_complete` 必须同时满足:`sender.id` 是本扩展,`sender.origin` 是授权站点,`sender.tab.id`、`sender.frameId === 0`、`sender.documentId` 与授权一致,`grant_id`/`generation` 是当前值,标签页 URL 仍是授权聊天,`nonce` 是本次授权下最近一次 Agent Relay 发送。只转交一次,只含哈希和长度,不含正文。
- 不满足的消息在这里丢弃:不进入启动队列,不进入重连缓存,不改变任何授权。

**内容脚本**(`content.js`):

- 默认休眠:页面加载后不启动观察器、不设定时器、不读取聊天文字、不向后台发消息。
- 只有后台在用户授权后发来 `activate` 才激活。所有页面命令必须带当前 `grant_id` 和 `generation`。
- 激活后也只读取"本次事务"的回复:Agent Relay 在本次激活中发出消息时,记下当时已有的全部助手消息节点(历史),`read_latest` 只返回之后出现的新回复,并注明它回答的是哪条发送(`reply_to_nonce`);没有发送过就返回 `no_relay_transaction`,不读历史。
- 回复完成观察器只在点击发送之后启动,只为这一条发送报告一次。
- 撤销(`deactivate`)立即停止观察器、清除定时器、中止正在进行的发送确认;所有异步步骤(定时器、哈希、轮询)执行前重新核对激活状态。撤销发生在点击之前:不点击,`not_sent`;发生在点击之后:停止读取,结果为 `UNCERTAIN`(或点击前已确认的 `message_sent`),绝不重发。
- 扩展被重新加载后,旧页面里的内容脚本发现自己失联,自动回到休眠。

**Native Host 接收边界**(`native_host.py`):扩展发来的结果必须对应 Host 自己转发过的命令(同一 `nonce`、匹配的类型;`reply_complete` 必须对应一条 `send`)。转发记录从只追加的 `inbox.jsonl` 重建,Host 重启后仍有效。不对应的信封不写入 outbox,只记一行不含内容的审计记录(`unsolicited_envelope_dropped`)。

**编排器**(`adapter.py`):`read_latest` 的结果必须写明 `reply_to_nonce`,且它是账本里本项目已确认送达(`send_success` 或核对为已发送)的一次发送;否则返回 `reply_not_linked_to_transaction`,正文不写入账本。`not_authorized`、`paused_by_user`、`session_mismatch` 等在点击前被拒绝的发送记为确定未发送;点击后被撤销的记为 `UNCERTAIN`。nonce 唯一、message_id 唯一、内容哈希、`send_result` 与 `reply_complete` 分离、UNCERTAIN 不自动重发、审批防重放,都保持不变。

## 6. 权限

`manifest.json` 的权限没有增加:`nativeMessaging`、`tabs`、`storage`;站点只有 `https://chatgpt.com/*`、`https://muse.ai/*`;新增的只有 `action.default_popup`。没有 `<all_urls>`、`cookies`、`history`、`debugger`、`scripting`、`webNavigation`、`activeTab`。扩展 ID 不变(`jeelmedmciafjnfdpnjgbgipplcddhka`)。

**评估过但未采用的更小读取范围**:去掉静态 `content_scripts`,在用户授权时用 `chrome.scripting.executeScript` 注入。这样未授权页面里根本没有 Agent Relay 的代码,但需要新增 `scripting` 权限(安装时无额外提示,站点权限已覆盖)。按本轮要求不擅自增加权限,保留静态注入 + 休眠,作为后续可审查的选项。

## 7. 残余风险

1. **Muse 的聊天身份依赖 URL 路径。** 如果 Muse 在不改变 URL 的情况下切换聊天,扩展无法察觉。缓解:根路径拒绝授权;真机 UAT 需要确认 Muse 的 URL 结构。
2. **ChatGPT 新聊天的采纳窗口。** 在"授权新聊天"之后、Agent Relay 第一次发送之前,如果用户自己在这个页面里开始了另一个新聊天,该聊天会被结束授权;但在 Agent Relay 发送之后、页面得到 ID 之前的极短窗口内,页面如果被用户导航到另一个新建聊天,第一次出现的 ID 会被采纳。缓解:只采纳一次;建议用户先打开已有聊天再授权。
3. **授权后在同一聊天里用户自己发的消息(仅 Muse)。** 只有 Agent Relay 发送之后出现的新回复才会被转交。ChatGPT 上,识别逻辑要求最新的用户消息就是 Agent Relay 确认发出的那条,用户自己又发一条后不会返回任何回复。Muse 上没有这条约束:用户在 Agent Relay 发送之后自己又发一条,`read_latest` 可能返回回答用户那条的回复。缓解:协作期间不要在授权的聊天里手工发消息(用户指南里写明)。
4. **页面 DOM 是不可信数据。** 页面可以伪造看起来像回复的节点,但只能出现在用户已授权的聊天里。
5. **12 小时有效期**是固定值,不能在界面里调整。
6. **真实 Chrome 中 Service Worker 重启、扩展重新加载**只在模拟环境中测试(Puppeteer 附加调试器时无法可靠强制),真实浏览器重启已测试。
