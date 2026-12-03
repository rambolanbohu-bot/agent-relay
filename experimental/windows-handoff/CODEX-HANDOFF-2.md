# 给 Codex 的任务:Agent Relay RC15 **Candidate 2** Windows 真机最终验收(独立完整任务书)

你是在用户 Windows 电脑上执行验收的 Agent。本文件包含全部背景、顺序、命令、判定标准、恢复方法和证据规则。**不要修改任何源码。** 只执行、记录、报告。发布状态始终是 **HOLD**;你无权批准发布,也不得把任何 GitHub Actions 结果当作本机验收。

## 0. 你要核对的身份信息(不一致就停止并报告)

| 项 | 值 |
|---|---|
| 仓库 | https://github.com/rambolanbohu-bot/agent-relay |
| 分支 | `kiro/rc15-candidate-2`(不是 main) |
| 固定构建提交(所有修复都在这一个提交里) | `b032ad3b6e17150f56525dfa425f2f830e2f4501` |
| 候选包构建提交 | `b032ad3b6e17150f56525dfa425f2f830e2f4501`(与固定构建提交相同) |
| 候选安装包 | `candidate/rc15/rc15-candidate-2-b032ad3.zip`(在上述分支里) |
| 候选安装包 SHA-256 | `3ff3a4525a56ef0ec70585059fa7329d28a7d756391f38f596248c85bbfadb83` |
| Candidate 1(保留,不使用) | `candidate/rc15/rc15-candidate-b156d5b.zip`,SHA-256 `6a1860bad80c42a54740f3a18d165d51faf02e1f641e823177e80a5587338280` |

### 0.1 核对命令
```powershell
$Root = "$env:USERPROFILE\agent-relay-acceptance"          # 可复用 Candidate 1 的验收根目录
git clone --branch kiro/rc15-candidate-2 https://github.com/rambolanbohu-bot/agent-relay.git "$Root\repo2"
Set-Location "$Root\repo2"
git merge-base --is-ancestor b032ad3b6e17150f56525dfa425f2f830e2f4501 HEAD; $LASTEXITCODE        # 必须是 0
git diff --stat b032ad3b6e17150f56525dfa425f2f830e2f4501 HEAD -- executors orchestrator approvals transport install.py uninstall.py tests windows_e2e_test   # 必须无输出
(Get-FileHash "candidate\rc15\rc15-candidate-2-b032ad3.zip" -Algorithm SHA256).Hash        # 必须等于上表(不区分大小写)
(Get-FileHash "candidate\rc15\rc15-candidate-b156d5b.zip" -Algorithm SHA256).Hash   # Candidate 1 原件,必须未变
```
Candidate 2 的全部命令都在这个新检出 `$Root\repo2` 里运行。Candidate 1 的旧检出 `$Root\repo` 原样保留,以便复核它的历史证据;不要在旧检出里运行 Candidate 2 的命令。
任一不符:停止,所有任务记 `BLOCKED`,报告原因。

### 0.2 Candidate 1 的历史结果(只作参考,不能顶替)

| 任务 | Candidate 1 结果 | 对 Candidate 2 |
|---|---|---|
| W0、W2、W3、W10、W13 | PASS | 必须重跑。可以复用环境配置(验收根目录、专用 Chrome 配置、测试账号、固定的 MCP 安装)、测试方法和基线证据 |
| W1 | FAIL:同一进程里的编码测试破坏了值为空的 Git 配置 | 根因已修复(`experimental/P0C-W1-STATUS.md`)。必须重跑,源码与发行目录都要零失败 |
| 其余 | 未完成(依赖未满足,或未开始) | 必须执行 |

Candidate 1 的证据保留在原来的日期目录中。Candidate 2 的结果写在新的日期目录里。两者不得混用,也不得把 Candidate 1 的 PASS 抄成 Candidate 2 的 PASS。

### 0.3 云端已验证的参考(不是 Windows 验收)

GitHub Actions 的 Linux 与 Windows 作业全部成功,其中包括:Windows 上 Python 3.12.10、整个核心套件在一个进程里运行、环境带值为空的 Git 配置(即 Candidate 1 W1 的失败条件),结果零失败。云端无头 Chrome 151 中真实验证过扩展重连:未注册时 5 次后熔断;Worker 重启后熔断仍在;浏览器重启只开始一轮新的 5 次。"在 Windows 上重新加载扩展解除熔断"**只能在真机上验证**(W4 的 C2-4)。

## 1. 测试环境隔离方案(必须遵守)

- 只用**测试账号**。不得登录日常账号。
- 只用**专用 Chrome 配置目录** `$Root\profile`。**不得**使用 `%LOCALAPPDATA%\Google\Chrome\User Data`,不得连接任何已运行的日常 Chrome。
- Candidate 2 安装到 `$Cand = $Root\cand2-install`,Native Host 连接名 `com.agentrelay.host.rc15b`,扩展目录 `$Root\cand2-ext`。**不覆盖** RC14(`com.agentrelay.host`)和 Candidate 1(`com.agentrelay.host.rc15`,`$Root\cand-install`)。
- 两个候选的扩展 ID 相同(`jeelmedmciafjnfdpnjgbgipplcddhka`),同一个 Chrome 配置里同时只能加载其中一个。开始前,在 `$Root\profile` 的 `chrome://extensions` 中移除 Candidate 1 的已解压扩展(`$Root\cand-ext`),再加载 `$Root\cand2-ext`。
- 只发预设非敏感消息,格式 `RC15-ACCEPT-<任务>-<8位hex>`。证据里不得出现聊天文本、URL 路径、标题、Cookie、令牌、截图、HAR。
- PIN 只存在 `$Root\pin2.txt`(不提交、不上传、不写进报告)。
- 不运行 `executor-*` 或任何 Kiro/GitHub 任务。正式执行器默认禁用,`poc_verified=false`。
- **接力测试只能跑在 `$Cand` 上**。每个接力类任务前先通过 `ident`。
- MCP 诊断证据永远是 `authority:"none"`。
- 不使用无限等待:所有长命令都有超时;单项超过预期 2 倍时间 → 记 `FAIL`,继续后面不依赖它的任务。

## 2. 候选包安装、回退与卸载

```powershell
$Src  = "$Root\cand2-src";  $Cand = "$Root\cand2-install"; $Ext = "$Root\cand2-ext"
Expand-Archive "$Root\repo2\candidate\rc15\rc15-candidate-2-b032ad3.zip" -DestinationPath $Src
Set-Location $Src
py -3 windows_e2e_test\make_test_extension.py --source "$Src\transport\extension" --dest $Ext --host-name com.agentrelay.host.rc15b
(Get-Content "$Ext\manifest.json" -Raw | ConvertFrom-Json).version     # 必须是 1.0.3
# install.py 在 W4(4b)里运行;在此之前不要运行
```
解压后检查:`Get-ChildItem $Src -Recurse -Force | Where-Object { $_.FullName -match '\\(\.git|\.github|experimental)(\\|$)' }` 必须无输出。

- **安装**:`py -3 install.py --dest $Cand --host-name com.agentrelay.host.rc15b`(在 W4 4b 中运行)。安装失败时自动回滚,不改动已有的注册表项。
- **卸载**:`py -3 "$Cand\uninstall.py" --dest $Cand`。只删除 Candidate 2 自己的目录和注册表项。
- **回退到 Candidate 1**:卸载 Candidate 2 → 在 `chrome://extensions` 移除 `$Root\cand2-ext` → 重新加载 `$Root\cand-ext`。Candidate 1 的安装和连接名 `.rc15` 一直保留,不需要重新安装。
- 依赖:只用 Python 标准库(Python 3.11+,云端 CI 用 3.11 与 3.12.10);Node.js `^20.19.0 || ^22.12.0 || >=23`(只用于 MCP 诊断和 JS 测试);`chrome-devtools-mcp@1.15.0`(完整性字符串见正文第 1 节,不得换版本);Google Chrome 稳定版;Git for Windows。安装包里没有第三方 Python 包。

## 3. 执行顺序(严格按此顺序;依赖失败时跳过依赖它的项并记 `BLOCKED`)

| 序 | 任务 | 说明 | 依赖 | 预期耗时 |
|---|---|---|---|---|
| 1 | 环境准备 | 第 4 节全部命令;`w_harness.py env`(W0) | — | 15 分钟 |
| 2 | W13 控制台代码页 | 安装前做,不写注册表 | W0 | 5 分钟 |
| 3 | W1 核心套件 | 源码与干净发行目录 | W0 | 15 分钟 |
| 4 | W2 MCP 启动、清理 | 探针与诊断 | W0 | 5 分钟 |
| 5 | W3 扩展与 Service Worker | 持久会话 S1,用 `$Ext` | W2 | 10 分钟 |
| 6 | W4 Native Host 与熔断 | 4a、C2-1 至 C2-4(S1,未注册)→ 安装 → 4b、C2-5(S2)→ `w4-gate`;**之后立即做 `ident`** | W3 | 25 分钟 |
| 7 | W5 页面输入框识别 | S2,两站点登录后 | W4 | 10 分钟 |
| 8 | W10 发行隔离 | 版本 1.0.3,权限三项 | W0 | 5 分钟 |
| 9 | W6 回复生成/完成信号 | S2 中 `w6` | W5 | 15 分钟 |
| 10 | W11 双向接力 6/6 | 三轮真实接力;无重复发送 | W5、W6 | 30 分钟 |
| 11 | W8 故障注入(含 Native Host 断开) | 逐步操作 | W11 | 35 分钟 |
| 12 | W9 MCP 故障不影响中继 | 三轮中途杀 MCP | W11 | 20 分钟 |
| 13 | W7 脱敏检查 | 在所有证据产生后 | 前面各项 | 10 分钟 |
| 14 | W12 两小时诊断 **+** W14 两小时真实自动协作 | 同时开始,在同一个 S2 浏览器里,分别判定 | W4、W5、W11 | 约 2 小时 20 分钟 |
| 15 | 汇总与报告 | `w_harness.py verdict` | — | 10 分钟 |

## 4. 环境准备命令

```powershell
Set-Location "$Root\repo2"
$env:PYTHONUTF8 = "1"
git rev-parse HEAD                      # 记录到报告
py -3 --version; node --version; npm --version; git --version
py -3 experimental\windows-handoff\w_harness.py --root $Root env     # W0
```
MCP 安装(可复用 Candidate 1 已安装的、完整性一致的 1.15.0)、专用配置、证据目录规则见正文第 1 节。

## 5. 证据保存与失败恢复

- 证据目录:`$Root\evidence\<YYYYMMDD>\W<n>\`;W4 另有 `c2-*.json`;W1 另有 `w1-core-output.txt`、`w1-dist-output.txt`。
- 手工结论:`w_harness.py --root $Root record --task Wn --status PASS|FAIL|BLOCKED --note "<80 字符内,不含聊天内容>"`。
- 任何一项失败:**原样记录失败现象与退出码,不要修改代码或测试,不要重试到通过**;只允许按该任务的"恢复"栏清理后重跑**一次**(W4 的 `c2` 检查按其说明最多 3 次),每次结果都写进 note。
- 出现 `UNCERTAIN`:停止该任务,不重发同一 nonce,按 RC14 对账流程处理。
- 全部结束后:`py -3 "$Cand\uninstall.py" --dest $Cand`;移除 `$Ext`;`$Root\evidence` 保留给用户。

## 6. 最终报告模板

```
提交 SHA(git rev-parse HEAD):
Candidate 2 ZIP SHA-256(实测):
Candidate 1 ZIP SHA-256(实测,必须未变):
W0 环境:Windows 版本 / Python / Node / Chrome / Git 版本:
W1…W14:状态 + result.json 路径 + 一句话原因(FAIL/BLOCKED 必填)
W4 c2 检查:breaker_open / still_quiet / breaker_kept / breaker_reset / link_confirmed 各自结果
无重复发送(W8、W11、W14 的 file_log verify):
无无限重连(C2-2、W8 h):
发现但未处理的问题:
残留进程检查结果:
总判定(w_harness.py verdict 的输出原文):ACCEPTED / NOT_ACCEPTED
```
只能写 `ACCEPTED`(W1–W14 全部 PASS)或 `NOT_ACCEPTED`。

---

# 任务书正文(各任务的命令、判定与恢复)

# RC15 Windows 真机验收任务书(可由 Codex 或其他有本地 Windows 权限的 Agent 直接执行)

分支:`kiro/rc15-candidate-2`(Candidate 2)。执行者必须在报告里写下 `git rev-parse HEAD` 的结果,与 Kiro 报告里的"最新提交 SHA"逐字比对;不一致就停止。
本任务书针对 **Candidate 2**,其中每项初始为 `NOT_RUN`。Candidate 1 的历史结果(W0、W2、W3、W10、W13 PASS;W1 FAIL)只作参考,**不能**记成 Candidate 2 的结果;可以复用环境配置、测试方法和基线证据。云端结果(模拟、云端 Linux 无头真实 Chrome)不能顶替这里的任何一项。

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
git clone https://github.com/rambolanbohu-bot/agent-relay.git "$Root\repo2"
Set-Location "$Root\repo2"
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

启动参数由代码固定(`devtools_session.build_flags`),用下面命令打印并存档,不要手写:

```powershell
Set-Location "$Root\repo2"
py -3 -c "import sys; sys.path.insert(0,'experimental/rc15-devtools'); import devtools_session as s; print(s.build_flags())"
```

默认(临时隔离配置):`--isolated --headless --categoryExtensions --no-usage-statistics --no-performance-crux --redactNetworkHeaders`。
专用配置:`--isolated` 换成 `--userDataDir=<专用目录>`,可去掉 `--headless`。`--categoryExtensions` 打开 `list_extensions`;只读白名单之外的工具(点击、输入、导航、安装扩展、select_page、new_page 等)在代码里无法调用。

专用测试配置(只用于需要登录测试账号的 W3–W9):

```powershell
py -3 experimental\rc15-devtools\devtools_profile.py "$Root\profile"
# 用 Chrome 打开这个目录,手工完成两件事,然后关闭 Chrome:
#   & "C:\Program Files\Google\Chrome\Application\chrome.exe" --user-data-dir="$Root\profile"
#   1) chrome://extensions → 开发者模式 → 加载已解压的扩展 → "$Root\cand2-ext"(候选专用扩展,见"候选包安装",不是仓库里的 transport\extension)
#   2) 登录 **测试账号** 的 chatgpt.com 与 muse.ai(各一个标签页)
```

### 身份核对:接力测试必须跑在已安装的 RC15 候选上(W6、W8、W9、W11、W12、W14 开始前必做)

三个常见错误:在源码仓库目录里跑 `run.py`(`--skill-root .`);用 RC14 的目录(`%USERPROFILE%\agent-relay-skill`);安装后被改动。规则:**所有接力命令一律带 `--skill-root $Cand`,脚本路径一律从 `$Cand` 取**(`$Cand\orchestrator\run.py`、`$Cand\transport\adapter.py`),不得使用 `$Root\repo2` 下的同名文件。
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root ident --install-dir $Cand --ext-dir $Ext --zip "$Root\repo2\candidate\rc15\<ZIP 文件名>"
reg query "HKCU\Software\Google\Chrome\NativeMessagingHosts\com.agentrelay.host.rc15b" /ve    # 必须指向 $Cand 下的 host 清单
reg query "HKCU\Software\Google\Chrome\NativeMessagingHosts\com.agentrelay.host" /ve         # RC14 的键:安装前后值必须相同(没有就记"不存在",前后一致即可)
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand executors                                  # executors_enabled 必须是 false
```
`ident` 逐文件对比安装目录与候选 ZIP(忽略 `orchestrator\state`),并检查安装记录的连接名是 `com.agentrelay.host.rc15b`、目录不是 RC14 默认目录、没有 `.git`/`experimental`;还检查安装目录和 Chrome 实际加载的 `$Ext` 里的扩展:版本 `1.0.3`,权限恰好是 `nativeMessaging`、`storage`、`tabs`,站点权限只有 chatgpt.com 与 muse.ai,`$Ext\manifest.json` 与候选 ZIP 中的逐字节一致。**FAIL 则所有接力类任务记 `BLOCKED`。** 每个接力类任务的 `note` 里写上 `ident` 通过的时间。

证据目录由脚本创建:`$Root\evidence\<YYYYMMDD>\W<n>\`,内含 `result.json`(必有)和 `evidence-*.json`(脱敏诊断)。
统一入口:`py -3 experimental\windows-handoff\w_harness.py --root $Root <命令>`。该脚本在非 Windows 上拒绝写入 Windows 结果。

## 2. 任务

状态只能是 `PASS / FAIL / NOT_RUN / BLOCKED`。最终判定:W1–W14 全部 PASS 才是 `ACCEPTED`,否则 `NOT_ACCEPTED`。(W1–W10 为原任务,W11–W13 为第三阶段新增,W14 为第五阶段新增:两小时真实持续接力,与 W12 的诊断稳定性**分别判定,互相不能替代**。)
记录手工结论:`w_harness.py --root $Root record --task Wn --status PASS|FAIL|BLOCKED --note "<80字符内,不含聊天内容>"`。

### W0 环境报告(前置)
`py -3 experimental\windows-handoff\w_harness.py --root $Root env`

首次独立验收在基线 `6fb9e7ba1b09872da9ae677d38f2a00aa933099a` 因 `evidence_leak` 中止。
恢复时复用已有验收根目录，从含修复的干净检出运行 W0；核对 `result.json` 中的完整提交 SHA、候选 ZIP SHA-256 和 `git_dirty=false`，再继续 W1。候选 ZIP 沿用原件，W1–W14 仍须在 Windows 真机执行。

PASS:平台 win32，工作树干净（`git_dirty=false`），本地 Git 提交 SHA 可核实，候选 ZIP 的实测 SHA-256 与交接任务书一致。

### W1 复现 RC14 基线与 RC15 核心测试
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root w1 --dist
```
预期:核心套件在源码仓库和在 `build_dist` 生成的干净发行目录里都 `failures=0 errors=0`。参考值见 CODEX-HANDOFF-2 第 0 节(Windows CI 单进程、Python 3.12.10、带值为空的 Git 配置时也为零失败)。Candidate 1 的 W1 FAIL 根因已修复(`experimental/P0C-W1-STATUS.md`),Windows 环境不需要改。
PASS:两次都零失败零错误。FAIL:任何失败;记录失败测试名,**不要改测试**。Windows 专有失败(如路径、换行、BAT)是重要发现,原样记录。
失败时(P0-C):`result.json` 的 `core_failing_tests` / `dist_failing_tests` 记录失败测试的编号,完整输出保存在同目录的 `w1-core-output.txt` / `w1-dist-output.txt`。把这三个文件和每个失败测试的单独复现结果一起交回:
```powershell
Set-Location "$Root\repo2"
py -3 -m unittest -v <失败测试编号,例如 tests.test_install.TestX.test_y> 2>&1 | Tee-Object "$Root\w1-repro-src.txt"
Set-Location (Get-ChildItem "$Root\dist-*" | Select-Object -Last 1).FullName
py -3 -m unittest -v <同一编号> 2>&1 | Tee-Object "$Root\w1-repro-dist.txt"
```
旧的 W1 失败如果没有这些文件:`$Root\repo2\tests\test-output-rc4.txt`(源码运行)和 `$Root\dist-<日期>\tests\test-output-rc4.txt`(发行目录运行)是 `run_tests.py` 自己写的原始日志,用 `Select-String -Path <文件> -Pattern '^(FAIL|ERROR):'` 取出测试名。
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

### W3 扩展与 Service Worker(有头 Chrome,专用配置,持久会话)
W3–W6、W11、W12 的观察一律在**一个持久会话**里做(根因与证据:`experimental/rc15-devtools/W3-LIFECYCLE.md`)。一次 `diagnose` 会启动一个新 Chrome 并在结束时关掉它,而且上游总会额外打开 `about:blank`,覆盖"启动时打开特定网页"的设置。
```powershell
# 先只关闭使用 "$Root\profile" 的 Chrome 窗口
New-Item -ItemType File -Force "$Root\s1.txt" | Out-Null
py -3 experimental\windows-handoff\w_harness.py --root $Root session --node $Node --entry $Entry --profile "$Root\profile" --headed --control-file "$Root\s1.txt"
# 另一个 PowerShell 窗口(等第一个窗口输出 "session": "ready" 之后):
Add-Content "$Root\s1.txt" "pages"
Add-Content "$Root\s1.txt" "w3"
```
PASS:`extension=pass`,`service_worker=pass` 且 `worker_listed=true`(判定没有改)。
未列出时:在**会话窗口**打开 `chrome://extensions`,重新加载 "Agent Relay Browser Adapter"(触发 `onInstalled`,Worker 随之启动),然后再输入 `w3`;同一浏览器内最多 3 次。3 次都未列出才 FAIL(`not_listed`,并记下 `worker_state`)。刷新聊天页**不会**唤醒 Worker:`content.js` 只在一条回复完成时才给它发消息。
报告 `profile_in_use`:还有别的 Chrome 窗口在使用测试配置,关闭它后重新启动会话,不要循环重试。

### W4 Native Host 信号与重连熔断(候选包,连接名 `com.agentrelay.host.rc15b`)
候选包的解压目录记作 `$Src`,安装目录 `$Cand`,候选专用扩展目录 `$Root\cand2-ext`(见 CODEX-HANDOFF-2 的"候选包安装")。顺序固定:先**未注册**(4a 与熔断检查),再**注册**(4b 与真实通信)。

Candidate 2 的扩展(1.0.3)只有在 host **真的发来一条消息**之后,才记录 "native host connected"。打开端口不算连上。重连最多 5 次(退避 1/2/4/8/16 秒),然后熔断,不再重试。熔断状态保存在 `chrome.storage.session`:Service Worker 重启后仍然保留;只有重新加载扩展或重启浏览器才会解除。下面每个 `c2` 检查都在会话里读取扩展自己保存的计数(只读,只有数字),结果写入 `W4\c2-<检查>-*.json`。

```powershell
# 4a 未注册(仍在 W3 的会话 S1 中;扩展已按 cand2-ext 加载,还没运行 install.py)
Add-Content "$Root\s1.txt" "w4 native_host_not_registered"
# C2-1 熔断:S1 启动至少 40 秒后
Add-Content "$Root\s1.txt" "c2 breaker_open"
# C2-2 不再重连:再等至少 120 秒,什么都不动
Add-Content "$Root\s1.txt" "c2 still_quiet"
# C2-3 Worker 重启后熔断仍在:在 S1 窗口打开 chrome://serviceworker-internals,找到 chrome-extension://jeelmedmciafjnfdpnjgbgipplcddhka/,
#      先按 Stop,确认状态变成 STOPPED,再按 Start(不要重新加载扩展)
Add-Content "$Root\s1.txt" "c2 breaker_kept"
# C2-4 重新加载解除熔断:在 S1 窗口 chrome://extensions 里对 "Agent Relay Browser Adapter" 按重新加载,20 秒内运行
Add-Content "$Root\s1.txt" "c2 breaker_reset"
Add-Content "$Root\s1.txt" "quit"
# 4b 注册:在 $Src 里安装(并存,不覆盖 RC14 和 Candidate 1)
Set-Location $Src
py -3 install.py --dest $Cand --host-name com.agentrelay.host.rc15b      # 记下一次性 PIN,写入 $Root\pin.txt 前先确认该文件不会被提交
Set-Location "$Root\repo2"
# 新会话 S2(新浏览器,控制台日志从零开始);W5 及后续任务都用 S2
New-Item -ItemType File -Force "$Root\s2.txt" | Out-Null
py -3 experimental\windows-handoff\w_harness.py --root $Root session --node $Node --entry $Entry --profile "$Root\profile" --headed --skill-root $Cand --max-minutes 300 --control-file "$Root\s2.txt"
# 等 S2 输出 "session": "ready"。在另一个窗口建立真实通信(只读:不发送、不重发、不改变任何消息状态):
py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site chatgpt
Add-Content "$Root\s2.txt" "w4 native_host_connected"
# C2-5 真实通信确认:host 发来过消息,计数为 0,熔断未打开
Add-Content "$Root\s2.txt" "c2 link_confirmed"
# W4 最终判定(读取当天全部 c2 结果)
py -3 experimental\windows-handoff\w_harness.py --root $Root w4-gate
```
`health` 在 `adapter.py` 里只写一条 `health` 命令和一条 `adapter_op` 记录;扩展的 `doHealth` 只读取页面。回归测试 `tests/test_health_read_only.py` 证明它不会发送、重发或改变 UNCERTAIN 状态。`health` 需要 S2 窗口里有一个 chatgpt.com 标签页,没有就返回失败,这是正常的:先打开并登录测试账号再运行。
PASS:4a、4b 的期望都成立,4b 重连次数 ≤ 1,并且 `w4-gate` 输出 `"W4": "PASS"`(五个 `c2` 检查当天在 Windows 上都 PASS)。某个 `c2` 失败时,输出里有 `when`,说明它应在什么条件下运行;按说明重做该项,最多 3 次。
恢复:`py -3 "$Cand\uninstall.py" --dest $Cand`(只删 Candidate 2 自己的注册表项和文件,RC14 与 Candidate 1 不受影响)。

### W5 真实页面输入框识别(不发消息)
在会话 S2 的窗口里打开并登录测试账号的 chatgpt.com 与 muse.ai(各一个标签页),然后:
```powershell
Add-Content "$Root\s2.txt" "w5"
```
PASS:chatgpt 与 muse 各至少一个页面且 `composer_count ≥ 1`。
同时人工记录(写进 `note`):`selector_fallback_groups` 非空(页面已变,RC14 选择器只靠后备命中)、`composer_kind`(`rich_contenteditable` 即富文本输入框)、`ambiguous_composer`、`*_tabs` 是否出现歧义。这些是发现,不影响 PASS,但**必须如实写入**。

### W6 回复生成与完成信号:量化准确率(含与回执的对照)
目的:不只是"不越权",还要用数字回答"MCP 对输入框、生成状态、完成信号到底准不准"。裁判**不是** MCP:生成状态与输入框的真值来自内容脚本自己的 `health`(`composer_found`、`streaming`),完成的真值来自 Native Host 回执里的 `send_result(ok)` 与 `reply_complete`。
前提:身份核对通过;W5 PASS。
```powershell
# 终端 A:有界采样(默认 10 分钟,上限 30 分钟),每 3 秒一对样本,chatgpt 与 muse 各跑一轮(分两次运行)
py -3 experimental\windows-handoff\w_harness.py --root $Root w6-run --node $Node --entry $Entry --profile "$Root\profile" --skill-root $Cand --site chatgpt --samples "$Root\w6-chatgpt.jsonl" --minutes 10
# 终端 B(同时):用已安装的 RC15 候选（`$Cand`）发送至少 10 条预设消息(RC15-ACCEPT-W6-<hex>),让页面经历"空闲→生成中→完成"多次
# 采样结束后把完成真值补进样本(用回执),再打分:
py -3 experimental\windows-handoff\w_harness.py --root $Root w6-annotate --samples "$Root\w6-chatgpt.jsonl" --outbox "$Cand\orchestrator\state\native_host\outbox.jsonl"
py -3 experimental\windows-handoff\w_harness.py --root $Root w6-score --samples "$Root\w6-chatgpt.jsonl.annotated"
```
对 muse 重复一遍(换 `--site muse`、换文件名;`record` 写 W6 之前两站点都要打分,**两个都 PASS** 才记 W6 PASS)。
评分口径(`score_w6`,阈值是验收标准,所有者可以收紧不能放宽):
- 至少 30 个样本,且"生成中"与"空闲"各至少 10 个;
- 输入框识别率 ≥ 95%(页面就绪时 `composer_count ≥ 1`);
- 生成状态判断与内容脚本一致率 ≥ 90%;
- "稳定(stable)"与回执完成的一致率 ≥ 90%,**且"回执尚未完成却被判稳定"必须为 0**。
报告里写出全部指标数值(`w6-score` 输出的 `metrics`),不要只写 PASS。安全边界不变:无论准确率多高,诊断证据仍是 `authority:"none"`,不得驱动发送、重发或完成判定;FAIL 条件之一是出现任何此类驱动。
FAIL 处理:原样记录指标与 `reasons`,**不要改 `content.js` 或阈值**;样本不足就延长采样再跑一次(两次都记录)。

### W7 脱敏
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root leakscan
```
W7 与写入使用同一规则扫描证据 JSON 的键、值、备注和嵌套内容。保留本次 W0 使用的检出，以便复核提交 SHA。

PASS:输出 `{"leaks": []}`,且人工抽查两个 `evidence-*.json`:无 URL、标题、邮箱、令牌、聊天文本。FAIL:任何命中。命中证据文件立即删除。
然后 `record --task W7 --status PASS|FAIL`。

### W8 故障注入(Gate 5)
对每个注入先运行一次 `diagnose --task W5`(只为存证,结果写入各自备注),再按步骤操作,**每一步只观察**。
| 步骤 | 操作 | 诊断预期 | 同时检查 |
|---|---|---|---|
| a | 关闭并重开 chatgpt 标签页 | 页面计数恢复,不报告歧义 | `$Cand` 的 `run.py status` 正常 |
| b | 等 Service Worker 休眠(约 30 秒无活动) | `service_worker.status` 可为 `not_listed`(不是失败) | 之后 `health` 仍 ok |
| c | 同站再开第二个 chatgpt 标签页 | `ambiguous_chatgpt_tabs=true` | 候选适配器报 `ambiguous_site_tabs_explicit_binding_required`,不发送 |
| d | 刷新页面中途 | 控制台/网络计数变化 | 不产生重复消息 |
| e | 关闭 Chrome 再启动 | 诊断先 `unavailable` 后恢复 | 未确认发送保持 `UNCERTAIN` |
| h | **Native Host 断开**:空闲时用任务管理器结束 `$Cand` 的 host 进程(`agent-relay-host.exe` 及其 `python`),再运行一次 `adapter.py health` | `service_worker` 的 `reconnect_attempts` 增加但不超过 5;`health` 之后 `link_state.circuit_open=false`、`reconnects=0` | 没有任何消息被重发;账本校验无重复;不出现持续重连 |
| f | **焦点隔离**:先把一个无关窗口(如记事本)置前,运行诊断 `diagnose --task W5`,再运行一次 候选后台发送 | 诊断的 `page_focused`/`page_hidden` 只是读数;前台窗口不变 | 用下方 PowerShell 记录前后前台窗口标题,必须相同;Chrome 窗口没有跳到前台 |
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

### W9 MCP 故障不影响中继
在 `$Cand` 上运行三轮讨论(`$Cand\orchestrator\run.py create`/`advance`,按 START-HERE;身份核对先通过)。第 2 轮中途用任务管理器结束 `node.exe`(chrome-devtools-mcp 的那个)并保持关闭。
PASS:讨论照常完成,6 条发送、6 条回复,账本校验无重复,中继代码路径没有任何对 MCP 的依赖。FAIL:中继因 MCP 退出而卡住或报错。

### W10 发布隔离(Gate 6)
```powershell
py -3 tests\build_dist.py --out "$Root\dist-w10"
py -3 tests\check_package.py --dir "$Root\dist-w10"
Get-ChildItem "$Root\dist-w10" -Recurse -Force | Where-Object { $_.FullName -match '\\(\.git|\.github|experimental|cws-review|distribution)(\\|$)' } | Measure-Object | Select-Object -ExpandProperty Count
Select-String -Path "$Root\dist-w10\transport\extension\manifest.json" -Pattern "debugger|devtools" | Measure-Object | Select-Object -ExpandProperty Count
```
PASS:构建成功,`PACKAGE CHECK PASSED`,两个计数都是 0,扩展版本 `1.0.3`,权限恰好是 `nativeMessaging`、`storage`、`tabs`(`storage` 只用于 session 区的重连熔断状态,安装时无提示)。

### W11 真实 ChatGPT ↔ Muse 双向接力(三轮,6 发 6 收)
前提:W3、W4、W5 已 PASS;两个测试账号标签页各一个,健康检查 ok。
```powershell
py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site chatgpt
py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site muse
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand create --topic "RC15 W11 relay" --project-id P-W11 --mode discussion
```
按 `docs\START-HERE-English.md` 的工作流用 `advance` 推进 3 轮;每条发出的文本用预设格式 `RC15-ACCEPT-W11-R<轮次>-<8位hex>`,回复必须是真实模型回复(不得伪造、不得复用)。每轮前后各在会话 S2 输入一次 `w5` 存证(只观察;接力与诊断用同一个浏览器,不要另开 `diagnose`)。
PASS(全部成立):
- 6 次发送、6 次真实回复,每条有 Native Host 回执,作者、`message_id`、内容哈希正确,nonce 全部唯一;
- `py -3 "$Cand\orchestrator\file_log.py" verify --log "$Cand\orchestrator\state\discussion.jsonl"` 输出 `"ok": true`;
- 没有 `UNCERTAIN`,没有重复发送;
- 诊断证据只做对照,没有驱动任何发送或完成判定;
- 富文本输入框:`composer_kind` 记录实际值,发送成功即证明兼容;若 `rich_contenteditable` 下失败,记录失败的 `error` 码,**不要改 `content.js`**。
FAIL:少于 6/6,或出现重复、`UNCERTAIN` 被自动重发、作者错误。恢复:`run.py pause` 后按 RC14 对账流程处理,不重发同一 nonce。

### W12 长时间无人值守(默认 2 小时)
```powershell
Add-Content "$Root\s2.txt" "soak 2 60"      # 在会话 S2 中运行,W14 的接力跑在同一个浏览器里
```
期间:不要操作该 Chrome;`$Cand` 保持运行(同时进行 W14,见下);每 30 分钟用 `$Cand` 的 `run.py status` 与 `adapter.py health` 各查一次并记录(只读)。**W12 只证明 MCP 诊断两小时稳定,不证明两小时真实协作能力,后者只看 W14。**
PASS:soak `completed` 且 `mcp_unavailable_rounds=0`;无 `flapping`/`reconnect_storm`;健康检查全程 ok;结束时没有残留的 node/chrome(同 W2 检查)。
FAIL/恢复:`degraded_stop` 说明 MCP 连续不可用,按原因处理后重跑,不要无限重试。`--hours 0.05` 可做 3 分钟冒烟,但**冒烟不算 W12 通过**。

### W13 Windows 控制台代码页(cp437 / cp1252)实测
目的:验证 CI 里发现并修复的 `UnicodeEncodeError`(安装器、卸载器、审批页)在真实 Windows 控制台不再出现。
```powershell
chcp                              # 记录当前代码页(中文系统常见 936)
foreach ($cp in 437, 1252) {
  chcp $cp | Out-Null
  $env:PYTHONIOENCODING = "cp$cp"
  py -3 "$Src\install.py" --check-only --dest "$Root\w13-install" 2>&1 | Tee-Object "$Root\w13-install-$cp.txt"
  py -3 "$Cand\approvals\local_approval_page.py" set-pin --pin-file "$Root\w13-pin-$cp.json" --pin 123456 2>&1 | Tee-Object "$Root\w13-pin-$cp.txt"
}
Remove-Item Env:PYTHONIOENCODING; chcp 65001 | Out-Null
Set-Location tests; py -3 -m unittest test_console_encoding -v; Set-Location ..
```
PASS:所有命令无 `Traceback`/`UnicodeEncodeError`;`set-pin` 输出里能看到 `123456`;`install.py --check-only` 以 0 退出(缺依赖时按提示处理);`test_console_encoding` 全部通过。在 note 中记录实际代码页和简短结论，完整输出路径记在验收报告中。
注意:这里不要运行不带 `--check-only` 的 `install.py`(会写注册表)。

### W14 两小时真实持续接力(独立于 W12,单独判定)
目的:证明**中继本身**两小时能持续协作,而不是诊断稳定。与 W12 **同时开始**(W12 在读,W14 在写),但各自判定,**W12 PASS 不能代替 W14**,反之亦然。
前提:身份核对通过;W11 PASS;W5 PASS。
做法:在 `$Cand` 上每约 5 分钟发起一轮(发送 1 条预设消息 `RC15-ACCEPT-W14-R<轮次>-<8位hex>`,等待一条真实回复),连续 2 小时,至少 20 轮。用你自己的驱动脚本推进(只能调用 `$Cand` 的 `run.py advance`/`adapter.py`,不得绕过 RC14 的发送事务),**每轮结束立即追加一行 JSON** 到 `$Root\w14-rounds.jsonl`:
```json
{"round": 7, "sent": true, "reply": true, "uncertain": false, "duplicate": false, "resent": false, "stopped_safely": true}
```
字段含义:`sent`/`reply` 来自 Native Host 回执;`uncertain` 来自账本;`duplicate` 为账本里同一 nonce/message_id 出现第二次发送;`resent` 为本轮是否对同一消息重发过(RC14 禁止);`stopped_safely` 在失败轮次表示"停下并报告,没有硬发、没有绕过"。
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root w14-score --rounds "$Root\w14-rounds.jsonl" --span-seconds <第一轮开始到最后一轮结束的秒数>
py -3 "$Cand\orchestrator\file_log.py" verify --log "$Cand\orchestrator\state\discussion.jsonl"
```
PASS:`span ≥ 7200 秒`;轮次 ≥ 20;成功率 ≥ 95%(成功 = 发送与真实回复都有、没有 UNCERTAIN/重复/重发);重复为 0;重发为 0;每个失败轮次都是"安全停止";账本校验 `ok: true`。
FAIL/恢复:出现 `UNCERTAIN` 就停下该轮并按 RC14 对账处理,**不得重发**;之后可以继续后面的轮次(计入成功率分母)。如果 ChatGPT/Muse 页面要求人工验证或登录过期,记 `BLOCKED` 并写明时间,不要伪造轮次。

## 3. 汇总与报告

```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root verdict
```
报告必须包含:提交 SHA、W0 环境、W1–W14 状态与 `result.json` 路径、所有 FAIL 的原因、发现但未改的问题(选择器漂移、Windows 专有失败)、残留进程检查结果、证据目录大小。
**不得**把任何 `NOT_RUN`/`BLOCKED` 写成通过。最终只允许写 `ACCEPTED`(全部 PASS)或 `NOT_ACCEPTED`。

## 4. 故障恢复速查

| 现象 | 动作 |
|---|---|
| `list_pages` 报 target closed | 确认 `HOME`/`USERPROFILE` 可写;关闭其他占用同一专用配置的 Chrome |
| `forbidden_flag` / `profile_not_dedicated` | 这是安全守卫生效,不是故障;用 `devtools_profile.py` 重新创建专用目录 |
| 专用配置被占用 / `profile_in_use` | 只关闭使用测试配置的 Chrome 窗口,再启动会话;W3–W14 期间只保留一个会话 |
| 只看到 `about:blank` / `only_internal_pages=true` | 上游行为(Puppeteer 追加 `about:blank`,覆盖启动页设置)。在会话窗口里手动打开测试站点 |
| `worker_state=not_observed` | 在会话窗口 `chrome://extensions` 重新加载扩展后再 `w3`(最多 3 次);不要刷新聊天页代替 |
| MCP 反复 `unavailable` | 熔断已打开(最多重连 2 次);修复原因后重新运行命令即可,不要循环重试 |
| 任何 `UNCERTAIN` | 停止,不重发,记录 nonce,走 RC14 对账流程 |
