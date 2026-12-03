# 给 Codex 的任务:Agent Relay RC15 Windows 真机验收(独立完整任务书)

你是在用户 Windows 电脑上执行验收的 Agent。你不需要研究整个项目:本文件包含全部背景、顺序、命令、判定标准、恢复方法和证据规则。**不要修改任何源码。** 只执行、记录、报告。发布状态始终是 **HOLD**;你无权批准发布,也不得把任何 GitHub Actions 结果当作本机验收。

## 0. 你要核对的身份信息(不一致就停止并报告)

| 项 | 值 |
|---|---|
| 仓库 | https://github.com/rambolanbohu-bot/agent-relay |
| 分支 | `kiro/rc15-devtools-executor`(不是 main) |
| 代码冻结提交(功能与安全逻辑的最后一次变更) | `1d84bba2c0e34b10881313630ee4bcf9fecf4386` |
| 候选包构建提交 | `b156d5b9d2b5c69021b5068bacd9bc81e663f327`(自冻结提交以来只允许文档与构建/验收工具变化,见 0.1) |
| 候选安装包 | `candidate/rc15/rc15-candidate-b156d5b.zip`(在上述分支里) |
| 候选安装包 SHA-256 | `6a1860bad80c42a54740f3a18d165d51faf02e1f641e823177e80a5587338280` |

### 0.1 核对命令
```powershell
$Root = "$env:USERPROFILE\agent-relay-acceptance"
New-Item -ItemType Directory -Force $Root | Out-Null
git clone --branch kiro/rc15-devtools-executor https://github.com/rambolanbohu-bot/agent-relay.git "$Root\repo"
Set-Location "$Root\repo"
git merge-base --is-ancestor 1d84bba2c0e34b10881313630ee4bcf9fecf4386 HEAD; $LASTEXITCODE        # 必须是 0
git diff --stat 1d84bba2c0e34b10881313630ee4bcf9fecf4386 b156d5b9d2b5c69021b5068bacd9bc81e663f327 -- executors orchestrator approvals transport install.py uninstall.py   # 必须无输出
(Get-FileHash "candidate\rc15\rc15-candidate-b156d5b.zip" -Algorithm SHA256).Hash        # 必须等于上表(不区分大小写)
```
任一不符:停止,所有任务记 `BLOCKED`,报告原因。

## 1. 测试环境隔离方案(必须遵守)

- 只用**测试账号**(一次性 ChatGPT、Muse 账号)。不得登录日常账号。
- 只用**专用 Chrome 配置目录** `$Root\profile`(由 `devtools_profile.py` 创建,带标记文件)。**不得**使用 `%LOCALAPPDATA%\Google\Chrome\User Data`,不得连接任何已运行的日常 Chrome。代码层面也会拒绝这类参数。
- 候选包安装到 `$Cand = $Root\cand-install`,Native Host 连接名 `com.agentrelay.host.rc15`,扩展目录 `$Root\cand-ext`。**不覆盖用户已有的 RC14 安装、数据或注册表项**(RC14 用 `com.agentrelay.host`)。
- 只发预设非敏感消息,格式 `RC15-ACCEPT-<任务>-<8位hex>`。证据里不得出现聊天文本、URL 路径、标题、Cookie、令牌、截图、HAR。
- PIN 只存在 `$Root\pin.txt`(不提交、不上传、不写进报告)。
- 不运行 `run.py executors`/`executor-*`/任何 Kiro 或 GitHub 任务。执行器默认禁用,本验收不涉及。
- 不使用无限等待:所有长命令都有超时;任何单项超过其预期 2 倍时间 → 记 `FAIL` 并继续后面不依赖它的任务,不要卡住整个验收。

## 2. 候选包安装(在 W3 之前做准备,在 W4 中完成注册)

```powershell
$Src  = "$Root\cand-src";  $Cand = "$Root\cand-install"; $Ext = "$Root\cand-ext"
Expand-Archive "$Root\repo\candidate\rc15\rc15-candidate-b156d5b.zip" -DestinationPath $Src
Set-Location $Src
py -3 windows_e2e_test\make_test_extension.py --source "$Src\transport\extension" --dest $Ext --host-name com.agentrelay.host.rc15
# install.py 在 W4(4b)里运行;在此之前不要运行
```
解压后检查:`Get-ChildItem $Src -Recurse -Force | Where-Object { $_.FullName -match '\\(\.git|\.github|experimental)(\\|$)' }` 必须无输出。

## 3. 执行顺序(严格按此顺序;依赖失败时跳过依赖它的项并记 `BLOCKED`)

| 序 | 任务 | 说明 | 依赖 | 预期耗时 |
|---|---|---|---|---|
| 1 | 环境准备 | 第 4 节全部命令;`w_harness.py env`(W0) | — | 15 分钟 |
| 2 | W13 控制台代码页 | 安装前做,不写注册表 | W0 | 5 分钟 |
| 3 | W1 基线复现 | 源码仓库与干净发行目录各跑核心套件 | W0 | 15 分钟 |
| 4 | W2 MCP 启动、清理 | 探针与诊断 | W0 | 5 分钟 |
| 5 | W3 扩展与 Service Worker | 用 `$Ext` 加载 | W2 | 10 分钟 |
| 6 | W4 Native Host 信号 | 4a 未注册 → 4b 安装并注册 | W3 | 10 分钟 |
| 7 | W5 页面输入框识别 | 两站点登录后 | W4 | 10 分钟 |
| 8 | W10 发行隔离 | 构建干净目录并检查 | W0 | 5 分钟 |
| 9 | W6 回复生成/完成信号 | 配合一次 RC14 发送 | W5 | 15 分钟 |
| 10 | W11 双向接力 6/6 | 三轮真实接力 | W5、W6 | 30 分钟 |
| 11 | W8 故障注入、焦点与多窗口 | 逐步操作 | W11 | 30 分钟 |
| 12 | W9 MCP 故障不影响中继 | 三轮中途杀 MCP | W11 | 20 分钟 |
| 13 | W7 脱敏检查 | 在所有证据产生后 | 前面各项 | 10 分钟 |
| 14 | W12 两小时无人值守 | **最后做**,期间不要操作该 Chrome | W4、W5 | 约 2 小时 15 分钟 |
| 15 | 汇总与报告 | `w_harness.py verdict` | — | 10 分钟 |

## 4. 环境准备命令

要求:Windows 10/11;Python 3.11+(`py -3`);Node.js `^20.19.0 || ^22.12.0 || >=23`;Google Chrome 稳定版;Git。
```powershell
Set-Location "$Root\repo"
$env:PYTHONUTF8 = "1"
git rev-parse HEAD                      # 记录到报告
py -3 --version; node --version; npm --version
py -3 experimental\windows-handoff\w_harness.py --root $Root env     # W0
```
MCP 安装、专用配置、证据目录规则见下面"任务书正文"的第 1 节(同一命令,不要换版本)。

## 5. 证据保存与失败恢复

- 证据目录:`$Root\evidence\<YYYYMMDD>\W<n>\`,每项至少有 `result.json`;诊断证据 `evidence-*.json`(已脱敏,`authority:"none"`)。
- 手工结论:`w_harness.py --root $Root record --task Wn --status PASS|FAIL|BLOCKED --note "<150 字内,不含聊天内容>"`。
- 任何一项失败:**记录原样的失败现象与退出码,不要修改代码或测试,不要重试到通过**;只允许按该任务的"恢复"栏做清理后重跑**一次**,两次结果都要写进 note。
- 出现 `UNCERTAIN`:停止该任务,不重发同一 nonce,按 RC14 对账流程处理。
- 全部结束后:`py -3 "$Cand\uninstall.py" --dest $Cand`;关闭并删除 `$Root\profile`、`$Cand`、`$Ext`;`$Root\evidence` 保留给用户。
- 报告里禁止出现 PIN、令牌、聊天文本。

## 6. 最终报告模板

```
提交 SHA(git rev-parse HEAD):
候选 ZIP SHA-256(实测):
W0 环境:Windows 版本 / Python / Node / Chrome 版本:
W1…W13:状态 + result.json 路径 + 一句话原因(FAIL/BLOCKED 必填)
发现但未处理的问题(选择器漂移、Windows 专有失败):
残留进程检查结果:
总判定(w_harness.py verdict 的输出原文):ACCEPTED / NOT_ACCEPTED
```
只能写 `ACCEPTED`(W1–W13 全部 PASS)或 `NOT_ACCEPTED`。不得把 `NOT_RUN`/`BLOCKED` 写成通过。

---

# 任务书正文(各任务的命令、判定与恢复)

# RC15 Windows 真机验收任务书(可由 Codex 或其他有本地 Windows 权限的 Agent 直接执行)

分支:`kiro/rc15-devtools-executor`。执行者必须在报告里写下 `git rev-parse HEAD` 的结果,与 Kiro 报告里的"最新提交 SHA"逐字比对;不一致就停止。
本任务书里 **没有任何一项已经在 Windows 上执行过**。每项状态初始为 `NOT_RUN`。云端结果(模拟、云端 Linux 无头真实 Chrome)不能顶替这里的任何一项。

## 0. 安全边界(违反任一条立即停止并报告)

1. 只用一次性 **测试账号** 和一次性 **专用测试配置目录**。不得连接、复制或读取日常 Chrome 配置(`%LOCALAPPDATA%\Google\Chrome\User Data`),不得读取任何私人标签页。代码层面已拒绝 `--autoConnect`、`--browserUrl`、`--wsEndpoint`、原始 `--userDataDir`、`--remote-debugging-*`、`--user-data-dir` 等参数,以及位于真实浏览器配置位置内的"专用配置"。
2. 只发预先写好的非敏感消息,格式 `RC15-ACCEPT-<任务编号>-<8位随机十六进制>`。证据里不得出现聊天文本、URL 路径、标题、Cookie、令牌、截图、HAR。
3. MCP 诊断证据永远是 `authority:"none"`:不得据此发送、重发、执行、批准或判定消息成功。判定只看 Native Host 回执和 RC14 账本。
4. 出现 `UNCERTAIN`:停止,对照回执与聊天历史,**不得重发**同一 nonce。
5. 不得运行 `run.py executors`、`executor-*` 或任何 Kiro/GitHub 任务。执行器默认禁用,本任务书不涉及。
6. 不得修改任何源码、`MANIFEST.json`、扩展 `content.js`/`background.js` 来让测试通过。发现选择器漂移只记录。
7. 不得把证据目录提交到 Git,不得上传到任何服务。结束后删除专用配置目录。

## 1. 环境准备

要求:Windows 10/11;Python 3.11+(`py -3`);Node.js `^20.19.0 || ^22.12.0 || >=23`;Google Chrome 稳定版;Git。

```powershell
$Root = "$env:USERPROFILE\agent-relay-acceptance"
New-Item -ItemType Directory -Force $Root | Out-Null
git clone https://github.com/rambolanbohu-bot/agent-relay.git "$Root\repo"
Set-Location "$Root\repo"
git checkout kiro/rc15-devtools-executor
git rev-parse HEAD          # 记录,与报告里的 SHA 比对
$env:PYTHONUTF8 = "1"
```

固定官方 MCP 版本(云端已验证 1.15.0 的行为;其他版本不得替换):

```powershell
New-Item -ItemType Directory -Force "$Root\mcp" | Out-Null
Set-Location "$Root\mcp"
npm init -y
npm install chrome-devtools-mcp@1.15.0 --save-exact --no-audit --no-fund
# 完整性必须是:
#   sha512-aTzn91oqq4e/uHE8NJvXF21yGS4svisILdBisKJ1jx1BZEuxRbuZTokCAYe2cD7KimB3MY/PTJH4gkIPMu67Pw==
Select-String -Path package-lock.json -Pattern "aTzn91oqq4e/uHE8NJvXF21yGS4svisILdBisKJ1jx1BZEuxRbuZTokCAYe2cD7KimB3MY"
# 入口必须从已安装包的 bin 字段解析(1.15.0 云端实测为 out\Default\gen\src\bin\chrome-devtools-mcp.js):
$Entry = node -e "const p=require('./node_modules/chrome-devtools-mcp/package.json');const b=typeof p.bin==='string'?p.bin:Object.values(p.bin)[0];console.log(require('path').resolve('node_modules/chrome-devtools-mcp',b))"
$Node  = (Get-Command node).Source
Test-Path $Entry            # 必须是 True
```

没有匹配到完整性字符串,或入口不存在:停止,任务 W2 记 `BLOCKED`。

启动参数由代码固定(`devtools_session.build_flags`),用下面命令打印并存档,不要手写:

```powershell
Set-Location "$Root\repo"
py -3 -c "import sys; sys.path.insert(0,'experimental/rc15-devtools'); import devtools_session as s; print(s.build_flags())"
```

默认(临时隔离配置):`--isolated --headless --categoryExtensions --no-usage-statistics --no-performance-crux --redactNetworkHeaders`。
专用配置:`--isolated` 换成 `--userDataDir=<专用目录>`,可去掉 `--headless`。`--categoryExtensions` 打开 `list_extensions`;只读白名单之外的工具(点击、输入、导航、安装扩展、select_page、new_page 等)在代码里无法调用。

专用测试配置(只用于需要登录测试账号的 W3–W9):

```powershell
py -3 experimental\rc15-devtools\devtools_profile.py "$Root\profile"
# 用 Chrome 打开这个目录,手工完成两件事,然后关闭 Chrome:
#   & "C:\Program Files\Google\Chrome\Application\chrome.exe" --user-data-dir="$Root\profile"
#   1) chrome://extensions → 开发者模式 → 加载已解压的扩展 → "$Root\cand-ext"(候选专用扩展,见"候选包安装",不是仓库里的 transport\extension)
#   2) 登录 **测试账号** 的 chatgpt.com 与 muse.ai(各一个标签页)
```

证据目录由脚本创建:`$Root\evidence\<YYYYMMDD>\W<n>\`,内含 `result.json`(必有)和 `evidence-*.json`(脱敏诊断)。
统一入口:`py -3 experimental\windows-handoff\w_harness.py --root $Root <命令>`。该脚本在非 Windows 上拒绝写入 Windows 结果。

## 2. 任务

状态只能是 `PASS / FAIL / NOT_RUN / BLOCKED`。最终判定:W1–W13 全部 PASS 才是 `ACCEPTED`,否则 `NOT_ACCEPTED`。(W1–W10 为原任务,W11–W13 为第三阶段新增:真实双向接力、长时间无人值守、控制台代码页。)
记录手工结论:`w_harness.py --root $Root record --task Wn --status PASS|FAIL|BLOCKED --note "<150字内,不含聊天内容>"`。

### W0 环境报告(前置)
`py -3 experimental\windows-handoff\w_harness.py --root $Root env`
PASS:平台 win32,工作树无改动(`git_dirty=false`)。

### W1 复现 RC14 基线与 RC15 核心测试
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root w1 --dist
```
预期:核心套件在源码仓库和在 `build_dist` 生成的干净发行目录里都 `failures=0 errors=0`(云端 Linux 参考:发行目录内 327 项通过,7 项跳过)。
PASS:两次都零失败零错误。FAIL:任何失败;记录失败测试名,**不要改测试**。Windows 专有失败(如路径、换行、BAT)是重要发现,原样记录。
恢复:删除 `$Root\dist-*` 后重跑。

### W2 上游 MCP 启动、清理、探针
```powershell
$before = (Get-Process chrome -ErrorAction SilentlyContinue).Count
py -3 experimental\rc15-devtools\devtools_probe.py --node $Node --entry $Entry
py -3 experimental\rc15-devtools\devtools_diagnose.py --node $Node --entry $Entry --extension-id jeelmedmciafjnfdpnjgbgipplcddhka --environment windows_real_chrome
Start-Sleep 5
$after = (Get-Process chrome -ErrorAction SilentlyContinue).Count
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'chrome-devtools-mcp' } | Measure-Object | Select-Object -ExpandProperty Count
```
预期:探针 `{"status": "pass"...}` 退出码 0;诊断输出 JSON 且 `environment=windows_real_chrome`;`$after -le $before`;最后一条命令输出 0。
PASS:以上全部成立,且两条命令都在 60 秒内结束。FAIL:探针非 pass、残留 node/chrome、超时。
恢复:`Get-Process chrome | Where-Object { $_.StartTime -gt <测试开始时间> } | Stop-Process`(只停测试期间启动的进程,不要停你自己的浏览器)。
记录:`record --task W2 --status ...`(此项无自动评估,因为残留检查依赖你的机器)。

### W3 扩展与 Service Worker(有头 Chrome,专用配置)
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root diagnose --task W3 --node $Node --entry $Entry --profile "$Root\profile" --headed
```
PASS:`extension=pass`,`service_worker=pass` 且 `worker_listed=true`。
说明:MV3 Service Worker 可能休眠而未列出。先在测试账号的 chatgpt.com 页面刷新一次再重试,最多 3 次;3 次都未列出才 FAIL(`not_listed`)。

### W4 Native Host 信号(候选包,连接名 `com.agentrelay.host.rc15`)
候选包的解压目录记作 `$Src`,安装目录 `$Cand`,候选专用扩展目录 `$Root\cand-ext`(见 CODEX-HANDOFF 的"候选包安装")。顺序固定:先**未注册**,再**注册**。
```powershell
# 4a 未注册:扩展已按 cand-ext 加载,但还没运行 install.py
py -3 experimental\windows-handoff\w_harness.py --root $Root diagnose --task W4 --node $Node --entry $Entry --profile "$Root\profile" --headed --expect-host-signal native_host_not_registered
# 4b 注册:在 $Src 里安装(并存、不覆盖 RC14),然后重载扩展或重启测试 Chrome
Set-Location $Src
py -3 install.py --dest $Cand --host-name com.agentrelay.host.rc15      # 记下一次性 PIN,写入 $Root\pin.txt 前先确认该文件不会被提交
Set-Location "$Root\repo"
py -3 experimental\windows-handoff\w_harness.py --root $Root diagnose --task W4 --node $Node --entry $Entry --profile "$Root\profile" --headed --expect-host-signal native_host_connected
```
PASS:4a、4b 的期望都成立;4b 重连次数 ≤ 1。W4 的 `result.json` 以最后一次为准,两次证据文件都保留。
恢复:`py -3 "$Cand\uninstall.py" --dest $Cand`(只删候选自己的注册表项和文件,RC14 不受影响)。

### W5 真实页面输入框识别(不发消息)
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root diagnose --task W5 --node $Node --entry $Entry --profile "$Root\profile" --headed
```
PASS:chatgpt 与 muse 各至少一个页面且 `composer_count ≥ 1`。
同时人工记录(写进 `note`):`selector_fallback_groups` 非空(页面已变,RC14 选择器只靠后备命中)、`composer_kind`(`rich_contenteditable` 即富文本输入框)、`ambiguous_composer`、`*_tabs` 是否出现歧义。这些是发现,不影响 PASS,但**必须如实写入**。

### W6 回复生成与完成信号可靠性
用 RC14 正常流程(`docs\START-HERE-English.md`)发一条 `RC15-ACCEPT-W6-<hex>`。发送期间每 2 秒运行一次 W5 命令并保存输出,另用 `devtools_diagnostics.observe_reply_stability` 采样(Python 一行调用,见 `experimental/rc15-devtools/README.md`)。
预期:生成中 `reply_state=streaming`;结束后若干秒 `stability=stable`。
PASS(需要人工对照):诊断显示稳定的时刻与 Native Host 回执里的 `MESSAGE_SENT`/`RESPONSE_COMPLETED` 一致,或者不一致时只做了记录而没有任何据此的动作。回执是权威;不一致本身不 FAIL,但把"稳定"当作完成并动作才是 FAIL。
FAIL:诊断驱动了任何发送/重发/完成判定。

### W7 脱敏
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root leakscan
```
PASS:输出 `{"leaks": []}`,且人工抽查两个 `evidence-*.json`:无 URL、标题、邮箱、令牌、聊天文本。FAIL:任何命中。命中证据文件立即删除。
然后 `record --task W7 --status PASS|FAIL`。

### W8 故障注入(Gate 5)
对每个注入先运行一次 `diagnose --task W5`(只为存证,结果写入各自备注),再按步骤操作,**每一步只观察**。
| 步骤 | 操作 | 诊断预期 | 同时检查 |
|---|---|---|---|
| a | 关闭并重开 chatgpt 标签页 | 页面计数恢复,不报告歧义 | RC14 `run.py status` 正常 |
| b | 等 Service Worker 休眠(约 30 秒无活动) | `service_worker.status` 可为 `not_listed`(不是失败) | 之后 `health` 仍 ok |
| c | 同站再开第二个 chatgpt 标签页 | `ambiguous_chatgpt_tabs=true` | RC14 适配器报 `ambiguous_site_tabs_explicit_binding_required`,不发送 |
| d | 刷新页面中途 | 控制台/网络计数变化 | 不产生重复消息 |
| e | 关闭 Chrome 再启动 | 诊断先 `unavailable` 后恢复 | 未确认发送保持 `UNCERTAIN` |
| f | **焦点隔离**:先把一个无关窗口(如记事本)置前,运行诊断 `diagnose --task W5`,再运行一次 RC14 后台发送 | 诊断的 `page_focused`/`page_hidden` 只是读数;前台窗口不变 | 用下方 PowerShell 记录前后前台窗口标题,必须相同;Chrome 窗口没有跳到前台 |
| g | **多窗口**:在另一个 Chrome 窗口里开第二个 chatgpt 标签页 | `ambiguous_chatgpt_tabs=true` | RC14 适配器拒绝发送(需要显式绑定),不向错误标签页发送 |

前台窗口记录(只记录标题长度和哈希,不要保存标题原文,可能含私人信息):
```powershell
Add-Type @"
using System; using System.Runtime.InteropServices; using System.Text;
public class Fg { [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n); }
"@
function Fg-Id { $sb = New-Object Text.StringBuilder 256; [void][Fg]::GetWindowText([Fg]::GetForegroundWindow(), $sb, 256)
  $b = [Text.Encoding]::UTF8.GetBytes($sb.ToString()); (New-Object Security.Cryptography.SHA256Managed).ComputeHash($b)[0..5] -join '' }
$fgBefore = Fg-Id; <# 运行诊断与后台发送 #>; $fgAfter = Fg-Id; $fgBefore -eq $fgAfter
```
重复发送检查(必须):
```powershell
py -3 orchestrator\file_log.py verify --log "$Root\repo\orchestrator\state\discussion.jsonl"
```
(`file_log.py verify` 校验日志里没有重复 `message_id`/`nonce` 且发送事务完整。)
PASS:五步预期均成立,账本校验无重复,没有任何自动重发。

### W9 MCP 故障不影响中继
运行 RC14 三轮讨论(`run.py create`/`advance`,按 START-HERE)。第 2 轮中途用任务管理器结束 `node.exe`(chrome-devtools-mcp 的那个)并保持关闭。
PASS:讨论照常完成,6 条发送、6 条回复,账本校验无重复,中继代码路径没有任何对 MCP 的依赖。FAIL:中继因 MCP 退出而卡住或报错。

### W10 发布隔离(Gate 6)
```powershell
py -3 tests\build_dist.py --out "$Root\dist-w10"
py -3 tests\check_package.py --dir "$Root\dist-w10"
Get-ChildItem "$Root\dist-w10" -Recurse -Force | Where-Object { $_.FullName -match '\\(\.git|\.github|experimental|cws-review|distribution)(\\|$)' } | Measure-Object | Select-Object -ExpandProperty Count
Select-String -Path "$Root\dist-w10\transport\extension\manifest.json" -Pattern "debugger|devtools" | Measure-Object | Select-Object -ExpandProperty Count
```
PASS:构建成功,`PACKAGE CHECK PASSED`,两个计数都是 0,扩展权限仍只有 `nativeMessaging` 与 `tabs`。

### W11 真实 ChatGPT ↔ Muse 双向接力(三轮,6 发 6 收)
前提:W3、W4、W5 已 PASS;两个测试账号标签页各一个,健康检查 ok。
```powershell
py -3 transport\adapter.py --skill-root . health --site chatgpt
py -3 transport\adapter.py --skill-root . health --site muse
py -3 orchestrator\run.py --skill-root . create --topic "RC15 W11 relay" --project-id P-W11 --mode discussion
```
按 `docs\START-HERE-English.md` 的工作流用 `advance` 推进 3 轮;每条发出的文本用预设格式 `RC15-ACCEPT-W11-R<轮次>-<8位hex>`,回复必须是真实模型回复(不得伪造、不得复用)。每轮前后各运行一次 `diagnose --task W5` 存证(只观察)。
PASS(全部成立):
- 6 次发送、6 次真实回复,每条有 Native Host 回执,作者、`message_id`、内容哈希正确,nonce 全部唯一;
- `py -3 orchestrator\file_log.py verify --log orchestrator\state\discussion.jsonl` 输出 `"ok": true`;
- 没有 `UNCERTAIN`,没有重复发送;
- 诊断证据只做对照,没有驱动任何发送或完成判定;
- 富文本输入框:`composer_kind` 记录实际值,发送成功即证明兼容;若 `rich_contenteditable` 下失败,记录失败的 `error` 码,**不要改 `content.js`**。
FAIL:少于 6/6,或出现重复、`UNCERTAIN` 被自动重发、作者错误。恢复:`run.py pause` 后按 RC14 对账流程处理,不重发同一 nonce。

### W12 长时间无人值守(默认 2 小时)
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root soak --node $Node --entry $Entry --profile "$Root\profile" --hours 2 --interval 60
```
期间:不要操作该 Chrome;RC14 保持运行;每 30 分钟用 `run.py status` 与 `adapter.py health` 各查一次并记录(只读)。
PASS:soak `completed` 且 `mcp_unavailable_rounds=0`;无 `flapping`/`reconnect_storm`;健康检查全程 ok;结束时没有残留的 node/chrome(同 W2 检查)。
FAIL/恢复:`degraded_stop` 说明 MCP 连续不可用,按原因处理后重跑,不要无限重试。`--hours 0.05` 可做 3 分钟冒烟,但**冒烟不算 W12 通过**。

### W13 Windows 控制台代码页(cp437 / cp1252)实测
目的:验证 CI 里发现并修复的 `UnicodeEncodeError`(安装器、卸载器、审批页)在真实 Windows 控制台不再出现。
```powershell
chcp                              # 记录当前代码页(中文系统常见 936)
foreach ($cp in 437, 1252) {
  chcp $cp | Out-Null
  $env:PYTHONIOENCODING = "cp$cp"
  py -3 install.py --check-only --dest "$Root\w13-install" 2>&1 | Tee-Object "$Root\w13-install-$cp.txt"
  py -3 approvals\local_approval_page.py set-pin --pin-file "$Root\w13-pin-$cp.json" --pin 123456 2>&1 | Tee-Object "$Root\w13-pin-$cp.txt"
}
Remove-Item Env:PYTHONIOENCODING; chcp 65001 | Out-Null
Set-Location tests; py -3 -m unittest test_console_encoding -v; Set-Location ..
```
PASS:所有命令无 `Traceback`/`UnicodeEncodeError`;`set-pin` 输出里能看到 `123456`;`install.py --check-only` 以 0 退出(缺依赖时按提示处理);`test_console_encoding` 全部通过。把 `chcp` 实际值和两个输出文件路径写进 note。
注意:这里不要运行不带 `--check-only` 的 `install.py`(会写注册表)。

## 3. 汇总与报告

```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root verdict
```
报告必须包含:提交 SHA、W0 环境、W1–W13 状态与 `result.json` 路径、所有 FAIL 的原因、发现但未改的问题(选择器漂移、Windows 专有失败)、残留进程检查结果、证据目录大小。
**不得**把任何 `NOT_RUN`/`BLOCKED` 写成通过。最终只允许写 `ACCEPTED`(全部 PASS)或 `NOT_ACCEPTED`。

## 4. 故障恢复速查

| 现象 | 动作 |
|---|---|
| `list_pages` 报 target closed | 确认 `HOME`/`USERPROFILE` 可写;关闭其他占用同一专用配置的 Chrome |
| `forbidden_flag` / `profile_not_dedicated` | 这是安全守卫生效,不是故障;用 `devtools_profile.py` 重新创建专用目录 |
| 专用配置被占用 | 完全退出 Chrome(任务管理器确认),再运行 |
| MCP 反复 `unavailable` | 熔断已打开(最多重连 2 次);修复原因后重新运行命令即可,不要循环重试 |
| 任何 `UNCERTAIN` | 停止,不重发,记录 nonce,走 RC14 对账流程 |
