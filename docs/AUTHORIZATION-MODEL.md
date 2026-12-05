# 用户授权与聊天隐私模型(RC15 Candidate 8,扩展 1.0.8)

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
| `request_id` | Candidate 5:产生这个授权的授权请求 |
| `state` | `armed`(页面已收到 activate,尚未提交)/ `committing` / `active`;只有 `active` 有效 |

每个站点最多一个授权。`chrome.storage.session` 只在内存中,浏览器关闭即清空,不写磁盘,不上传。聊天 URL 不写日志,不发给 Native Host。

## 3. 状态机

### 3.1 授权请求的生命周期(Candidate 5,P0-A)

Candidate 4 的问题:用户点"授权"后、页面回执到达前按下"停止"或"撤销",迟到的回执仍会写入授权(4/4 复现)。Candidate 5 把每次点击变成一个**授权请求**:

```
UNAUTHORIZED ──点击授权──▶ PENDING(等页面报告文档 ID)
PENDING ──doc_hello──▶ ARMED(发 activate;页面只"待命",不读任何东西)
ARMED ──activate 回执 + 重新核对标签页 URL──▶ COMMITTING(写入授权记录,发 commit)
COMMITTING ──commit 回执──▶ ACTIVE(弹窗显示"已授权")
任一阶段 ──停止 / 撤销 / 更新的请求 / 标签页关闭或替换 / 聊天变化 / 10 秒期限 / 页面拒绝──▶ CANCELLED
ACTIVE ──撤销 / 停止 / 导航 / 过期 / 重启 …──▶ REVOKED / EXPIRED
```

- 每个请求有随机 `request_id`、两个纪元(`authEpoch`:停止和生命周期重置递增;`siteEpoch[site]`:用户撤销该站点时递增)和 10 秒期限。
- **每个异步回调**(doc_hello、activate 回执、`chrome.tabs.get`、commit 回执)执行前都调用 `requestLive(req)`:请求未结束、仍是该站点的当前请求、两个纪元未变、未过期。不成立就取消,绝不写入授权。
- 取消时:回复弹窗 `authorization_cancelled`(附原因),**绝不显示成功**;向页面发 `deactivate`;删除尚未提交的授权记录;删除等待中的 doc_hello。
- 页面端:`activate` 只让内容脚本"待命"(armed),不读、不观察、不哈希;5 秒内收不到 `commit` 自动回到休眠。内容脚本记住被结束的 `grant_id`(dead grants):迟到的 `activate`/`commit` 一律拒绝,已取消的授权不会复活。
- 等待页面就绪的命令(`dispatchBoundTab` 的轮询)每次轮询都核对授权仍是同一个、仍有效;停止或撤销后返回 `authorization_cancelled`,页面收不到命令。
- 旧请求的迟到回调不会影响新的有效授权(按对象身份和 `grant_id` 比较,`deactivate` 只结束同一 `grant_id`)。

### 3.2 授权的状态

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

- **ChatGPT**:身份是路径里的会话 ID(`/c/<id>`、`/g/<gpt>/c/<id>`)。**Candidate 5:新聊天页 `/` 不能授权**(`new_chat_not_authorizable`)。Candidate 4 的"采纳第一个会话 ID"窗口无法证明安全,已删除;用户先在新聊天里自己发一条消息,地址栏出现会话 ID 后再授权。任何身份变化都结束授权。
- **Muse**:身份是路径,且最后一段必须像 ID(字母/数字/`-`/`_`,至少 6 个字符,至少一个数字)。根路径和 `/settings` 这类通用页面拒绝授权(`chat_identity_unavailable`)。**这是启发式**:没有证据表明 Muse 不会在同一路径下显示另一个聊天,见第 7 节和 UAT-06。
- 其他页面(例如 ChatGPT 的设置页)拒绝授权。
- 每条命令发送前都用 `chrome.tabs.get` 重新比对 URL;`chrome.tabs.onUpdated` 发现 URL 变化立即核对(SPA 内切换聊天也会触发)。
- 每条发往页面的消息都指定 `frameId: 0` 和授权时的 `documentId`;页面重新加载后 Chrome 会拒绝投递,授权随之结束。

### 4.1 实时聊天身份(Candidate 5,P0-B)

Candidate 4 的问题:单页应用切换聊天时,`history.pushState` 立刻改变页面地址,但后台的 `onUpdated` 事件稍后才处理;这段时间里转发的读取会读到新聊天(两个站点都复现)。Candidate 5 不再依赖导航事件,三层各自成立:

1. **内容脚本(第一层)**:`activate` 带 `chat_key` 和 `expires_at`。`liveChatKey()` 用与后台相同的规则从页面**当前** `location` 计算身份。`stillActive()` 在每个接触页面的步骤前检查:是否同一个已提交的激活、身份是否仍等于 `chat_key`、是否过期——找文本、哈希、启动观察器、读取、输入、点击、延迟读取、MutationObserver 回调、Promise 回调、哈希完成、向后台发消息之前都会检查。不一致就立即结束激活(fail closed),切回原聊天也不会恢复。
2. **后台(第二层)**:派发前用 `chrome.tabs.get` 核对当前 URL;等待就绪时每次轮询核对;**收到页面结果后、转交 Host 之前再核对一次**授权、代际和当前 URL。不一致:`read_latest` 结果替换成 `chat_identity_changed`(不含正文),授权结束;结果不进入发送队列、任何缓存或 Native Host。带正文的信封在 Host 连接建立前不排队。
3. **身份不确定就拒绝(第三层)**:ChatGPT 只授权已有会话 ID 的聊天;Muse 只授权带 ID 样路径段的页面,不读取其他私人聊天来推断身份。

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

**Native Host 接收边界**(`native_host.py`,Candidate 5 重写,P0-C):

Candidate 4 的问题:转发记录从 `inbox.jsonl` 重建,Host 重启后历史结果仍被接受;同一个读取结果可以写入两次。另外 `_poll_inbox()` 整批处理后才保存偏移,崩溃会让已转发的命令再次派发(Candidate 4 上用故障注入复现:C09,两条 send 在重启后都被重新派发)。

请求状态机(每个 nonce):

```
未派发 ──(send:先写 dispatch.jsonl;所有命令:fsync 偏移)──▶ 派发意图已持久化
       ──写入 stdout──▶ 已派发、等待结果 ──结果到达(锁内标记已消费,再写 outbox)──▶ 已消费
已派发 ──用户撤销/暂停该站点──▶ 取消(之后只接受不含正文的结果;send 的 send_result 仍接受)
已派发 ──超过结果期限(读取 120 秒,send 30 分钟)──▶ 过期
偏移不可读 / 日志不可读时积压中的 send ──▶ UNCERTAIN(dispatch_state_unknown,不派发)
```

- **只接受本进程派发过的请求的结果**:内存请求表 + 每进程随机 `generation`。重启后的 Host 请求表为空,旧进程的请求都是终态;`inbox.jsonl`/`outbox.jsonl` 只做审计,不能让结果被接受。
- **消费次数**:`send` 一个 `send_result` 加一个 `reply_complete`(两个独立事件,互不阻塞);`send_result` 为 `not_sent` 时不再接受 `reply_complete`;其他命令各一个结果(`read_result` 与 `read_latest_result` 共用一个名额)。
- 结果的 `session_id` 必须与命令一致。
- 消费在锁内先标记、再写 outbox:崩溃最多丢一条结果(适配器得到 UNCERTAIN),不会写两次;不依赖事后删除重复。
- **派发前持久化**:send 先写无内容的 `dispatch.jsonl`(nonce、类型、generation),再 fsync 偏移文件,最后才转发。崩溃只会让一条命令"没发出"(适配器超时,UNCERTAIN,不自动重发),不会派发两次。日志里已有的 send nonce 再出现一律拒绝(`duplicate_send_nonce`)。
- 命令带适配器写入的 `issued_at`,超过 30 秒(或时钟超前 5 秒)拒绝为 `command_expired`(确定未发送);页面命令缺少 `issued_at` 拒绝为 `missing_issued_at`。积压的旧命令永远不会在之后被回放。
- 偏移文件不可读或越界、而 inbox 已有内容:启动时已有的行视为积压,其中 send 拒绝为 `dispatch_state_unknown`(适配器记 UNCERTAIN),不派发;日志不可读时所有 send 同样处理。
- 只处理以换行结束的完整 inbox 行;半行等写完再处理。
- 拒绝记录只有原因码(`unsolicited_envelope_dropped` + `reason` + `envelope_type`),不含内容,不带 `nonce` 字段(适配器按 nonce 匹配结果);`bad_inbox_json` 只记行号,不再回显内容。
- Host 恢复不会恢复授权,不会自动重发,不清空 inbox。

**编排器**(`adapter.py`):`read_latest` 的结果必须写明 `reply_to_nonce`,且它是账本里本项目已确认送达(`send_success` 或核对为已发送)的一次发送;否则返回 `reply_not_linked_to_transaction`,正文不写入账本。`not_authorized`、`paused_by_user`、`session_mismatch`、`authorization_cancelled`、`chat_identity_changed`、`command_expired`、`missing_issued_at` 等在点击前被拒绝的发送记为确定未发送;`dispatch_state_unknown` 和点击后被撤销的记为 `UNCERTAIN`。每条命令写入 `issued_at`。nonce 唯一、message_id 唯一、内容哈希、`send_result` 与 `reply_complete` 分离、UNCERTAIN 不自动重发、审批防重放,都保持不变。

## 6. 权限

`manifest.json` 的权限没有增加:`nativeMessaging`、`tabs`、`storage`;站点只有 `https://chatgpt.com/*`、`https://muse.ai/*`;新增的只有 `action.default_popup`。没有 `<all_urls>`、`cookies`、`history`、`debugger`、`scripting`、`webNavigation`、`activeTab`。扩展 ID 不变(`jeelmedmciafjnfdpnjgbgipplcddhka`)。

**评估过但未采用的更小读取范围**:去掉静态 `content_scripts`,在用户授权时用 `chrome.scripting.executeScript` 注入。这样未授权页面里根本没有 Agent Relay 的代码,但需要新增 `scripting` 权限(安装时无额外提示,站点权限已覆盖)。按本轮要求不擅自增加权限,保留静态注入 + 休眠,作为后续可审查的选项。

## 7. 残余风险

1. **Muse 的聊天身份依赖 URL 路径(启发式)。** 如果 Muse 在不改变 URL 的情况下切换聊天,扩展无法察觉。缓解:只授权带 ID 样路径段的页面;UAT-06 由真人在真实 Muse 上验证;**如果发现同一 URL 能显示另一个聊天,Muse 必须保持停用**,不得放行。
2. **ChatGPT 新聊天不能授权(Candidate 5)。** 采纳窗口已删除。代价:用户要先自己在新聊天里发第一条消息。
3. **授权后在同一聊天里用户自己发的消息(仅 Muse)。** 只有 Agent Relay 发送之后出现的新回复才会被转交。ChatGPT 上,识别逻辑要求最新的用户消息就是 Agent Relay 确认发出的那条,用户自己又发一条后不会返回任何回复。Muse 上没有这条约束:用户在 Agent Relay 发送之后自己又发一条,`read_latest` 可能返回回答用户那条的回复。缓解:协作期间不要在授权的聊天里手工发消息(用户指南里写明)。
4. **页面 DOM 是不可信数据。** 页面可以伪造看起来像回复的节点,但只能出现在用户已授权的聊天里。
5. **12 小时有效期**是固定值,不能在界面里调整。
6. **真实 Chrome 中的覆盖(Candidate 5)**:真实 Service Worker 停止已测试(从弹窗页面用 CDP `ServiceWorker.stopAllWorkers`,不附加调试器到 worker;Host 进程随之重启,核实过的授权被恢复)。真实 Native Host 进程被杀死并由扩展重启已测试。**扩展重新加载在真实 Chrome 中仍无法验证**:Puppeteer 通过管道安装的测试扩展在 `chrome.runtime.reload()` 后页面被阻止(`ERR_BLOCKED_BY_CLIENT`),Host 不再启动;观察到的行为是之后的 send 从未派发、页面没有收到任何文字,但"重新加载后授权被清空"只在模拟环境中验证。
7. **Host 重启时正在进行的 send 一律 UNCERTAIN。** 旧进程派发的 send,其迟到的 `send_result` 到达新进程时被拒绝(`no_forwarded_command`),适配器记 UNCERTAIN,需要人工核对,不自动重发。这是有意的取舍:无法证明的结果不接受。
8. **时钟。** `issued_at` 依赖本机时钟;时钟跳变超过 30 秒会让命令被拒绝(安全方向),不会导致重放。

## 8. Candidate 6 补充(Candidate 5 定向复核的五类缺陷)

**A 授权请求从点击开始就存在。** 弹窗点击时先确认当前标签页仍是它显示的聊天,再把这个聊天的 URL(Chrome 报告的,`expected_url`)随请求发出;没有目标身份的请求被拒绝(`target_chat_missing`)。后台在第一次异步调用(`chrome.tabs.get`)**之前**登记请求:序号、当时的 `authEpoch` 与各站点 `siteEpoch`、唯一的期限(10 秒,所有阶段共用,不会因进入下一阶段而延长)。停止、撤销、标签页关闭/替换/任何导航(包括切走再切回同一聊天)都会取消它;回调只用登记时的纪元判断,不重新读取;同站更新的点击使旧请求作废;提交时如果当前授权来自更新的请求就放弃。

**B 一个 state 目录只有一个 Native Host。** `native_host.py` 在读取 offset、日志和恢复状态之前取得 `state_dir/host.lock` 的操作系统锁(`orchestrator/locking.py` 的 `FileLock`:POSIX `flock`,Windows `msvcrt.locking`;进程退出或崩溃时由系统释放;锁文件从不删除),持有到进程结束。第二个 Host 最多等待 10 秒(覆盖浏览器重连时旧进程正在退出的情况),仍拿不到就写一条不含内容的 `host_busy` 并退出,不派发任何消息。因此**一个 Agent Relay 安装同一时间只支持一个 Chrome 配置**连接(客户仍使用自己平常的 Chrome 配置,不需要新建专用 Chrome)。

**C 派发历史一旦不可信就永久隔离。** 日志每条记录必须完整(`journal_created`;`dispatch_intent` 含 `nonce`、`type`、`line`)。以下任一情况视为失去可信度:无法解析或缺字段的记录、截断的尾行、日志丢失(日志在每次启动时创建,inbox 非空而日志不存在即为丢失)、偏移落后于日志记录的行号、隔离文件本身不可读。发现后**先**原子写入 `dispatch.quarantine.json`(记录当时的行数与时间,与已有隔离合并,只增不减),**再**修复(截断尾行、创建日志)。隔离永不自动解除:之前的 inbox 行、之前签发的 send 一律 `dispatch_state_unknown`(UNCERTAIN),不派发、不自动重发。对 send **先查历史再查过期**:日志里已有的 nonce 一律 `duplicate_send_nonce`,不带 nonce 字段,不会覆盖该次发送的真实结果。

**D 正文只属于当前事务。** Host:带正文的结果(`content`、`found:true`、`reply_complete`)必须带与命令完全相同的 `session_id`;不含正文的错误回执可以不带。适配器:`reply_to_nonce` 必须是本项目**本站点**最近一次发送(send_intent 记录站点),且已确认送达;页面来源必须是该站点;同一事务的最终(非流式)回复只消费一次,再次读到返回 `found:false`(`reply_already_consumed`)。正常的 ChatGPT ↔ Muse 交替不受影响。Native Host 不是授权来源。

**E 暂停按纪元生效。** 每次暂停、继续都开始一个新的暂停纪元(持久化,只增不减);命令带派发时的纪元。后台在等待页面就绪时和转交读取结果前,纪元不同或已暂停就以 `paused_by_user` 结束、不带正文;页面收到带纪元的暂停通知(只接受更高的纪元,迟到的旧通知被忽略),按钮等待、点击前、读取轮询、哈希回调都检查"已暂停或纪元已变"。暂停前开始的任务在继续后也永久无效;继续只允许新任务。已点击的发送照实报告结果(不明则 UNCERTAIN),不自动重发。暂停期间重新授权的页面以暂停状态开始。弹窗的暂停回复带 `pages_confirmed`:页面未在 2 秒内确认时如实显示。

## 9. Candidate 7 补充(Candidate 6 独立审计)

**最终回复只消费一次,并发时也一样。** Candidate 6 在读取账本判断"是否已消费"时没有加锁,之后才另行写入消费记录,并发的多个 `read_latest` 会同时拿到同一条最终回复(审计复现;本仓库测试中 4 个进程 4 个都拿到)。Candidate 7 用账本的事务锁(`discussion.jsonl.tx.lock`,跨进程,与账本自身的写锁分开)把"检查 → 写入消费记录"变成一步;`send()` 写入新的 `send_intent` 时也持有同一把锁,所以回复不会在它所属的发送已经不是最新事务之后才被消费。消费记录在返回正文**之前**持久写入;写入失败(`consumption_record_failed`)或拿不到锁(`transaction_lock_timeout`)都不返回正文;发送拿不到锁时什么都不记录、不派发(`not_sent`)。在消费之后、下一次发送之前崩溃:重启后读取返回 `reply_already_consumed`,不推进、不重发(这条回复只能由操作员按协调器提示手工记录)。`file_log.py verify` 报告同一项目同一发送的重复最终消费(`duplicate_final_consumption`)。流式读取不算消费;项目、站点相互隔离;ChatGPT ↔ Muse 交替不受影响。

**协调器(`orchestrator/run.py advance`)。** 消息记录里的事务编号写作 `send_nonce`(发送)和 `read_nonce`(读取),账本 nonce 唯一的规则不变(Candidate 6 及更早版本在 Native Host 模式下 `advance` 会因重复 nonce 抛出异常)。流式(未完成)回复不推进协作,只返回 `waiting_for_reply`(`reply_streaming`)。"已记录"按事务判断(收到的消息记录 `reply_to_nonce`,即它回答的那次发送),不按内容哈希:两次不同的发送得到相同文字的回复是两轮。最终回复已被持久消费但没有对应的收到消息(两步之间崩溃)时,`advance` 把项目设为 PAUSED、输出 `manual_recovery_required`(含发送 nonce、读取 nonce、账本序号)并以 1 退出,不重放回复、不重发;操作员核对后用 `file_log.py append` 记录这条回复,再 `resume`。

## 10. Candidate 8 补充:项目级恢复门(Candidate 7 独立复核)

**一个协作项目(用 `run.py create` 创建的项目)只要有未恢复的记录,就不能前进。** 未恢复的记录有两类:最终回复已被持久消费(`adapter_op` 的 `final:<发送 nonce>`)但没有对应的收到消息;发送已确认(`send_success` 或 `send_reconciled` 为 sent)但没有对应的发出消息。检查覆盖项目的**全部**消费与发送,两个站点都算,不只看最近一次事务;状态来自账本,进程重启后仍然有效。Candidate 7 只检查所选站点的最近一次事务,而且 `--reply-file` 发送、读取另一站点和 `resume` 都绕过了它(已在 Candidate 7 原包上动态复现)。

**只有一个检查函数**(`file_log.recovery_blockers`),在这些位置调用:`run.py advance` 开始时(发送、读取、对账、状态变更之前)、`run.py resume`(对账之后)、`Adapter.send` 与 `Adapter.read_latest`(派发任何命令之前一次,再在账本事务锁内、写 `send_intent` 或消费记录之前一次)。被拒绝时:不写 `send_intent`、不派发命令(包括 Muse 的预检)、不增加轮次、不消费回复;`run.py` 把项目设为 PAUSED,输出 `manual_recovery_required` 和不含正文的引用(nonce、message_id、账本序号)。原始消费记录不修改;不重放回复,不自动重发。没有项目记录的适配器调用(独立诊断,例如 W15 的 `P-W15`)不受影响;其他项目不受影响。

**恢复由操作员显式完成。** 用 `file_log.py append` 为每一项追加且只追加一条消息:收到消息须与消费记录的 `project_id`、`read_nonce`、`reply_to_nonce`、`origin` 一致,内容哈希(重新计算)等于被消费的内容;发出消息须带该发送的 `message_id` 或 `send_nonce`,内容哈希等于该发送的哈希。恢复用 `run.py recover --project-id <P> --ledger-seq <N>`(已确认发送另加 `--content-file`,其哈希必须等于发送记录的哈希):项目、方向、发送者、来源、nonce、message_id、内容与轮次全部由账本推出,在项目锁内校验并写入;拒绝时只写不含正文的 `recovery_rejected` 审计事件,不写消息;两个同时的恢复只产生一条消息。没有记录内容哈希的旧发送无法核实,`recover` 拒绝,手工记录也不能解除(`unverifiable_confirmed_send`);`send_nonce` 与 `message_id` 指向不同发送的记录两者都不能解除(`conflicting_references`)。多项未恢复时必须按发生的顺序恢复:最终回复被消费或发送被确认在账本中的顺序(不是发送意图的顺序,也不是操作员的顺序);`manual_recovery_required` 按这个顺序列出。前面一项未恢复时,`recover` 拒绝恢复后面的项(`out_of_order`,并指明应先恢复哪一项),手工追加的后面一项的记录也不计入。账本序号不能确定顺序时(缺失或不严格递增),任何一项都不能恢复(`recovery_order_unknown`),项目保持暂停。手工追加的恢复消息同样要通过校验:发送者必须与来源相符(收到)或为 muse(发出),`turn_number` 必须是有效对话的下一轮(`status` 显示的当前轮次 + 1)。项目、事务、内容、来源或轮次不对,字段缺失,记录自身保存的哈希与内容不符,或同一项的第二条记录,都不能解除:这些记录作为历史留在只追加的账本里,但**不属于有效对话**,不计入轮次(`resume` 在 `rejected_recovery_records` 里列出,不含正文)。被消费记录本身的哈希或长度与内容不符时,这一项永远不能这样恢复(`consumption_integrity_failed`)。有效对话与恢复门来自对账本的同一次按顺序回放(`file_log.project_view`)。然后 `resume`。

**锁的顺序:** 项目锁(`discussion.jsonl.project-<哈希>.lock`,`run.py` 在一次 advance 或 resume 的全过程持有)→ 账本事务锁(`discussion.jsonl.tx.lock`,适配器)→ 账本写锁(`file_log`)。从不在持有内层锁时取外层锁,同一把锁不嵌套获取。项目锁让同一项目的两个协调器依次执行,所以正在记录回复的读取者不会让另一个协调器误判为崩溃而暂停项目;另一个协调器最多等 10 秒,拿不到就返回 `project_busy`,什么都不做。
