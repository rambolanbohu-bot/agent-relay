# W3 阻塞:Chrome DevTools MCP 会话生命周期根因与修复

状态:修复在分支 `kiro/fix-devtools-session`(与执行器 P0 修复分支 `kiro/fix-executor-p0` 隔离)。发布保持 **HOLD**。
未改动:Chrome 扩展、Native Host、浏览器传输、候选 ZIP、`main`。诊断证据仍为 `authority: none`。

## 1. Codex 报告的现象

- 专用 Chrome 配置被另一个 Chrome 占用时,MCP 检测不到扩展;关掉那个 Chrome 后恢复。
- 把 ChatGPT、Muse 设为启动页后,MCP 仍只看到一个 Chrome 内部页。
- Service Worker 为 `not_listed`,W3 FAIL,W4 及其后续任务 BLOCKED。

## 2. 根因(每条都有代码或实测证据)

实测环境:云端 Linux、真实 Chrome for Testing 151.0.7922.10、`chrome-devtools-mcp@1.15.0`、本地测试网页、无真实账号。原始数据见 `results/w3-lifecycle-cloud-20261203.json`,复现脚本见 `results/repro/`。**这些不是 Windows 证据。**

| # | 问题 | 结论 | 证据 |
|---|---|---|---|
| R1 | MCP 是否使用指定专用配置 | 是。`--userDataDir=<专用目录>` 原样传给 Puppeteer `launch({userDataDir})`。另一个 Chrome 占用同一目录时,上游报 "The browser is already running for …",旧代码把它归为 `unparseable` | 上游 `BrowserManager.js #launch`;实测 `second_mcp_same_profile.reason=profile_in_use`(修复后) |
| R2 | 每次诊断是否新建 Chrome | **是**。`devtools_diagnose.py` 一次运行 = 一个 MCP 进程 = 一个新 Chrome,结束时上游正常关闭它(`exit_type=Normal`)。W3 的"刷新页面再重试"每次都换了一个新浏览器 | 实测:3 轮各自不同的 Chrome PID;`StdioClient.close` 关闭 stdin 后上游执行 `browserManager.close()` |
| R3 | 默认参数是否强制打开内部空白页 | **是,属上游行为**。Puppeteer 在所有参数都以 `-` 开头时追加 `about:blank`,Chrome 命令行 URL 会覆盖"启动时打开特定网页"设置 | Puppeteer 源码 `t.every(p=>p.startsWith("-"))&&l.push("about:blank")`;实测设定 2 个启动页后只出现 1 个 `browser_internal` 页 |
| R4 | 启动页设置是否被覆盖 | 是,原因同 R3。"继续浏览上次打开的网页"时旧标签会恢复,但每次启动都多出一个被选中的 `about:blank` | 实测第 2、3 次启动页面列表 |
| R5 | 是否启动后立即采样 | **是,这是 `not_listed` 的直接原因**。`DevToolsSession.start()` 只握手不启动浏览器,`collect()` 的第一次 `list_pages` 才启动 Chrome,并且只采样这一次,没有等待 | 旧代码在新配置上 4/4 次 `not_listed`;修复后 4/4 次 `pass`,Worker 约 1.9 秒出现 |
| R6 | Worker 是未启动、休眠、失败还是没被枚举 | 单次采样无法区分。在持久会话中 Worker 120 秒内一直为 `active`。扩展只在 `onStartup`/`onInstalled`/`onMessage`/原生端口事件时唤醒 Worker,`content.js` 只在一条回复完成时才发消息,所以**刷新聊天页不会唤醒 Worker**(原任务书写错了) | `background.js` 第 322–323 行;`content.js` 第 798 行;实测 `idle_trace_10s` 12 次 `active` |
| R7 | `list_pages` 返回结构与解析器是否一致 | **不一致,这是第二个缺陷**。有标题的页面格式是 `id: 标题 (url)`,旧正则只接受 `id: url`。只要打开一个真实网页,整个快照就是 `unparseable`,Worker 检查也随之 `unparseable`。云端旧测试的测试页没有 `<title>`,所以没测出来 | 上游 `McpResponse.formatPage`;实测旧代码 `old_titled_tabs = unparseable/unparseable` |
| R8 | MCP 关闭时是否关闭浏览器并丢失标签页 | 关闭的是 MCP 自己启动的那个 Chrome,不影响其他浏览器;MCP 被强杀时 Chrome 也随管道关闭退出,不留孤儿。在 MCP 启动的浏览器里登录/打开的标签页,会随浏览器关闭一起消失(是否恢复取决于配置里的启动设置) | 实测 `after_close.unrelated_browser_still_running=true`、`mcp_killed.browser_after_5s=0` |
| R9 | W6、W11、W12、W14 是否受影响 | **是**,见第 5 节 | 代码:`w6-run`、`soak`、`diagnose` 各自启动独立 Chrome |

另外发现(未修改,需另行决定):扩展 `background.js` 的 `connectHost()` 在 `connectNative()` 同步返回后立即把 `reconnects` 置 0,而断开是异步的,所以 `MAX_RECONNECTS=5` 从不生效。Native Host 未注册时扩展每约 1 秒重连一次,不会停止(实测 `final_reconnect_attempts=124`)。它不是 W3 失败的原因,修复需要改扩展并重新打包候选,本次不处理,列入候选 2 待决定项。

上游限制与 Agent Relay 缺陷的划分:R3/R4(`about:blank` 覆盖启动页)、R1 的独占配置、R8 的关闭行为都是上游设计。R2/R5 的单次采样、R7 的解析器、`profile_in_use` 被报成 `unparseable`、任务书里错误的唤醒步骤,是 Agent Relay 自己的缺陷。

## 3. 修复(最小改动,只在诊断层与验收工具)

- `devtools_diagnostics.py`
  - 页面行解析接受上游全部格式(`id: url`、`id: 标题 (url)`,以及 `[selected]`、`isolatedContext=`、`webauthn=` 标签),也解析 `## Extension Pages`。标题从不返回;未知格式仍拒绝。
  - `list_pages` 的工具错误归为固定原因:`profile_in_use`、`browser_launch_failed`、`browser_not_found`、`browser_tool_error`,不再报 `unparseable`,也不复制上游文本(其中含配置路径)。
  - `check_pages` 增加 `page_kinds`(`browser_internal` / `web_page` / `extension_page`)、`service_workers`(own/other)和 `only_internal_pages`,分别统计内部页、真实网页、扩展页和 Service Worker。
  - 新增 `observe_service_worker()`:有界等待,窗口上限 120 秒,轮询间隔至少 0.25 秒,输出 `active / listed_unresponsive / suspended / not_observed / unavailable` 之一。`suspended` 只在**同一个浏览器**里先列出、后消失时出现,MCP 换新浏览器后归零。遇到 `profile_in_use` 立即停止,不重试。
  - `collect(settle_seconds=N)` 先做有界等待再检查。`not_listed` 仍是 `not_listed`,永不变成 `pass`。
- `devtools_session.py`:`--chromeArg` 的值必须是开关(以 `--` 开头)。启动 URL 等于导航,一律拒绝。
- `devtools_diagnose.py`:新增 `--settle-seconds`,默认 0,保持原行为。
- `w_harness.py`
  - `diagnose` 默认 `--settle-seconds 30`。
  - 新增 `session`:一个 MCP 会话对应一个由 MCP 启动并管理的 Chrome。操作者在这个窗口里登录测试账号、打开标签页。命令为白名单:`w3`、`w4 <期望>`、`w5`、`pages`、`soak`、`w6`、`status`、`quit`。命令来自 stdin,或来自 `--control-file` 里会话启动后才追加的行。会话时长默认 180 分钟,上限 300 分钟;W3 最多 3 次;结束时只关闭本会话启动的 Chrome。
  - W3/W4/W5 的判定函数 `evaluate_diagnosis` **没有修改**。

没有放开 `autoConnect`、`browserUrl`、`wsEndpoint`,也没有放开任意配置目录。不连接已有浏览器:本方案不需要,所以不提出。

## 4. 回归测试

- `test_devtools_lifecycle.py`(模拟 MCP,用实测的原始行作样本,共 17 项):标题页解析、标题不进证据、未知格式拒绝、`profile_in_use` 及路径不外泄、启动崩溃分类、迟到的 Worker、有界窗口与上限、`suspended`、换浏览器后清零、`listed_unresponsive`、旧缺陷复现(单次采样 `not_listed`)、`not_listed` 永不变 `pass`、启动 URL 被拒。
- `test_w_harness.py` 的 `PersistentSessionTests`(8 项):所有命令只用一个浏览器且只关闭一次、W3 最多 3 次且不重启 Chrome、唤醒提示为正确路径、配置占用时停止且不重试、未知命令被拒、会话有时长上限、控制文件不重放旧命令、新 Worker 状态下 W3 仍 FAIL、模拟证据永远不是 PASS。
- `test_real_cloud_chrome.py` 的 `RealLifecycle`(选择加入,真实 Chrome):新配置加有界等待得到 `active`;打开带标题的页面后 `pass`;第二个会话报 `profile_in_use`;标签页保留。
- 变异检查:分别撤销 8 处修复(标题解析、有界等待、错误分类、`not_listed` 当成 `pass`、窗口上限、W3 次数上限、会话关闭、启动 URL 拒绝),每一处都使测试失败。

## 5. 对 W6–W14 的影响

| 任务 | 旧流程的问题 | 改为 |
|---|---|---|
| W5 | 每次 `diagnose` 都新开浏览器,只有 `about:blank`。聊天页打开时快照为 `unparseable` | 在会话窗口打开并登录 chatgpt.com 和 muse.ai,然后输入 `w5` |
| W6 | `w6-run` 自己启动 Chrome。另一个测试 Chrome 打开时报 `profile_in_use`;旧解析器遇到聊天页会判为漏样 | 会话中用 `w6 chatgpt 10 <samples>`(需要 `--skill-root $Cand`) |
| W11 | "每轮前后 `diagnose --task W5`":接力用的浏览器占着配置,诊断启动失败。若接力本身就在 MCP 启动的浏览器里跑,`diagnose` 结束时会关掉它,接力中断 | 接力和诊断用同一个会话浏览器;每轮前后输入 `w5` |
| W12 | `soak` 自己启动 Chrome,与 W14 抢同一配置;旧解析器在有聊天页时每轮都判为非 ok,W12 必然 FAIL | 会话中输入 `soak 2 60`,W14 驱动脚本并行跑在同一浏览器 |
| W14 | 与 W12 同时进行,问题同上 | 同上;会话 `--max-minutes 300` 足够覆盖 W12 和 W14 并行 |

注意:MCP 启动的 Chrome 带有 Puppeteer 默认参数(例如 `--enable-automation`、`--disable-sync`)。少数登录方式(例如 Google 账号登录)可能拒绝自动化浏览器;测试账号应使用站点自己的邮箱登录。这一点只能在 Windows 上确认。

## 6. W3/W4 恢复步骤(Codex 可直接执行)

```powershell
# 0) 只关闭使用测试配置 "$Root\profile" 的 Chrome 窗口(不要关闭自己的浏览器)
Set-Location "$Root\repo"
git fetch origin
git checkout --detach <本分支提交 SHA>        # 干净检出;W0 会记录 SHA 与 git_dirty
py -3 experimental\windows-handoff\w_harness.py --root $Root env          # W0 重跑
# W1、W2 按任务书重跑(诊断层代码变了,旧结果不再对应当前 SHA)

# 1) 会话 S1:W3 + W4a(Native Host 尚未注册)
New-Item -ItemType File -Force "$Root\s1.txt" | Out-Null
py -3 experimental\windows-handoff\w_harness.py --root $Root session --node $Node --entry $Entry --profile "$Root\profile" --headed --control-file "$Root\s1.txt"
#   等待输出 {"session": "ready", ...},然后在另一个 PowerShell 窗口:
Add-Content "$Root\s1.txt" "pages"      # 查看页面种类与 Worker 数量(只有计数)
Add-Content "$Root\s1.txt" "w3"
#   若 W3 为 FAIL 且 next 提示唤醒:在 S1 窗口打开 chrome://extensions,重新加载 "Agent Relay Browser Adapter",再输入 w3(最多 3 次)
Add-Content "$Root\s1.txt" "w4 native_host_not_registered"
Add-Content "$Root\s1.txt" "quit"       # S1 只关闭它自己启动的 Chrome

# 2) 注册 Native Host(候选,连接名 com.agentrelay.host.rc15),然后做身份核对(ident)
Set-Location $Src; py -3 install.py --dest $Cand --host-name com.agentrelay.host.rc15; Set-Location "$Root\repo"

# 3) 会话 S2(新浏览器,控制台日志从零开始):W4b,然后 W5 及后续任务
New-Item -ItemType File -Force "$Root\s2.txt" | Out-Null
py -3 experimental\windows-handoff\w_harness.py --root $Root session --node $Node --entry $Entry --profile "$Root\profile" --headed --skill-root $Cand --max-minutes 300 --control-file "$Root\s2.txt"
Add-Content "$Root\s2.txt" "w4 native_host_connected"
#   在 S2 窗口打开并登录测试账号的 chatgpt.com 与 muse.ai(各一个标签页),然后:
Add-Content "$Root\s2.txt" "w5"
```

W4b 必须放在新会话 S2 中做。同一会话里,Native Host 未注册时期的重连日志会留在控制台,4b 的"重连 ≤ 1"会被历史记录拖累。新浏览器保持了原来的判定口径,标准没有改动。

结果仍写在 `$Root\evidence\<日期>\W<n>\result.json`,每次尝试单独保存一份证据文件。`not_listed` 依然是 FAIL;3 次后照实记录,不要循环重试。

## 7. 复现

```bash
export RC15_REAL_NODE=$(which node) RC15_REAL_CHROME=/path/to/chrome \
       RC15_REAL_ENTRY=<chrome-devtools-mcp@1.15.0 的 bin 入口> OLD_CODE_DIR=<旧版 devtools_*.py 导出目录>
python3 experimental/rc15-devtools/results/repro/w3_lifecycle_repro.py
```
