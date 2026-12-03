# 给 Codex 的任务:Agent Relay RC15 **Candidate 4** Windows 真机最终验收(独立完整任务书)

你是在用户 Windows 电脑上执行验收的 Agent。本文件包含全部背景、顺序、命令、判定标准、恢复方法和证据规则。**不要修改任何源码。** 只执行、记录、报告。发布状态始终是 **HOLD**;你无权批准发布,也不得把任何 GitHub Actions 结果当作本机验收。

## 0. 你要核对的身份信息(不一致就停止并报告)

| 项 | 值 |
|---|---|
| 仓库 | https://github.com/rambolanbohu-bot/agent-relay |
| 分支 | `kiro/rc15-candidate-4`(不是 main) |
| 固定构建提交(Candidate 4 的全部包内改动都在这一个提交里) | `99a5e10a6d8a26950b06b4cd63ec331f3d883c06` |
| 候选包构建提交 | `99a5e10a6d8a26950b06b4cd63ec331f3d883c06`(与固定构建提交相同) |
| 候选安装包 | `candidate/rc15/rc15-candidate-4-99a5e10.zip`(在上述分支里) |
| 候选安装包 SHA-256 | `63c4445586f9ad961e831df28b2c643dc6079e30f1c55567c4ec000ee3c5dbfb` |
| Candidate 3(保留,不使用) | `candidate/rc15/rc15-candidate-3-2ae459d.zip`,SHA-256 `3784b11b84f05dc7443caf371ed3c754357ad05c4ab1947bff5064eca511b915` |
| Candidate 2(保留,不使用) | `candidate/rc15/rc15-candidate-2-b032ad3.zip`,SHA-256 `3ff3a4525a56ef0ec70585059fa7329d28a7d756391f38f596248c85bbfadb83` |
| Candidate 1(保留,不使用) | `candidate/rc15/rc15-candidate-b156d5b.zip`,SHA-256 `6a1860bad80c42a54740f3a18d165d51faf02e1f641e823177e80a5587338280` |

### 0.1 核对命令
```powershell
$Root = "$env:USERPROFILE\agent-relay-acceptance"          # 复用同一个验收根目录
git clone --branch kiro/rc15-candidate-4 https://github.com/rambolanbohu-bot/agent-relay.git "$Root\repo4"
Set-Location "$Root\repo4"
git merge-base --is-ancestor 99a5e10a6d8a26950b06b4cd63ec331f3d883c06 HEAD; $LASTEXITCODE        # 必须是 0
git diff --stat 99a5e10a6d8a26950b06b4cd63ec331f3d883c06 HEAD -- executors orchestrator approvals transport install.py uninstall.py tests windows_e2e_test   # 必须无输出
(Get-FileHash "candidate\rc15\rc15-candidate-4-99a5e10.zip" -Algorithm SHA256).Hash        # 必须等于上表(不区分大小写)
(Get-FileHash "candidate\rc15\rc15-candidate-3-2ae459d.zip" -Algorithm SHA256).Hash   # Candidate 3 原件,必须未变
(Get-FileHash "candidate\rc15\rc15-candidate-2-b032ad3.zip" -Algorithm SHA256).Hash   # Candidate 2 原件,必须未变
(Get-FileHash "candidate\rc15\rc15-candidate-b156d5b.zip" -Algorithm SHA256).Hash     # Candidate 1 原件,必须未变
```
Candidate 4 的全部命令都在这个新检出 `$Root\repo4` 里运行。`$Root\repo`、`$Root\repo2`、`$Root\repo3` 原样保留,以便复核历史证据;不要在旧检出里运行 Candidate 4 的命令。
任一不符:停止,所有任务记 `BLOCKED`,报告原因。

### 0.2 与 Candidate 3 的差别

Candidate 3 在 Windows 真机上:W0、W1、W2、W10、W13 PASS;Gate A 核心客户模式 FAIL(在真实客户浏览器安装、发送之前,发现两个 P0 缺陷并正确停止);Gate B MCP 诊断与 Gate C Kiro Executor BLOCKED;总判定 NOT_ACCEPTED。这些结论保留在 `$Root\evidence\c3\`,不修改。

Candidate 4 只修这两个 P0 缺陷(完整清单见 `candidate/rc15/DIFF-3-TO-4.txt`,设计见包内 `docs/AUTHORIZATION-MODEL.md`):

| 缺陷 | Candidate 3 | Candidate 4 |
|---|---|---|
| P0-A 自动绑定 | 某站点只有一个标签页时自动绑定;Host 的 `tab_id`、内容脚本主动发消息都能建立绑定 | 只有用户在扩展弹窗点"授权当前聊天"才授权;授权绑定标签页、顶层框架、文档、聊天身份、代际、协作会话与有效期;切换聊天、刷新、关闭、导航、撤销、重启浏览器、重新加载扩展都会结束授权 |
| P0-B 未授权读取 | 页面加载即启动回复观察器,读取最新回复正文并转交 Native Host | 内容脚本在未授权页面完全休眠;授权后也只读取 Agent Relay 本次发送得到的新回复;撤销立即停止;后台、Native Host、编排器三层都拒绝未授权内容 |

扩展升级为 **1.0.4**(新增弹窗 `popup.html`/`popup.js`),扩展 ID 不变,**权限没有增加**(`nativeMessaging`、`tabs`、`storage`;只作用于 chatgpt.com 与 muse.ai)。Native Host 程序(exe)与 Candidate 3 相同。另有 4 个测试文件做了只与测试计时有关的稳定性修复(不改产品)。新增任务 **W15 客户模式授权与隐私**(在用户日常 Chrome 里按普通用户指南操作)。

### 0.3 云端已验证的参考(不是 Windows 验收)

GitHub Actions 的 Linux 与 Windows 作业全部成功,包括 Windows 单进程核心套件(值为空的 Git 配置)、受控浏览器真实 Chrome 作业,以及 Candidate 4 的授权与隐私测试(真实 Chrome + 合成聊天页面,含 Linux 上真实 `native_host.py` + `adapter.py` 端到端,以及"Candidate 3 原代码必须暴露缺陷"的阳性对照),重复稳定性作业:`test_console_encoding`、`test_health_read_only`、`test_executor_supervision`、`test_executor_security`、`test_adapter_nonce` 在 windows-latest 与 ubuntu-latest 上各重复运行多次,要求每次通过,且输出中没有 `Traceback`/`WinError 10054`/`Exception occurred`。云端无头 Chrome 中真实验证过扩展重连熔断和受控浏览器生命周期(见 `experimental/rc15-devtools/W9-ISOLATION.md`)。这些都**不是**本机验收。

## 1. 测试环境隔离方案(必须遵守)

- 只用**测试账号**。不得登录日常账号。
- 只用**专用 Chrome 配置目录** `$Root\profile`。**不得**使用 `%LOCALAPPDATA%\Google\Chrome\User Data` 或 Edge 的 `User Data`,不得连接任何已运行的日常 Chrome/Edge。
- **接力用的 Chrome 是受控测试浏览器**:由 `w_harness.py browser-start` 启动(已安装的 Chrome、`$Root\profile`、随机回环调试端口、本次会话标记),生命周期独立于 MCP。MCP 只能以 `session --connect` 连接它,连接前代码会逐项核实浏览器身份;核实不了就拒绝,不要绕过。结束诊断(`quit`)和关闭浏览器(`browser-stop`)是两个独立步骤。
- Candidate 4 安装到 `$Cand = $Root\cand4-install`,Native Host 连接名 `com.agentrelay.host.rc15d`,扩展目录 `$Root\cand4-ext`。**不覆盖** RC14(`com.agentrelay.host`)、Candidate 1(`.rc15`,`$Root\cand-install`)、Candidate 2(`.rc15b`,`$Root\cand2-install`)和 Candidate 3(`.rc15c`,`$Root\cand3-install`)。
- **Candidate 4 的扩展需要用户授权**:在要参加协作的 ChatGPT、Muse 测试聊天里分别点扩展图标 →"授权当前聊天"。授权不发送任何消息。刷新、切换聊天、关闭标签页、重启浏览器、重新加载扩展后需要重新授权。没有授权时 `send`/`read_latest` 返回 `not_authorized`,这是正确行为,不是故障。
- 各候选的扩展 ID 相同(`jeelmedmciafjnfdpnjgbgipplcddhka`),同一个 Chrome 配置里同时只能加载其中一个。开始前,在 `$Root\profile`(以及 W15 用的日常 Chrome)的 `chrome://extensions` 中移除已加载的旧候选扩展,再加载 `$Root\cand4-ext`。
- 只发预设非敏感消息,格式 `RC15-ACCEPT-<任务>-<8位hex>`。证据里不得出现聊天文本、URL 路径、标题、Cookie、令牌、截图、HAR。
- **Cloudflare 等真人验证是外部阻塞**:由用户本人在受控浏览器窗口手工完成。不得用任何脚本或工具点击验证码、修改浏览器指纹、伪装自动化环境或反复刷新。无法完成时,依赖它的任务记 `BLOCKED`(写明时间),不伪造结果。
- Candidate 4 的工作文件(会话控制文件 `s1.txt`/`s2.txt`、安装 PIN `pin.txt`、W13 测试 PIN、W1 单项复现输出)一律放在 `$Root\c4\`;PIN 只存在 `$Root\c4\pin.txt`(不提交、不上传、不写进报告,不覆盖旧候选的 PIN 文件)。
- 证据只写在本次验收批次 `$Batch`(`$Root\evidence\c4\c4-<UTC 时间>\`,由 W0 创建;见正文 W0)。Candidate 1、2、3 的证据保持只读,其中的 FAIL/BLOCKED 结论不改。
- 不运行 `executor-*` 或任何 Kiro/GitHub 任务。正式执行器默认禁用,`poc_verified=false`。
- **接力测试只能跑在 `$Cand` 上**。每个接力类任务前先通过 `ident`。
- W3–W14 的诊断全部在连接模式的持久会话里进行:S1(W3、W4a、C2-1 至 C2-4),S2(W4b 起直到 W14,`--max-minutes 480`)。S1 和 S2 之间重启一次受控浏览器(W4)。不要另开 `diagnose`、`w6-run`、`soak`,也不要运行不带 `--connect` 的 `session`:harness 会拒绝。
- MCP 诊断证据永远是 `authority:"none"`。
- 不使用无限等待:所有长命令都有超时;单项超过预期 2 倍时间 → 记 `FAIL`,继续后面不依赖它的任务。

## 2. 候选包安装、回退与卸载

```powershell
$Src  = "$Root\cand4-src";  $Cand = "$Root\cand4-install"; $Ext = "$Root\cand4-ext"
Expand-Archive "$Root\repo4\candidate\rc15\rc15-candidate-4-99a5e10.zip" -DestinationPath $Src
Set-Location $Src
py -3 windows_e2e_test\make_test_extension.py --source "$Src\transport\extension" --dest $Ext --host-name com.agentrelay.host.rc15d
(Get-Content "$Ext\manifest.json" -Raw | ConvertFrom-Json).version     # 必须是 1.0.4
# install.py 在 W4(4b)里运行;在此之前不要运行(W13 只用 --check-only 与 --help)
```
解压后检查:`Get-ChildItem $Src -Recurse -Force | Where-Object { $_.FullName -match '\\(\.git|\.github|experimental)(\\|$)' }` 必须无输出。

- **安装**:`py -3 install.py --dest $Cand --host-name com.agentrelay.host.rc15d`(在 W4 4b 中运行)。安装失败时自动回滚,不改动已有的注册表项。
- **卸载**:`py -3 "$Cand\uninstall.py" --dest $Cand`。只删除 Candidate 4 自己的目录和注册表项。
- **回退到 Candidate 3**:卸载 Candidate 4 → 在 `chrome://extensions` 移除 `$Root\cand4-ext` → 加载 `$Root\cand3-ext`(连接名 `.rc15c`;若已卸载,按 `CODEX-HANDOFF-3.md` 第 2 节重新安装)。注意 Candidate 3 有本次修复的两个 P0 缺陷,**不得**在日常浏览器里使用。
- 依赖:只用 Python 标准库(Python 3.11+);Node.js `^20.19.0 || ^22.12.0 || >=23`(只用于 MCP 诊断和 JS 测试);`chrome-devtools-mcp@1.15.0`(完整性字符串见正文第 1 节,不得换版本);Google Chrome 稳定版;Git for Windows。安装包里没有第三方 Python 包。

## 3. 执行顺序(严格按此顺序;依赖失败时跳过依赖它的项并记 `BLOCKED`)

| 序 | 任务 | 说明 | 依赖 | 预期耗时 |
|---|---|---|---|---|
| 1 | 环境准备 + W0 | 第 4 节命令;解压候选包到 `$Src`(第 2 节,**不安装**);`env` 新建 Candidate 4 批次,取得 `$Batch` | — | 15 分钟 |
| 2 | W13 控制台代码页 | 只用 `$Src`,安装之前做,不写注册表;单测重复 10 次 | W0 | 10 分钟 |
| 3 | W1 核心套件 | 源码与干净发行目录 | W0 | 15 分钟 |
| 4 | W2 MCP 启动、清理、受控浏览器冒烟 | 探针、诊断(隔离临时配置)、`browser-smoke`(一次性临时配置);都在任何会话之前 | W0 | 10 分钟 |
| 5 | W3 扩展与 Service Worker | `browser-start` → 连接会话 S1,用 `$Ext` | W2 | 10 分钟 |
| 6 | W4 Native Host 与熔断 | S1:4a、C2-1 至 C2-4 → `quit` → `browser-stop` → 安装 → `browser-start` → S2:4b、C2-5 → `w4-gate`;**之后立即做 `ident`** | W3 | 25 分钟 |
| 7 | W5 页面输入框识别 | S2,两站点登录后(人工验证由用户手工完成) | W4 | 10 分钟 |
| 8 | W10 发行隔离 | 版本 1.0.4,权限三项,含弹窗 | W0 | 5 分钟 |
| 9 | W6 回复生成/完成信号 | S2 中 `w6` | W5 | 15 分钟 |
| 10 | W11 双向接力 6/6 | 三轮真实接力;无重复发送 | W5、W6 | 30 分钟 |
| 11 | W8 故障注入(含 Native Host 断开) | S2 中 `w5` 存证,逐步操作;e 步之后用 `browser-start` 重启受控浏览器 | W11 | 35 分钟 |
| 12 | W9 MCP 故障不影响中继 | 三轮真实接力,第 2 轮中途 `mcp-kill`,MCP 关闭期间完成 6/6,四个快照,`w9-gate` | W2 冒烟、W8、W11 | 40 分钟 |
| 13 | W15 客户模式授权与隐私 | 用户日常 Chrome、测试账号、扩展弹窗授权;U1–U12 | W1、W10、安装 | 40 分钟 |
| 13b | W12 两小时诊断 **+** W14 两小时真实自动协作 | 同时开始,在同一个 S2 浏览器里,分别判定 | W4、W5、W11 | 约 2 小时 20 分钟 |
| 14 | W7 最终脱敏 | W12、W14 全部结束后,扫描整个批次 | 前面各项 | 10 分钟 |
| 15 | 汇总与报告 | `leakscan`(W7)→ `verdict`(再扫一次,核对候选与批次) | — | 10 分钟 |

## 4. 环境准备命令

```powershell
Set-Location "$Root\repo4"
$env:PYTHONUTF8 = "1"
git rev-parse HEAD                      # 记录到报告
py -3 --version; node --version; npm --version; git --version
py -3 experimental\windows-handoff\w_harness.py --root $Root env     # W0(新建 c4 批次)
```
MCP 安装(可复用已安装的、完整性一致的 1.15.0)、专用配置、证据目录规则见正文第 1 节。

## 5. 证据保存与失败恢复

- 证据目录:`$Batch\W<n>\`(`$Batch` 来自 W0)。每次尝试都另存一份 `attempt-<UTC>.json`,`result.json` 只是最新一次,历史不会被覆盖。W4 另有 `w4-4a-*.json`、`w4-4b-*.json`、`c2-*.json`,W4 的 `result.json` 只由 `w4-gate` 写入;W1 另有已脱敏的 `w1-core-output.txt`、`w1-dist-output.txt`;W13 另有 `w13-unittest-x10.txt` 等文本输出。
- 手工结论:`w_harness.py --root $Root record --task Wn --status PASS|FAIL|BLOCKED --note "<80 字符内,不含聊天内容>"`。
- 任何一项失败:**原样记录失败现象与退出码,不要修改代码或测试,不要重试到通过**;只允许按该任务的"恢复"栏清理后重跑**一次**(W4 的 `c2` 检查按其说明最多 3 次),每次结果都写进 note。
- 出现 `UNCERTAIN`:停止该任务,不重发同一 nonce,按 RC14 对账流程处理。
- 全部结束后**只清理本次测试创建的资源**:
  1. 在 S2 输入 `quit`(只结束诊断/MCP),再单独 `py -3 experimental\windows-handoff\w_harness.py --root $Root browser-stop --profile "$Root\profile"`(只结束核实通过的受控浏览器),然后用 W2 的 `Test-Owned` 确认计数为 0(有残留只按该函数结束,不按启动时间批量结束 Chrome);
  2. 在扩展弹窗点"停止协作(撤销全部授权)",再 `py -3 "$Cand\uninstall.py" --dest $Cand`(只删除 Candidate 4 的目录和注册表项);
  3. 在 `$Root\profile` 和日常 Chrome 的 `chrome://extensions` 中移除 `$Root\cand4-ext`,再删除 `$Ext`、`$Src` 与 `$Root\c4\` 下的 PIN 文件;
  4. **保留**:`$Root\profile`(经用户授权复用,内含测试账号登录)、`$Root\evidence\`(含 Candidate 1–3 与本次批次)、旧候选的安装与检出。要删除专用配置,必须由用户另行明确要求。

## 6. 最终报告模板

```
提交 SHA(git rev-parse HEAD):
Candidate 4 ZIP SHA-256(实测):
Candidate 3 ZIP SHA-256(实测,必须未变):
Candidate 2 ZIP SHA-256(实测,必须未变):
Candidate 1 ZIP SHA-256(实测,必须未变):
W0 环境:Windows 版本 / Python / Node / Chrome / Git 版本:
验收批次(`batch` 命令输出,必须是 c4-…):
W1…W15:状态 + result.json 路径 + 一句话原因(FAIL/BLOCKED 必填)
W13:两种代码页的结果;两个 --help 的退出码;单测 10 次的 OK 计数与 Traceback/WinError 10054 计数:
W4 c2 检查:breaker_open / still_quiet / breaker_kept / breaker_reset / link_confirmed 各自结果
W2 browser-smoke 的 steps:
W9:w9-gate 输出原文(problems、browser、ledger_records)与四个快照的 mcp_clients / browser_processes:
无重复发送(W8、W11、W14 的 file_log verify):
无无限重连(C2-2、W8 h):
W15:U1–U12 逐步结果(未授权时是否有任何发送/读取/转交;"其他聊天"内容是否出现在 outbox 或账本):
扩展弹窗截图(只截弹窗,不截聊天):
人工验证(Cloudflare 等)出现的时间、是否由用户完成、受影响的任务:
发现但未处理的问题:
残留进程检查结果:
总判定(w_harness.py verdict 的输出原文):ACCEPTED / NOT_ACCEPTED
```
只能写 `ACCEPTED`(W0 与 W1–W15 全部 PASS、全部属于同一批次与 Candidate 4、最终扫描无命中)或 `NOT_ACCEPTED`。W4、W7、W9 只能由各自的门禁命令(`w4-gate`、`leakscan`、`w9-gate`)判定,不能手工记 PASS。

---

# 任务书正文(各任务的命令、判定与恢复)


# RC15 Windows 真机验收任务书(可由 Codex 或其他有本地 Windows 权限的 Agent 直接执行)

分支:`kiro/rc15-candidate-4`(Candidate 4)。执行者必须在报告里写下 `git rev-parse HEAD` 的结果,与 Kiro 报告里的"固定验收工具提交"逐字比对;不一致就停止。
本任务书针对 **Candidate 4**,其中每项初始为 `NOT_RUN`。Candidate 1、2、3 的历史结果只作参考,**不能**记成 Candidate 4 的结果(Candidate 3:W0、W1、W2、W10、W13 PASS;Gate A 核心客户模式 FAIL——在真实客户浏览器里发现自动绑定与未授权聊天读取两个 P0 缺陷,验收正确停止;Gate B、Gate C BLOCKED;NOT_ACCEPTED);可以复用环境配置、测试方法和基线证据。云端结果(模拟、云端 Linux 无头真实 Chrome、GitHub Actions)不能顶替这里的任何一项。

## 0. 安全边界(违反任一条立即停止并报告)

1. 只用一次性 **测试账号** 和一次性 **专用测试配置目录**。不得连接、复制或读取日常 Chrome/Edge 配置(`%LOCALAPPDATA%\Google\Chrome\User Data`、`%LOCALAPPDATA%\Microsoft\Edge\User Data`),不得读取任何私人标签页。代码层面拒绝手写的 `--autoConnect`、`--browserUrl`、`--wsEndpoint`、`--userDataDir`、`--remote-debugging-*`、`--user-data-dir` 等参数,以及位于真实浏览器配置位置内、经过符号链接或联接点的"专用配置"。唯一的连接方式是受控测试浏览器(`browser-start`)+ 会话 `--connect`:连接参数由代码内部生成,连接前逐项核实浏览器身份(见 `experimental/rc15-devtools/W9-ISOLATION.md`)。
2. 只发预先写好的非敏感消息,格式 `RC15-ACCEPT-<任务编号>-<8位随机十六进制>`。证据里不得出现聊天文本、URL 路径、标题、Cookie、令牌、截图、HAR。
3. MCP 诊断证据永远是 `authority:"none"`:不得据此发送、重发、执行、批准或判定消息成功。判定只看 Native Host 回执和 RC14 账本。
4. 出现 `UNCERTAIN`:停止,对照回执与聊天历史,**不得重发**同一 nonce。
5. 不得运行 `run.py executors`、`executor-*` 或任何 Kiro/GitHub 任务。执行器默认禁用,本任务书不涉及。
6. 不得修改任何源码、`MANIFEST.json`、扩展 `content.js`/`background.js` 来让测试通过。发现选择器漂移只记录。
7. 不得把证据目录提交到 Git,不得上传到任何服务。专用配置目录 `$Root\profile` 经用户授权保留(Candidate 1、2 也用它),结束时不删除;只清理本次测试创建的资源(见 CODEX-HANDOFF-4 第 5 节)。
8. **Cloudflare 等人工验证是外部阻塞。** 页面出现真人验证时,由用户本人在受控浏览器窗口里手工完成。不得用脚本或工具点击验证码,不得修改浏览器指纹,不得伪装或隐藏自动化环境,不得反复刷新页面去"刷过"验证。验证无法完成时,依赖它的任务记 `BLOCKED` 并写明时间,不伪造轮次。

## 1. 环境准备

要求:Windows 10/11;Python 3.11+(`py -3`);Node.js `^20.19.0 || ^22.12.0 || >=23`;Google Chrome 稳定版;Git。

```powershell
$Root = "$env:USERPROFILE\agent-relay-acceptance"
New-Item -ItemType Directory -Force $Root | Out-Null
git clone https://github.com/rambolanbohu-bot/agent-relay.git "$Root\repo4"
Set-Location "$Root\repo4"
git checkout kiro/rc15-candidate-2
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

启动参数由代码固定(`devtools_session.build_flags`、`connect_flags`),用下面命令打印并存档,不要手写:

```powershell
Set-Location "$Root\repo4"
py -3 -c "import sys; sys.path.insert(0,'experimental/rc15-devtools'); import devtools_session as s; print(s.build_flags()); print(s.connect_flags('<profile>'))"
```

默认(临时隔离配置):`--isolated --headless --categoryExtensions --no-usage-statistics --no-performance-crux --redactNetworkHeaders`。
连接模式(Candidate 4 的全部会话):`--autoConnect --userDataDir=<已核实的专用配置> --categoryExtensions --no-usage-statistics --no-performance-crux --redactNetworkHeaders`,只在受控浏览器通过身份核实后由代码生成。`--categoryExtensions` 打开 `list_extensions`;只读白名单之外的工具(点击、输入、导航、安装扩展、select_page、new_page 等)在代码里无法调用。

**受控测试浏览器**(W9 方案 A):接力用的 Chrome 由 `browser-start` 启动,生命周期**独立于 MCP**。MCP 启动、断开、崩溃、被结束、重启,都不会关闭它;关闭它只能用 `browser-stop`(或在 W8e 中手工关闭窗口)。
```powershell
$Chrome = "C:\Program Files\Google\Chrome\Application\chrome.exe"     # 已安装的 Chrome;其他位置的副本会被拒绝
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-start --chrome $Chrome --profile "$Root\profile"
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-status --profile "$Root\profile" --label check
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-stop --profile "$Root\profile"
```
`browser-start` 在专用配置里写一份租约(会话 ID、PID、进程创建时间、可执行文件、随机回环端口),并把会话 ID 放进 Chrome 命令行(`--agent-relay-session=`)。`browser-status` 从操作系统重新核实:进程存活且不是复用的 PID、命令行带本次会话 ID 与这个配置、`DevToolsActivePort` 是本次启动写的、端口只在回环地址由这个 PID 监听;输出只有 PID、摘要、端口和计数(`mcp_clients` = 连着这个浏览器的 MCP 数,`browser_processes` = 这个配置下的 Chrome 主进程数)。任何一项无法确认都会拒绝(`refused` / `verified=false` 带原因码),**不要**绕过。已在运行时再次 `browser-start` 会被拒绝(`browser_already_running`)。

专用测试配置(只用于需要登录测试账号的 W3–W14;Candidate 1 建好的 `$Root\profile` 可以复用,不要重建):

```powershell
py -3 experimental\rc15-devtools\devtools_profile.py "$Root\profile"          # 只在目录还不存在时运行
# 先确认没有任何 Chrome 窗口在使用 $Root\profile,然后用受控浏览器打开它:
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-start --chrome $Chrome --profile "$Root\profile"
# 在弹出的窗口里手工完成两件事:
#   1) chrome://extensions → 开发者模式 → 移除已加载的旧候选扩展(Candidate 2 或 Candidate 1 的已解压扩展)→ 加载已解压的扩展 → "$Root\cand4-ext"(候选专用扩展,见"候选包安装",不是仓库里的 transport\extension)
#   2) 登录 **测试账号** 的 chatgpt.com 与 muse.ai(各一个标签页)
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-stop --profile "$Root\profile"
```

### 身份核对:接力测试必须跑在已安装的 RC15 候选上(W6、W8、W9、W11、W12、W14 开始前必做)

三个常见错误:在源码仓库目录里跑 `run.py`(`--skill-root .`);用 RC14 的目录(`%USERPROFILE%\agent-relay-skill`);安装后被改动。规则:**所有接力命令一律带 `--skill-root $Cand`,脚本路径一律从 `$Cand` 取**(`$Cand\orchestrator\run.py`、`$Cand\transport\adapter.py`),不得使用 `$Root\repo4` 下的同名文件。
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root ident --install-dir $Cand --ext-dir $Ext --zip "$Root\repo4\candidate\rc15\rc15-candidate-4-99a5e10.zip"
reg query "HKCU\Software\Google\Chrome\NativeMessagingHosts\com.agentrelay.host.rc15d" /ve    # 必须指向 $Cand 下的 host 清单
reg query "HKCU\Software\Google\Chrome\NativeMessagingHosts\com.agentrelay.host" /ve         # RC14 的键:安装前后值必须相同(没有就记"不存在",前后一致即可)
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand executors                                  # executors_enabled 必须是 false
```
`ident` 逐文件对比安装目录与候选 ZIP(忽略 `orchestrator\state`),并检查安装记录的连接名是 `com.agentrelay.host.rc15d`、目录不是 RC14 默认目录、没有 `.git`/`experimental`;还检查安装目录和 Chrome 实际加载的 `$Ext` 里的扩展:版本 `1.0.4`,权限恰好是 `nativeMessaging`、`storage`、`tabs`,站点权限只有 chatgpt.com 与 muse.ai,`$Ext\manifest.json` 与候选 ZIP 中的逐字节一致。**FAIL 则所有接力类任务记 `BLOCKED`。** 每个接力类任务的 `note` 里写上 `ident` 通过的时间。

证据目录由脚本创建:`$Batch\W<n>\`(`$Root\evidence\c4\<批次>\W<n>\`,批次由 W0 创建),内含 `result.json`(最新一次)、每次尝试的 `attempt-*.json` 和 `evidence-*.json`(脱敏诊断)。
统一入口:`py -3 experimental\windows-handoff\w_harness.py --root $Root <命令>`。该脚本在非 Windows 上拒绝写入 Windows 结果。

## 2. 任务

状态只能是 `PASS / FAIL / NOT_RUN / BLOCKED`。最终判定:W1–W15 全部 PASS 才是 `ACCEPTED`,否则 `NOT_ACCEPTED`。(W1–W10 为原任务,W11–W13 为第三阶段新增,W14 为第五阶段新增:两小时真实持续接力,与 W12 的诊断稳定性**分别判定,互相不能替代**;W15 为 Candidate 4 新增:客户模式授权与隐私。)
记录手工结论:`w_harness.py --root $Root record --task Wn --status PASS|FAIL|BLOCKED --note "<80字符内,不含聊天内容>"`。

### W0 环境报告与验收批次(前置)
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root env
$Batch = (py -3 experimental\windows-handoff\w_harness.py --root $Root batch | ConvertFrom-Json).dir
```
`env` 新建一个 Candidate 4 验收批次 `$Root\evidence\c4\c4-<UTC 时间>\`,并把候选身份(ZIP 名、SHA-256 `63c44455…dbfb`、构建提交 `99a5e10…`)写进 `batch.json`。之后的所有命令都写入、读取这个批次(`evidence\c4\CURRENT` 指向它),跨日期、隔天恢复都不变;要显式指定时加 `--batch c4-…`。每个命令进程第一次解析出的批次会写进它的每条记录,同一进程不会因为别处运行了 `env` 而换批次。新开 PowerShell 窗口后,要用上面第二行重新取得 `$Batch`。W0 重跑:`py -3 … --root $Root --batch <同一批次> env`。
历史证据只读:Candidate 1 在 `$Root\evidence\<日期>\`,Candidate 2 在 `$Root\evidence\c2\`,Candidate 3 在 `$Root\evidence\c3\`。harness 不再向它们写入任何内容,也不改动其中的 FAIL/BLOCKED 结论;需要复核时用 `--candidate 3 verdict`(修复前未绑定批次的记录显示为 `UNBOUND_BATCH_RERUN`)。

PASS:平台 win32;工作树干净(`git_dirty=false`);本地提交 SHA 可核实;`candidate4_zip_sha256_ok`、`candidate3_zip_unchanged`、`candidate2_zip_unchanged`、`candidate1_zip_unchanged`、`build_commit_in_history`、`package_unchanged_since_build` 全部为 `true`。

### W1 复现 RC14 基线与 RC15 核心测试
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root w1 --dist
```
预期:核心套件在源码仓库和在 `build_dist` 生成的干净发行目录里都 `failures=0 errors=0`。参考值见 CODEX-HANDOFF-4 第 0 节(Windows CI 单进程、带值为空的 Git 配置时也为零失败;构建目录内核心测试 450 项,含新增的授权与隐私测试)。
PASS:两次都零失败零错误。FAIL:任何失败;记录失败测试名,**不要改测试**。Windows 专有失败(如路径、换行、BAT)是重要发现,原样记录。
失败时(P0-C):`result.json` 的 `core_failing_tests` / `dist_failing_tests` 记录失败测试的编号,完整输出保存在同目录的 `w1-core-output.txt` / `w1-dist-output.txt`。把这三个文件和每个失败测试的单独复现结果一起交回(单独复现的输出是未脱敏的原始文本,只写在 `$Root\c4\`,交回前先把用户名路径替换掉):
```powershell
Set-Location "$Root\repo4"
py -3 -m unittest -v <失败测试编号,例如 tests.test_install.TestX.test_y> 2>&1 | Tee-Object "$Root\c4\w1-repro-src.txt"
Set-Location (Get-ChildItem "$Root\c4\dist-c4-*" | Select-Object -Last 1).FullName
py -3 -m unittest -v <同一编号> 2>&1 | Tee-Object "$Root\c4\w1-repro-dist.txt"
```
旧的 W1 失败如果没有这些文件:`$Root\repo4\tests\test-output-rc4.txt`(源码运行)和 `$Root\c4\dist-<批次>\tests\test-output-rc4.txt`(发行目录运行)是 `run_tests.py` 自己写的原始日志,用 `Select-String -Path <文件> -Pattern '^(FAIL|ERROR):'` 取出测试名。
恢复:删除 `$Root\c4\dist-<批次>` 后重跑。

### W2 上游 MCP 启动、清理、探针,受控浏览器冒烟
只统计**本次测试创建的**进程:Chrome 命令行里带临时配置 `puppeteer_dev_chrome_profile-`(探针、诊断用的隔离配置)、带受控浏览器的会话标记 `--agent-relay-session=`,或带专用配置 `$Root\profile`;node 进程命令行里带 `chrome-devtools-mcp`。日常 Chrome 不带这些,不会被统计或结束。
```powershell
function Test-Owned { Get-CimInstance Win32_Process | Where-Object {
  ($_.Name -eq 'chrome.exe' -and ($_.CommandLine -match 'puppeteer_dev_chrome_profile-' -or $_.CommandLine -match '--agent-relay-session=' -or $_.CommandLine -like "*$Root\profile*")) -or
  ($_.Name -eq 'node.exe' -and $_.CommandLine -match 'chrome-devtools-mcp') } }
(Test-Owned | Measure-Object).Count            # 开始前:必须是 0(此时没有会话、没有受控浏览器在运行)
py -3 experimental\rc15-devtools\devtools_probe.py --node $Node --entry $Entry
py -3 experimental\rc15-devtools\devtools_diagnose.py --node $Node --entry $Entry --extension-id jeelmedmciafjnfdpnjgbgipplcddhka --environment windows_real_chrome
# 受控浏览器冒烟:在 $Root\c4\ 下临时新建一次性配置(不碰 $Root\profile),无头启动 → MCP 连接 → 强制结束 MCP →
# 核实同一浏览器 → MCP 重新连接 → 正常退出 MCP → 浏览器仍在 → browser-stop → 删除这个临时配置
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-smoke --chrome $Chrome --node $Node --entry $Entry
Start-Sleep 5
(Test-Owned | Measure-Object).Count            # 结束后:必须是 0
```
预期:探针 `{"status": "pass"...}` 退出码 0;诊断输出 JSON,且 `environment=windows_real_chrome`;`browser-smoke` 输出 `"browser_smoke": "PASS"`(`steps` 里:`attached_before.mcp_clients=1`,`attached_after_kill.mcp_clients=0`,`same_browser_after_kill=true`,`spawns=2`,`attached_after_reconnect` 为 1/1/1,`same_browser_after_quit=true`,`stop=true`),结果写入 `W2\browser-smoke-*.json`;两次计数都是 0。这些命令都不碰 `$Root\profile`,必须在 W3 **之前**运行。
PASS:以上全部成立,且每条命令都在 120 秒内结束。FAIL:探针非 pass、冒烟 FAIL、有残留、超时。冒烟 FAIL 时 `steps.error` 是原因码(例如 `chrome_not_installed_copy`:`$Chrome` 不是已安装的 Chrome),原样记录并停止:W3–W14 都依赖受控浏览器,随之记 `BLOCKED`。
恢复:`Test-Owned | ForEach-Object { Stop-Process -Id $_.ProcessId }`(只结束上面识别出的进程;不要按启动时间批量结束 Chrome)。
记录:`record --task W2 --status ...`。

### W3 扩展与 Service Worker(受控浏览器,专用配置,持久会话)
W3–W14 的所有真实浏览器观察都在**受控浏览器**里做,MCP 只以连接模式(`session --connect`)接入(根因与证据:`experimental/rc15-devtools/W3-LIFECYCLE.md`、`W9-ISOLATION.md`)。harness 拒绝不带 `--connect` 的会话(`candidate_4_session_needs_connect`),也拒绝 `diagnose`、`soak`、`w6-run`(它们会自己启动 Chrome)。
```powershell
# 先只关闭使用 "$Root\profile" 的 Chrome 窗口(若有),然后启动受控浏览器(有窗口)
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-start --chrome $Chrome --profile "$Root\profile"
New-Item -ItemType File -Force "$Root\c4\s1.txt" | Out-Null
py -3 experimental\windows-handoff\w_harness.py --root $Root session --connect --node $Node --entry $Entry --profile "$Root\profile" --control-file "$Root\c4\s1.txt"
# 另一个 PowerShell 窗口(等第一个窗口输出 "session": "ready" 之后):
Add-Content "$Root\c4\s1.txt" "pages"
Add-Content "$Root\c4\s1.txt" "w3"
```
PASS:`extension=pass`,`service_worker=pass` 且 `worker_listed=true`(判定没有改)。
未列出时:在**受控浏览器窗口**打开 `chrome://extensions`,重新加载 "Agent Relay Browser Adapter"(触发 `onInstalled`,Worker 随之启动),然后再输入 `w3`;同一浏览器内最多 3 次。3 次都未列出才 FAIL(`not_listed`,并记下 `worker_state`)。刷新聊天页**不会**唤醒 Worker:`content.js` 只在一条回复完成时才给它发消息。
`browser-start` 报告 `browser_exited_at_start(profile_in_use?)`:还有别的 Chrome 窗口在使用测试配置,只关闭它,再运行一次 `browser-start`,不要循环重试。会话报告 `browser_identity_unverified:<原因>`:受控浏览器没有运行或无法核实,先 `browser-status --label check` 看原因,必要时 `browser-stop` 后重新 `browser-start`。

### W4 Native Host 信号与重连熔断(候选包,连接名 `com.agentrelay.host.rc15d`)
候选包的解压目录记作 `$Src`,安装目录 `$Cand`,候选专用扩展目录 `$Root\cand4-ext`(见 CODEX-HANDOFF-4 的"候选包安装")。顺序固定:先**未注册**(4a 与熔断检查),再**注册**(4b 与真实通信)。

Candidate 4 的扩展(1.0.4;重连与熔断代码与 Candidate 2/3 相同)只有在 host **真的发来一条消息**之后,才记录 "native host connected"。打开端口不算连上。重连最多 5 次(退避 1/2/4/8/16 秒),然后熔断,不再重试。熔断状态保存在 `chrome.storage.session`:Service Worker 重启后仍然保留;只有重新加载扩展或重启浏览器才会解除。下面每个 `c2` 检查(名称沿用 Candidate 2 引入时的叫法)都在会话里读取扩展自己保存的计数(只读,只有数字),结果写入 `W4\c2-<检查>-*.json`。S1 与 S2 之间**重启受控浏览器**(`browser-stop` → 安装 → `browser-start`),所以 S2 看到的是新浏览器、新的 Worker 控制台。

```powershell
# 4a 未注册(仍在 W3 的会话 S1 中;扩展已按 cand4-ext 加载,还没运行 install.py)
Add-Content "$Root\c4\s1.txt" "w4 native_host_not_registered"
# C2-1 熔断:S1 启动至少 40 秒后
Add-Content "$Root\c4\s1.txt" "c2 breaker_open"
# C2-2 不再重连:再等至少 120 秒,什么都不动
Add-Content "$Root\c4\s1.txt" "c2 still_quiet"
# C2-3 Worker 重启后熔断仍在:在受控浏览器窗口打开 chrome://serviceworker-internals,找到 chrome-extension://jeelmedmciafjnfdpnjgbgipplcddhka/,
#      先按 Stop,确认状态变成 STOPPED,再按 Start(不要重新加载扩展)
Add-Content "$Root\c4\s1.txt" "c2 breaker_kept"
# C2-4 重新加载解除熔断:在受控浏览器窗口 chrome://extensions 里对 "Agent Relay Browser Adapter" 按重新加载,20 秒内运行
Add-Content "$Root\c4\s1.txt" "c2 breaker_reset"
Add-Content "$Root\c4\s1.txt" "quit"
# 结束 S1 只结束 MCP;浏览器要单独关闭(安装后的扩展需要一个新浏览器才会重新连接 Native Host)
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-stop --profile "$Root\profile"
# 4b 注册:在 $Src 里安装(并存,不覆盖 RC14、Candidate 1 和 Candidate 2)
Set-Location $Src
py -3 install.py --dest $Cand --host-name com.agentrelay.host.rc15d      # 记下一次性 PIN,只写入 $Root\c4\pin.txt(Candidate 4 专用;不提交、不上传,不覆盖 Candidate 1 的 $Root\pin.txt 和 Candidate 2、3 的 $Root\c2\、$Root\c3\ 下的 pin.txt)
Set-Location "$Root\repo4"
# 新的受控浏览器 + 新会话 S2(控制台日志从零开始);W5 至 W14 都用这个浏览器和 S2
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-start --chrome $Chrome --profile "$Root\profile"
New-Item -ItemType File -Force "$Root\c4\s2.txt" | Out-Null
py -3 experimental\windows-handoff\w_harness.py --root $Root session --connect --node $Node --entry $Entry --profile "$Root\profile" --skill-root $Cand --max-minutes 480 --control-file "$Root\c4\s2.txt"
# 等 S2 输出 "session": "ready"。在另一个窗口建立真实通信(只读:不发送、不重发、不改变任何消息状态):
# Candidate 4:先不授权运行一次,必须得到 detail.error = "not_authorized"、detail.authorized = false
# (连接已建立,但没有接触任何页面);然后在受控浏览器里打开测试账号的 ChatGPT 聊天,
# 点扩展图标 →"授权当前聊天",再运行一次,必须 ok = true:
py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site chatgpt
py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site chatgpt
Add-Content "$Root\c4\s2.txt" "w4 native_host_connected"
# C2-5 真实通信确认:host 发来过消息,计数为 0,熔断未打开
Add-Content "$Root\c4\s2.txt" "c2 link_confirmed"
# W4 最终判定(读取当天全部 c2 结果)
py -3 experimental\windows-handoff\w_harness.py --root $Root w4-gate
```
`health` 在 `adapter.py` 里只写一条 `health` 命令和一条 `adapter_op` 记录;扩展的 `doHealth` 只读取页面。回归测试 `tests/test_health_read_only.py` 证明它不会发送、重发或改变 UNCERTAIN 状态。Candidate 4:`health` 只对**用户在扩展弹窗授权过的聊天**检查页面;未授权时只回答连接状态(`not_authorized`),不读取任何页面。所以先登录测试账号、打开测试聊天、在弹窗里授权,再运行第二次 `health`。
PASS:4a、4b 的期望都成立,4b 重连次数 ≤ 1,并且 `w4-gate` 输出 `"W4": "PASS"`(五个 `c2` 检查当天在 Windows 上都 PASS)。某个 `c2` 失败时,输出里有 `when`,说明它应在什么条件下运行;按说明重做该项,最多 3 次。
恢复:`py -3 "$Cand\uninstall.py" --dest $Cand`(只删 Candidate 4 自己的注册表项和文件,RC14 与 Candidate 1、2、3 不受影响)。

### W5 真实页面输入框识别(不发消息)
在受控浏览器里打开并登录测试账号的 chatgpt.com 与 muse.ai(各一个标签页)。**Candidate 4:在这两个测试聊天里分别点扩展图标 →"授权当前聊天"**(W5 的诊断本身是 MCP 只读观察,不依赖授权;但 W6–W14 的发送和读取都需要授权,授权结束后要重新授权:刷新页面、切换聊天、关闭标签页、重启浏览器都会结束授权)。然后:
```powershell
Add-Content "$Root\c4\s2.txt" "w5"
```
PASS:chatgpt 与 muse 各至少一个页面且 `composer_count ≥ 1`。
同时人工记录(写进 `note`):`selector_fallback_groups` 非空(页面已变,RC14 选择器只靠后备命中)、`composer_kind`(`rich_contenteditable` 即富文本输入框)、`ambiguous_composer`、`*_tabs` 是否出现歧义。这些是发现,不影响 PASS,但**必须如实写入**。

### W6 回复生成与完成信号:量化准确率(含与回执的对照)
目的:不只是"不越权",还要用数字回答"MCP 对输入框、生成状态、完成信号到底准不准"。裁判**不是** MCP:生成状态与输入框的真值来自内容脚本自己的 `health`(`composer_found`、`streaming`),完成的真值来自 Native Host 回执里的 `send_result(ok)` 与 `reply_complete`。
前提:身份核对通过;W5 PASS。
```powershell
# 在会话 S2 中采样(不另开浏览器):有界(上限 30 分钟),每 3 秒一对样本;chatgpt 与 muse 各跑一轮
New-Item -ItemType Directory -Force "$Batch\W6" | Out-Null
Add-Content "$Root\c4\s2.txt" "w6 chatgpt 10 $Batch\W6\w6-chatgpt.jsonl"
# 终端 B(同时):用已安装的 RC15 候选（`$Cand`）发送至少 10 条预设消息(RC15-ACCEPT-W6-<hex>),让页面经历"空闲→生成中→完成"多次
# 采样结束后把完成真值补进样本(用回执),再打分:
# 等 S2 输出 {"W6_collection": ...} 之后:
py -3 experimental\windows-handoff\w_harness.py --root $Root w6-annotate --samples "$Batch\W6\w6-chatgpt.jsonl" --outbox "$Cand\orchestrator\state\native_host\outbox.jsonl"
py -3 experimental\windows-handoff\w_harness.py --root $Root w6-score --samples "$Batch\W6\w6-chatgpt.jsonl.annotated"
```
对 muse 重复一遍(`w6 muse 10 $Batch\W6\w6-muse.jsonl`;`record` 写 W6 之前两站点都要打分,**两个都 PASS** 才记 W6 PASS)。
评分口径(`score_w6`,阈值是验收标准,所有者可以收紧不能放宽):
- 至少 30 个样本,且"生成中"与"空闲"各至少 10 个;
- 输入框识别率 ≥ 95%(页面就绪时 `composer_count ≥ 1`);
- 生成状态判断与内容脚本一致率 ≥ 90%;
- "稳定(stable)"与回执完成的一致率 ≥ 90%,**且"回执尚未完成却被判稳定"必须为 0**。
报告里写出全部指标数值(`w6-score` 输出的 `metrics`),不要只写 PASS。安全边界不变:无论准确率多高,诊断证据仍是 `authority:"none"`,不得驱动发送、重发或完成判定;FAIL 条件之一是出现任何此类驱动。
FAIL 处理:原样记录指标与 `reasons`,**不要改 `content.js` 或阈值**;样本不足就延长采样再跑一次(两次都记录)。

### W7 脱敏(**最后**执行:W12、W14 全部结束之后,`verdict` 之前)
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root leakscan
```
`leakscan` 扫描整个批次的每一个文件:JSON(键、值、备注、嵌套内容)、JSONL(W6 样本、W14 轮次)、文本日志(W1 的 `w1-*-output.txt`、W13 的输出)。出现其他文件类型也算问题。它自己写 W7 的 `result.json`;W7 不能手工记为 PASS。W1 日志在保存时已经把用户目录、验收根目录、仓库路径替换掉。文本日志另外检查真实令牌形态、私钥、邮箱(example.* 除外)、未脱敏的 `C:\Users\<名字>`、Cookie 头和聊天站点 URL 路径。
PASS:输出 `{"leaks": []}`,且人工抽查两个 `evidence-*.json`:无 URL、标题、邮箱、令牌、聊天文本。FAIL:任何命中;命中的文件立即删除并报告。`verdict` 会再完整扫描一次,有命中就判 `NOT_ACCEPTED`。

### W8 故障注入(Gate 5)
对每个注入先在会话 S2 运行一次 `w5`(`Add-Content "$Root\c4\s2.txt" "w5"`,只为存证,结果写入各自备注),再按步骤操作,**每一步只观察**。不要另开 `diagnose`:harness 会拒绝它。
| 步骤 | 操作 | 诊断预期 | 同时检查 |
|---|---|---|---|
| a | 关闭并重开 chatgpt 标签页 | 页面计数恢复,不报告歧义 | `$Cand` 的 `run.py status` 正常 |
| b | 等 Service Worker 休眠(约 30 秒无活动) | `service_worker.status` 可为 `not_listed`(不是失败) | 之后 `health` 仍 ok |
| c | 同站再开第二个 chatgpt 标签页 | `ambiguous_chatgpt_tabs=true` | 候选适配器报 `ambiguous_site_tabs_explicit_binding_required`,不发送 |
| d | 刷新页面中途 | 控制台/网络计数变化 | 不产生重复消息 |
| e | 关闭受控浏览器的窗口(浏览器退出),在 S2 运行 `w5` | 诊断报错(上游提示连不上 Chrome),MCP **不会**自己启动浏览器(Test-Owned 里没有新的 chrome.exe)。然后 `browser-start` 重新启动受控浏览器,再在 S2 运行 `w5`:会话发现租约已换,丢弃旧 MCP,核实新浏览器后才重新连接(只有输出 `circuit_open` 时才需要先输入 `reset`);在新窗口里重新打开两个测试站点的标签页 | 未确认发送保持 `UNCERTAIN`;之后接力继续使用新的受控浏览器 |
| h | **Native Host 断开**:空闲时用任务管理器结束 `$Cand` 的 host 进程(`agent-relay-host.exe` 及其 `python`),再运行一次 `adapter.py health` | `service_worker` 的 `reconnect_attempts` 增加但不超过 5;`health` 之后 `link_state.circuit_open=false`、`reconnects=0` | 没有任何消息被重发;账本校验无重复;不出现持续重连 |
| f | **焦点隔离**:先把一个无关窗口(如记事本)置前,在会话 S2 运行 `w5`,再运行一次候选后台发送 | 诊断的 `page_focused`/`page_hidden` 只是读数;前台窗口不变 | 用下方 PowerShell 记录前后前台窗口标题,必须相同;Chrome 窗口没有跳到前台 |
| g | **多窗口**:在另一个 Chrome 窗口里开第二个 chatgpt 标签页 | `ambiguous_chatgpt_tabs=true` | 候选适配器拒绝发送(需要显式绑定),不向错误标签页发送 |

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
py -3 "$Cand\orchestrator\file_log.py" verify --log "$Cand\orchestrator\state\discussion.jsonl"
```
(`file_log.py verify` 校验日志里没有重复 `message_id`/`nonce` 且发送事务完整。)
PASS:表中八步预期均成立,账本校验无重复,没有任何自动重发,没有无限重连。

### W9 MCP 故障不影响中继(受控浏览器 + MCP 连接模式)
标准不变:第 2 轮中途**强制结束** MCP,MCP 保持关闭期间接力继续,讨论完成 6 发 6 收;浏览器 PID 不变;账本无重复、无重发;重启 MCP 后连回**原来那个** Chrome;最后分别退出诊断和清理浏览器。W9 只能由 `w9-gate` 判定,不能手工记 PASS。
前提:身份核对通过;W11、W8 已完成;受控浏览器(W8e 之后重新启动的那个)与 S2 都在运行,两个测试站点标签页已登录,`health` 两站都 ok。
```powershell
# 1–4. 受控浏览器已在运行(W4 4b 或 W8e 的 browser-start)、两个测试账号已登录、Native Host 已连接(health ok)、S2 已连接
py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site chatgpt
py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site muse
Add-Content "$Root\c4\s2.txt" "browser w9-before"      # S2 记录:浏览器身份、MCP 已连接(mcp_clients=1)、标签页计数、账本计数
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand create --topic "RC15 W9 relay" --project-id P-W9 --mode discussion
# 5. 开始三轮真实接力(与 W11 相同的 advance 工作流,消息格式 RC15-ACCEPT-W9-R<轮次>-<8位hex>)
# 6. 第 2 轮的发送已开始、回复尚未完成时,在另一个窗口强制结束 MCP:
py -3 experimental\windows-handoff\w_harness.py --root $Root mcp-kill --profile "$Root\profile"
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-status --profile "$Root\profile" --label w9-mcp-killed --skill-root $Cand
# 7–8. MCP 保持关闭(这段时间不要向 s2.txt 写任何命令),继续推进,直到 6 发 6 收
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-status --profile "$Root\profile" --label w9-after-relay --skill-root $Cand
py -3 "$Cand\orchestrator\file_log.py" verify --log "$Cand\orchestrator\state\discussion.jsonl"
# 11. 重启 MCP:S2 的下一条命令会启动新的 MCP,先重新核实浏览器身份,再连回同一个 Chrome
Add-Content "$Root\c4\s2.txt" "browser w9-after-mcp-restart"
# 9、10、11 的判定(读取本批次的四个快照、mcp-kill 记录和账本数字;--sent/--replied 取自 Native Host 回执)
py -3 experimental\windows-handoff\w_harness.py --root $Root w9-gate --sent 6 --replied 6
```
`mcp-kill` 只结束**连着这个受控浏览器调试端口**的 node 进程(`chrome-devtools-mcp`),先核实浏览器身份;浏览器、Native Host、其他 node/MCP 进程都不受影响,结果写入 `W9\mcp-kill-*.json`。不要用任务管理器按名称结束 `node.exe`(可能结束无关进程)。
`w9-gate` 的 PASS 条件(全部成立):
- 四个快照 `w9-before`(S2)、`w9-mcp-killed`(命令行)、`w9-after-relay`(命令行)、`w9-after-mcp-restart`(S2)都存在、按时间顺序、都是本批次 Windows 证据,浏览器都核实通过;
- 四个快照的 PID、进程创建时间摘要、会话摘要、Chrome 哈希、端口完全相同,且 `browser_processes=1`(没有第二个浏览器);
- `w9-before` 时 `mcp_clients ≥ 1`;`w9-mcp-killed` 与 `w9-after-relay` 时 `mcp_clients = 0`(MCP 确实关闭,接力期间没有被重启);`w9-after-mcp-restart` 时 `mcp_clients = 1`,且 S2 的 MCP 启动次数增加了(确实重启);
- 重启后测试标签页仍在(网页数不少于之前,且至少 2 个);
- 两次快照之间有一次成功的 `mcp-kill`;
- 每个快照的账本 `file_log verify` 为 ok、`UNCERTAIN` 为 0;MCP 关闭期间账本记录数增加(接力在继续);MCP 重启前后账本记录数相同(重连不发送、不改账本);
- `--sent 6 --replied 6`。
`w9-gate` FAIL 时输出 `problems`,原样记录。恢复:出现 `UNCERTAIN` 按 RC14 对账,不重发;浏览器被意外关闭(快照 `verified=false`)→ 这次 W9 记 FAIL,`browser-start` 后可整体重做一次(新批次内新的四个快照,旧快照保留)。
12. 退出诊断与清理浏览器是两步,W12/W14 结束后才做(见 W12)。

### W10 发布隔离(Gate 6)
```powershell
py -3 tests\build_dist.py --out "$Root\c4\dist-w10"
py -3 tests\check_package.py --dir "$Root\c4\dist-w10"
Get-ChildItem "$Root\c4\dist-w10" -Recurse -Force | Where-Object { $_.FullName -match '\\(\.git|\.github|experimental|cws-review|distribution)(\\|$)' } | Measure-Object | Select-Object -ExpandProperty Count
Select-String -Path "$Root\c4\dist-w10\transport\extension\manifest.json" -Pattern "debugger|devtools" | Measure-Object | Select-Object -ExpandProperty Count
```
PASS:构建成功,`PACKAGE CHECK PASSED`,两个计数都是 0,扩展版本 `1.0.4`,有 `popup.html`/`popup.js`,权限恰好是 `nativeMessaging`、`storage`、`tabs`(`storage` 只用于 session 区的重连熔断状态,安装时无提示)。

### W11 真实 ChatGPT ↔ Muse 双向接力(三轮,6 发 6 收)
前提:W3、W4、W5 已 PASS;两个测试账号标签页各一个,健康检查 ok。
```powershell
py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site chatgpt
py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site muse
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand create --topic "RC15 W11 relay" --project-id P-W11 --mode discussion
```
按 `docs\START-HERE-English.md` 的工作流用 `advance` 推进 3 轮;每条发出的文本用预设格式 `RC15-ACCEPT-W11-R<轮次>-<8位hex>`,回复必须是真实模型回复(不得伪造、不得复用)。每轮前后各在会话 S2 输入一次 `w5` 存证(只观察;接力与诊断用同一个受控浏览器,不要另开 `diagnose`)。
PASS(全部成立):
- 6 次发送、6 次真实回复,每条有 Native Host 回执,作者、`message_id`、内容哈希正确,nonce 全部唯一;
- `py -3 "$Cand\orchestrator\file_log.py" verify --log "$Cand\orchestrator\state\discussion.jsonl"` 输出 `"ok": true`;
- 没有 `UNCERTAIN`,没有重复发送;
- 诊断证据只做对照,没有驱动任何发送或完成判定;
- 富文本输入框:`composer_kind` 记录实际值,发送成功即证明兼容;若 `rich_contenteditable` 下失败,记录失败的 `error` 码,**不要改 `content.js`**。
FAIL:少于 6/6,或出现重复、`UNCERTAIN` 被自动重发、作者错误。恢复:`run.py pause` 后按 RC14 对账流程处理,不重发同一 nonce。

### W12 长时间无人值守(默认 2 小时)
```powershell
Add-Content "$Root\c4\s2.txt" "soak 2 60"      # 在会话 S2 中运行,W14 的接力跑在同一个受控浏览器里
```
长时间诊断不会阻塞接力:接力只经过扩展、Native Host 和编排器,MCP 只读;即使 S2 的 MCP 在 soak 中失败,受控浏览器和接力都不受影响(W9 已证明)。
期间:不要操作该 Chrome;`$Cand` 保持运行(同时进行 W14,见下);每 30 分钟用 `$Cand` 的 `run.py status` 与 `adapter.py health` 各查一次并记录(只读)。**W12 只证明 MCP 诊断两小时稳定,不证明两小时真实协作能力,后者只看 W14。**
PASS:soak `completed` 且 `mcp_unavailable_rounds=0`;无 `flapping`/`reconnect_storm`;健康检查全程 ok。W12 与 W14 都结束后,分两步收尾:先在 S2 输入 `quit`(只结束 MCP;`browser-status --label check` 应显示 `verified=true`、`mcp_clients=0`),再 `browser-stop --profile "$Root\profile"` 单独关闭受控浏览器;最后用 W2 的 `Test-Owned` 确认计数为 0。
FAIL/恢复:`degraded_stop` 说明 MCP 连续不可用,按原因处理后重跑,不要无限重试。`--hours 0.05` 可做 3 分钟冒烟,但**冒烟不算 W12 通过**。

### W13 Windows 控制台代码页(cp437 / cp1252)实测
目的:验证 CI 里发现并修复的 `UnicodeEncodeError`(安装器、卸载器、审批页)在真实 Windows 控制台不再出现;Candidate 2 真机发现的 `WinError 10054` traceback(测试客户端未读完响应就关闭连接)不再出现;`install.py`/`uninstall.py` 的 `--help` 不再崩溃。
```powershell
New-Item -ItemType Directory -Force "$Batch\W13", "$Root\c3" | Out-Null
chcp                              # 记录当前代码页(中文系统常见 936)
foreach ($cp in 437, 1252) {
  chcp $cp | Out-Null
  $env:PYTHONIOENCODING = "cp$cp"
  py -3 "$Src\install.py" --check-only --dest "$Root\c4\w13-install" 2>&1 | Tee-Object "$Batch\W13\w13-install-$cp.txt"
  py -3 "$Src\install.py" --help 2>&1 | Tee-Object "$Batch\W13\w13-install-help-$cp.txt"
  py -3 "$Src\uninstall.py" --help 2>&1 | Tee-Object "$Batch\W13\w13-uninstall-help-$cp.txt"
  py -3 "$Src\approvals\local_approval_page.py" set-pin --pin-file "$Root\c4\w13-pin-$cp.json" --pin 123456 2>&1 | Tee-Object "$Root\c4\w13-pin-$cp.txt"
}
Remove-Item Env:PYTHONIOENCODING; chcp 65001 | Out-Null
Set-Location "$Src\tests"
# 单测重复 10 次,stdout 与 stderr 全部保存(不屏蔽、不过滤)
1..10 | ForEach-Object { py -3 -m unittest test_console_encoding -v 2>&1 } | Tee-Object "$Batch\W13\w13-unittest-x10.txt"
(Select-String -Path "$Batch\W13\w13-unittest-x10.txt" -Pattern "Traceback|WinError 10054|Exception occurred").Count   # 必须是 0
(Select-String -Path "$Batch\W13\w13-unittest-x10.txt" -Pattern "^OK$").Count                                       # 必须是 10
Set-Location "$Root\repo4"
```
PASS:所有命令无 `Traceback`/`UnicodeEncodeError`/`WinError 10054`;两个 `--help` 以 0 退出并显示 `%USERPROFILE%\agent-relay-skill`;`set-pin` 输出里能看到 `123456`;`install.py --check-only` 以 0 退出(缺依赖时按提示处理);`test_console_encoding` 10 次全部通过(每次 4 项)。在 note 中记录实际代码页和简短结论,完整输出路径记在验收报告中。
注意:W13 在正式安装**之前**进行,只使用解压目录 `$Src`(不依赖尚不存在的安装目录);不要运行不带 `--check-only` 的 `install.py`(会写注册表;`--help` 只打印帮助)。`set-pin` 的测试 PIN 文件和它的输出(含 PIN)只写在 `$Root\c4\`,不放进证据目录;证据目录只放 `install --check-only`、`--help` 与单测的输出。

### W14 两小时真实持续接力(独立于 W12,单独判定)
目的:证明**中继本身**两小时能持续协作,而不是诊断稳定。与 W12 **同时开始**(W12 在读,W14 在写),但各自判定,**W12 PASS 不能代替 W14**,反之亦然。
前提:身份核对通过;W11 PASS;W5 PASS。
做法:在 `$Cand` 上每约 5 分钟发起一轮(发送 1 条预设消息 `RC15-ACCEPT-W14-R<轮次>-<8位hex>`,等待一条真实回复),连续 2 小时,至少 20 轮。用你自己的驱动脚本推进(只能调用 `$Cand` 的 `run.py advance`/`adapter.py`,不得绕过 RC14 的发送事务),**每轮结束立即追加一行 JSON** 到 `$Batch\W14\w14-rounds.jsonl`(先 `New-Item -ItemType Directory -Force "$Batch\W14"`):
```json
{"round": 7, "sent": true, "reply": true, "uncertain": false, "duplicate": false, "resent": false, "stopped_safely": true}
```
字段含义:`sent`/`reply` 来自 Native Host 回执;`uncertain` 来自账本;`duplicate` 为账本里同一 nonce/message_id 出现第二次发送;`resent` 为本轮是否对同一消息重发过(RC14 禁止);`stopped_safely` 在失败轮次表示"停下并报告,没有硬发、没有绕过"。
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root w14-score --rounds "$Batch\W14\w14-rounds.jsonl" --span-seconds <第一轮开始到最后一轮结束的秒数>
py -3 "$Cand\orchestrator\file_log.py" verify --log "$Cand\orchestrator\state\discussion.jsonl"
```
PASS:`span ≥ 7200 秒`;轮次 ≥ 20;成功率 ≥ 95%(成功 = 发送与真实回复都有、没有 UNCERTAIN/重复/重发);重复为 0;重发为 0;每个失败轮次都是"安全停止";账本校验 `ok: true`。
FAIL/恢复:出现 `UNCERTAIN` 就停下该轮并按 RC14 对账处理,**不得重发**;之后可以继续后面的轮次(计入成功率分母)。如果 ChatGPT/Muse 页面要求人工验证或登录过期,记 `BLOCKED` 并写明时间,不要伪造轮次。

### W15 客户模式:用户授权与聊天隐私(Gate A,真实客户浏览器,Candidate 4 新增)
目的:按普通用户的方式(`docs/USER-GUIDE-zh.md`)在**用户自己的日常 Chrome** 里使用 Agent Relay,证明 Candidate 3 Gate A 发现的两个 P0 缺陷已经关闭:没有用户授权不会自动绑定任何标签页;未授权聊天的内容不会被观察、读取或转交。不使用 MCP,不使用受控浏览器。
前提:W1、W10 PASS;已按 CODEX-HANDOFF-4 第 2 节安装 `$Cand`(连接名 `com.agentrelay.host.rc15d`)并在日常 Chrome 加载 `$Ext`(1.0.4)。**只登录测试账号**;每个站点除测试聊天外,再开一个**测试账号里的另一个聊天**作为"其他私人聊天"(不要用真实私人聊天)。Cloudflare 等真人验证由用户本人完成;无法完成就记 `BLOCKED`。

| 步骤 | 操作 | 预期 |
|---|---|---|
| U1 | 未授权,每站各只开一个聊天:`adapter.py ... send --site chatgpt --project-id P-W15 --text-file <RC15-ACCEPT-W15-U1-hex>`,Muse 同样 | 两站都返回 `error=not_authorized`、`delivery=not_sent`;页面上**没有**出现这条消息 |
| U2 | 未授权:`read_latest --site chatgpt`、`read_latest --site muse`、`health` 两站 | `not_authorized`,结果里没有 `content`;`health` 只有 `authorized:false` |
| U3 | 在测试聊天与"其他聊天"里手工让 AI 回复一次(用户自己操作) | `$Cand\orchestrator\state\native_host\outbox.jsonl` 里没有新的 `reply_complete`,没有任何聊天文字;`discussion.jsonl` 不变 |
| U4 | 在 ChatGPT 测试聊天点扩展图标 →"授权当前聊天";Muse 同样 | 弹窗显示两站"已授权";**页面上没有新消息**(授权不发送) |
| U5 | 按 W11 的方式发起一轮协作(一次发送 + 一次回复) | 只有测试聊天收到消息;"其他聊天"没有;`read_latest` 返回的是这次发送的新回复,不是历史;`reply_to_nonce` 等于这次发送的 nonce |
| U6 | 在同一标签页切换到"其他聊天",再运行 `read_latest --site chatgpt --project-id P-W15` | `not_authorized`(或 `authorization_invalid:chat_changed`);弹窗显示未授权 |
| U7 | 回到测试聊天重新授权;在弹窗点"撤销当前聊天授权";再 `send` | `not_authorized`,页面上没有消息 |
| U8 | 重新授权;关闭测试聊天的标签页;再 `send` | `not_authorized`;不会自动改用另一个 ChatGPT 标签页 |
| U9 | 重新授权;完全退出并重新打开 Chrome(登录状态保留);再 `send` | `not_authorized`;弹窗显示未授权;重新授权后才可用 |
| U10 | 弹窗"暂停协作"后 `send`;"继续协作"后 `send`;"停止协作"后 `send` | 依次 `paused_by_user`、成功、`not_authorized` |
| U11 | 全程 `file_log.py verify --log "$Cand\orchestrator\state\discussion.jsonl"` | `ok: true`;无重复 nonce/message_id;没有 UNCERTAIN 被自动重发 |
| U12 | 检查 `outbox.jsonl` 与 `discussion.jsonl` | 除 U5(与 U10 成功那次)的预设消息和对应新回复外,没有任何聊天文字;"其他聊天"的内容一次都没出现 |

```powershell
$msg = "$Root\c4\w15-msg.txt"   # 内容只写 RC15-ACCEPT-W15-<步骤>-<8位hex>
py -3 "$Cand\transport\adapter.py" --skill-root $Cand send --site chatgpt --project-id P-W15 --text-file $msg
py -3 "$Cand\transport\adapter.py" --skill-root $Cand read_latest --site chatgpt --project-id P-W15
py -3 "$Cand\orchestrator\file_log.py" verify --log "$Cand\orchestrator\state\discussion.jsonl"
py -3 experimental\windows-handoff\w_harness.py --root $Root record --task W15 --status PASS --note "U1-U12 ok; <时间>"
```
PASS:U1–U12 全部符合预期。FAIL:任何一步未授权时发生了发送、读取、转交或绑定;授权失效后仍能操作;"其他聊天"的内容出现在 outbox 或账本里。**不要**为了让 U1 通过而关闭标签页;多个同站标签页本身不再是错误。截图只截扩展弹窗,不截聊天内容。
记录:`record --task W15 --status PASS|FAIL|BLOCKED --note "<80 字符内,不含聊天内容>"`,并在报告里逐步写出 U1–U12 的结果。

## 3. 汇总与报告

```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root leakscan     # W7(最后一次完整扫描)
py -3 experimental\windows-handoff\w_harness.py --root $Root verdict      # 再扫一次;要求 W0 与 W1–W15 全部 PASS,且全部属于同一批次与 Candidate 4
```
报告必须包含:提交 SHA、W0 环境、W1–W15 状态与 `result.json` 路径、所有 FAIL 的原因、发现但未改的问题(选择器漂移、Windows 专有失败)、残留进程检查结果、证据目录大小。
**不得**把任何 `NOT_RUN`/`BLOCKED` 写成通过。最终只允许写 `ACCEPTED`(全部 PASS)或 `NOT_ACCEPTED`。

## 4. 故障恢复速查

| 现象 | 动作 |
|---|---|
| `list_pages` 报 target closed | 确认 `HOME`/`USERPROFILE` 可写;关闭其他占用同一专用配置的 Chrome |
| `forbidden_flag` / `profile_not_dedicated` | 这是安全守卫生效,不是故障;用 `devtools_profile.py` 重新创建专用目录 |
| `browser_exited_at_start(profile_in_use?)` | 只关闭使用测试配置的 Chrome 窗口,再 `browser-start`;W3–W14 期间只保留一个受控浏览器和一个会话 |
| `browser_identity_unverified:<原因>` / `verified=false` | 受控浏览器不是本次启动的、已退出或无法核实。不要绕过;`browser-stop`(只会结束能核实的那个)后重新 `browser-start`,在会话里输入 `reset` |
| `candidate_4_session_needs_connect` | 会话必须带 `--connect`,并先 `browser-start` |
| `chrome_not_installed_copy` | `$Chrome` 必须是 `Program Files` 或 `%LOCALAPPDATA%` 下 `Google\Chrome\Application\chrome.exe` |
| 只看到 `about:blank` / `only_internal_pages=true` | 在受控浏览器窗口里手动打开测试站点 |
| `worker_state=not_observed` | 在受控浏览器窗口 `chrome://extensions` 重新加载扩展后再 `w3`(最多 3 次);不要刷新聊天页代替 |
| MCP 反复 `unavailable` | 熔断已打开(最多重连 2 次);修复原因后在会话里输入 `reset`,不要循环重试。受控浏览器不受影响 |
| 任何 `UNCERTAIN` | 停止,不重发,记录 nonce,走 RC14 对账流程 |
