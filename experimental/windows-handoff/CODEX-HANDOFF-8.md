# 给 Codex 的任务:Agent Relay RC15 **Candidate 8** Windows 真机最终验收(独立完整任务书)

你是在用户 Windows 电脑上执行验收的 Agent。本文件包含全部背景、顺序、命令、判定标准、恢复方法和证据规则。**不要修改任何源码。** 只执行、记录、报告。发布状态始终是 **HOLD**;你无权批准发布,也不得把任何 GitHub Actions 结果当作本机验收。

## 0. 你要核对的身份信息(不一致就停止并报告)

| 项 | 值 |
|---|---|
| 仓库 | https://github.com/rambolanbohu-bot/agent-relay |
| 分支 | `kiro/rc15-candidate-8`(不是 main) |
| 固定构建提交(Candidate 8 的全部包内改动都在这一个提交里) | `d792db57efec7ecc9bc0b8661393edb458db07c6` |
| 候选包构建提交 | `d792db57efec7ecc9bc0b8661393edb458db07c6`(与固定构建提交相同) |
| 候选安装包 | `candidate/rc15/rc15-candidate-8-d792db5.zip`(在上述分支里) |
| 候选安装包 SHA-256 | `0a24f8cf457ef11faed34efa0cbdefc91ce280e8a7de8b047b32dc8b183d90f0` |
| Candidate 7(保留,不使用) | `candidate/rc15/rc15-candidate-7-29e7e78.zip`,SHA-256 `c2c73a5b6ff5932e157e79303d62abed32508aa432e14c8d95c6f59a51380690` |
| Candidate 6(保留,不使用) | `candidate/rc15/rc15-candidate-6-5cd8cf5.zip`,SHA-256 `bdf622835be450123b0d1b3cf8c2fe8751190ab8192a032fc0b6aac6597fa46f` |
| Candidate 5(保留,不使用) | `candidate/rc15/rc15-candidate-5-bf0f63d.zip`,SHA-256 `2bc51a1e10b488509f2736e5dd5925e9bc3ec2415d9a31be8e53363ff9b2b53e` |
| Candidate 4(保留,不使用) | `candidate/rc15/rc15-candidate-4-88ae202.zip`,SHA-256 `88b2fe9e62f4135c6191ece2f1889d39ccdd67aaed1cb86b5cccb51d4e51b1c0` |
| Candidate 3(保留,不使用) | `candidate/rc15/rc15-candidate-3-2ae459d.zip`,SHA-256 `3784b11b84f05dc7443caf371ed3c754357ad05c4ab1947bff5064eca511b915` |
| Candidate 2(保留,不使用) | `candidate/rc15/rc15-candidate-2-b032ad3.zip`,SHA-256 `3ff3a4525a56ef0ec70585059fa7329d28a7d756391f38f596248c85bbfadb83` |
| Candidate 1(保留,不使用) | `candidate/rc15/rc15-candidate-b156d5b.zip`,SHA-256 `6a1860bad80c42a54740f3a18d165d51faf02e1f641e823177e80a5587338280` |

### 0.1 核对命令
```powershell
$Root = "$env:USERPROFILE\agent-relay-acceptance"          # 复用同一个验收根目录
git clone --branch kiro/rc15-candidate-8 https://github.com/rambolanbohu-bot/agent-relay.git "$Root\repo8"
Set-Location "$Root\repo8"
git merge-base --is-ancestor d792db57efec7ecc9bc0b8661393edb458db07c6 HEAD; $LASTEXITCODE        # 必须是 0
git diff --stat d792db57efec7ecc9bc0b8661393edb458db07c6 HEAD -- executors orchestrator approvals transport install.py uninstall.py tests windows_e2e_test   # 必须无输出
(Get-FileHash "candidate\rc15\rc15-candidate-8-d792db5.zip" -Algorithm SHA256).Hash        # 必须等于上表(不区分大小写)
(Get-FileHash "candidate\rc15\rc15-candidate-7-29e7e78.zip" -Algorithm SHA256).Hash   # Candidate 7 原件,必须未变
(Get-FileHash "candidate\rc15\rc15-candidate-6-5cd8cf5.zip" -Algorithm SHA256).Hash   # Candidate 6 原件,必须未变
(Get-FileHash "candidate\rc15\rc15-candidate-5-bf0f63d.zip" -Algorithm SHA256).Hash   # Candidate 5 原件,必须未变
(Get-FileHash "candidate\rc15\rc15-candidate-4-88ae202.zip" -Algorithm SHA256).Hash   # Candidate 4 原件,必须未变
(Get-FileHash "candidate\rc15\rc15-candidate-3-2ae459d.zip" -Algorithm SHA256).Hash   # Candidate 3 原件,必须未变
(Get-FileHash "candidate\rc15\rc15-candidate-2-b032ad3.zip" -Algorithm SHA256).Hash   # Candidate 2 原件,必须未变
(Get-FileHash "candidate\rc15\rc15-candidate-b156d5b.zip" -Algorithm SHA256).Hash     # Candidate 1 原件,必须未变
```
Candidate 8 的全部命令都在这个新检出 `$Root\repo8` 里运行。`$Root\repo`、`$Root\repo2` 至 `$Root\repo7`(如有)原样保留,以便复核历史证据;不要在旧检出里运行 Candidate 8 的命令。
任一不符:停止,所有任务记 `BLOCKED`,报告原因。

### 0.2 与 Candidate 7 的差别

Candidate 7(构建 `29e7e78`)云端 CI 通过,但两位独立复核者确认 `run.py` 的恢复检查可被绕过:`--reply-file` 发送在检查之前执行;检查只看所选站点的最近一次事务;`resume` 不检查;较新的 `send_intent` 会掩盖较早的未恢复消费。Candidate 7 **没有**交付 Windows 验收,也没有 Windows 证据。

Candidate 8 只修恢复这一范围(完整清单见 `candidate/rc15/DIFF-7-TO-8.txt`,设计见包内 `docs/AUTHORIZATION-MODEL.md` 第 10 节):

| 问题 | Candidate 7 | Candidate 8 |
|---|---|---|
| 恢复门范围 | 只看所选站点的最近一次事务 | 整个协作项目:两个站点的全部最终消费与全部已确认发送 |
| 入口 | `--reply-file` 发送、读取另一站点、`resume` 都不检查 | `advance`(开始时)、`resume`、`Adapter.send`/`read_latest`(派发任何命令之前一次,账本事务锁内写入之前再一次) |
| 并发 | 正在记录回复的读取者会让另一个协调器把项目永久暂停 | 每个项目一把锁(项目锁 → 事务锁 → 账本锁);等待 10 秒后 `project_busy` |
| 恢复记录 | 只核对 nonce;错误的记录、轮次、发送者也算数 | 只有恰好关闭最早一项未恢复记录的消息才算(引用、方向、发送者、来源、重算的内容哈希、自身哈希、下一轮次);被拒绝的记录只作为历史;按发生顺序恢复;无法确定时安全停止 |
| 操作员恢复 | 手工追加记录 | `run.py recover --project-id P --ledger-seq N [--content-file F]`:全部字段由账本推出,项目锁内校验并写入,拒绝时写不含正文的审计事件 |

扩展升级为 **1.0.8**,扩展 ID 不变,**权限没有增加**,扩展代码除版本号外没有改动。Native Host 程序(exe)与 `native_host.py` 不变;`adapter.py`、`file_log.py`、`run.py` 有改动。W15 增加 **U27–U28**;W16 真实客户 UAT-00 至 UAT-09 原样保留。打包没有改动任何源码:构建提交就是两位复核者批准的源码提交。

### 0.3 云端已验证的参考(不是 Windows 验收)

GitHub Actions 的 Linux 与 Windows 作业(核心分批、Windows 单进程、干净发行目录、受控浏览器真实 Chrome、重复稳定性):批准源码提交的运行 47471309061 中 15 个产品作业首次全部通过;2 个实验作业按设计失败(Candidate 7 的 3 个身份固定检查,验收工具提交后重新固定)。Candidate 8 新增 `tests/test_recovery_gate.py`(35 项,含 G01–G14、S01、E01、E02、L01、V01–V12;真实 `Runner`、`Adapter`、账本与锁,合成的 Host 回执,真实进程崩溃),Candidate 7 原包阳性对照 13 项、变异 16 个,全部检出。**没有验证**:真实 ChatGPT/Muse 页面、真实浏览器中的恢复门、Windows 上真实浏览器中的 Native Host 场景(这些只在 Linux 上运行)、Muse 是否会在同一地址显示另一个聊天(UAT-06)、真实 Chrome 中的扩展重新加载(UAT-08)。这些都**不是**本机验收。

### 0.4 以前失败或未执行的 Windows 验收项(本批必须重新执行,不继承任何旧结论)

| 项 | 历史 |
|---|---|
| W1 | 最近一次结果 FAIL(Candidate 6:`test_run.TestTwoModes.test_execute_allowed_with_approval_writes_file`,`KeyError: 'status'`,根因未确定);Candidate 1 也曾 FAIL;Candidate 4 PASS |
| W3 | 只在 Candidate 1(授权功能之前的扩展)上 PASS;Candidate 4 起没有 PASS |
| W4 | 从未由 `w4-gate` 判定为 PASS |
| W11 | 从未完成(发布门 G11 为 NOT_RUN) |
| W14 | 从未完成(发布门 G12b 为 NOT_RUN) |
| 其余 | Candidate 4 的 W15 安全预检(Gate A)FAIL,Gate B、C BLOCKED;Candidate 5 与 Candidate 7 没有 Windows 证据;所有项在本批次一律从 `NOT_RUN` 开始 |

## 1. 测试环境隔离方案(必须遵守)

- **范围**:本节的测试账号、专用配置与受控浏览器规则只适用于受控 MCP 专项诊断与实验室测试(W2–W14)。W15 与 W16 是**普通客户模式**:用户自己现有的 Chrome 和已有登录状态,本人登录、本人点击授权,只用专门新建的非敏感测试聊天,不用 Clean Chrome、受控浏览器或 MCP;Agent 不读取、不复制、不连接日常 Chrome 的配置(见正文第 0 节)。
- W2–W14 只用**测试账号**。不得登录日常账号。
- W2–W14 只用**专用 Chrome 配置目录** `$Root\profile`。**不得**使用 `%LOCALAPPDATA%\Google\Chrome\User Data` 或 Edge 的 `User Data`,不得连接任何已运行的日常 Chrome/Edge。
- **接力用的 Chrome 是受控测试浏览器**:由 `w_harness.py browser-start` 启动(已安装的 Chrome、`$Root\profile`、随机回环调试端口、本次会话标记),生命周期独立于 MCP。MCP 只能以 `session --connect` 连接它,连接前代码会逐项核实浏览器身份;核实不了就拒绝,不要绕过。结束诊断(`quit`)和关闭浏览器(`browser-stop`)是两个独立步骤。
- Candidate 8 安装到 `$Cand = $Root\cand8-install`,Native Host 连接名 `com.agentrelay.host.rc15h`,扩展目录 `$Root\cand8-ext`。**不覆盖** RC14(`com.agentrelay.host`)、Candidate 1(`.rc15`,`$Root\cand-install`)、Candidate 2(`.rc15b`,`$Root\cand2-install`)、Candidate 3(`.rc15c`,`$Root\cand3-install`)、Candidate 4(`.rc15d`,`$Root\cand4-install`)、Candidate 6(`.rc15f`,`$Root\cand6-install`)和 Candidate 7(`.rc15g`,`$Root\cand7-install`)。
- **Candidate 8 的扩展需要用户授权**:在要参加协作的 ChatGPT、Muse 测试聊天里分别点扩展图标 →"授权当前聊天",等弹窗从"正在授权…"变成"已授权"。授权不发送任何消息。ChatGPT 必须是地址里有聊天编号的已有聊天(新聊天页 `/` 不能授权)。刷新、切换聊天(包括同一标签页内)、关闭标签页、重启浏览器、重新加载扩展后需要重新授权。没有授权时 `send`/`read_latest` 返回 `not_authorized`,这是正确行为,不是故障。
- 各候选的扩展 ID 相同(`jeelmedmciafjnfdpnjgbgipplcddhka`),同一个 Chrome 配置里同时只能加载其中一个。开始前,在 `$Root\profile`(以及 W15 用的日常 Chrome)的 `chrome://extensions` 中移除已加载的旧候选扩展,再加载 `$Root\cand8-ext`。
- 只发预设非敏感消息,格式 `RC15-ACCEPT-<任务>-<8位hex>`。证据里不得出现聊天文本、URL 路径、标题、Cookie、令牌、截图、HAR。
- **Cloudflare 等真人验证是外部阻塞**:由用户本人在受控浏览器窗口手工完成。不得用任何脚本或工具点击验证码、修改浏览器指纹、伪装自动化环境或反复刷新。无法完成时,依赖它的任务记 `BLOCKED`(写明时间),不伪造结果。
- Candidate 8 的工作文件(会话控制文件 `s1.txt`/`s2.txt`、安装 PIN `pin.txt`、W13 测试 PIN、W1 单项复现输出、U25–U28 输出)一律放在 `$Root\c8\`;PIN 只存在 `$Root\c8\pin.txt`(不提交、不上传、不写进报告,不覆盖旧候选的 PIN 文件)。
- 证据只写在本次验收批次 `$Batch`(`$Root\evidence\c8\c8-<UTC 时间>\`,由 W0 创建;见正文 W0)。Candidate 1–4 与 Candidate 6 的证据保持只读,其中的 FAIL/BLOCKED 结论不改。
- 不运行 `executor-*` 或任何 Kiro/GitHub 任务。正式执行器默认禁用,`poc_verified=false`。
- **接力测试只能跑在 `$Cand` 上**。每个接力类任务前先通过 `ident`。
- W3–W14 的诊断全部在连接模式的持久会话里进行:S1(W3、W4a、C2-1 至 C2-4),S2(W4b 起直到 W14,`--max-minutes 480`)。S1 和 S2 之间重启一次受控浏览器(W4)。不要另开 `diagnose`、`w6-run`、`soak`,也不要运行不带 `--connect` 的 `session`:harness 会拒绝。
- MCP 诊断证据永远是 `authority:"none"`。
- 不使用无限等待:所有长命令都有超时;单项超过预期 2 倍时间 → 记 `FAIL`,继续后面不依赖它的任务。

## 2. 候选包安装、回退与卸载

```powershell
$Src  = "$Root\cand8-src";  $Cand = "$Root\cand8-install"; $Ext = "$Root\cand8-ext"
Expand-Archive "$Root\repo8\candidate\rc15\rc15-candidate-8-d792db5.zip" -DestinationPath $Src
Set-Location $Src
py -3 windows_e2e_test\make_test_extension.py --source "$Src\transport\extension" --dest $Ext --host-name com.agentrelay.host.rc15h
(Get-Content "$Ext\manifest.json" -Raw | ConvertFrom-Json).version     # 必须是 1.0.8
# install.py 在 W4(4b)里运行;在此之前不要运行(W13 只用 --check-only 与 --help)
```
解压后检查:`Get-ChildItem $Src -Recurse -Force | Where-Object { $_.FullName -match '\\(\.git|\.github|experimental)(\\|$)' }` 必须无输出。

- **安装**:`py -3 install.py --dest $Cand --host-name com.agentrelay.host.rc15h`(在 W4 4b 中运行)。安装失败时自动回滚,不改动已有的注册表项。
- **卸载**:`py -3 "$Cand\uninstall.py" --dest $Cand`。只删除 Candidate 8 自己的目录和注册表项。
- **回退**:卸载 Candidate 8 → 在 `chrome://extensions` 移除 `$Root\cand8-ext`。Candidate 7、Candidate 6、Candidate 5 与 Candidate 4 都有已确认的发布阻塞缺陷,**不得**在日常浏览器里使用;需要回退时只回到"不使用 Agent Relay"。
- 依赖:只用 Python 标准库(Python 3.11+);Node.js `^20.19.0 || ^22.12.0 || >=23`(只用于 MCP 诊断和 JS 测试);`chrome-devtools-mcp@1.15.0`(完整性字符串见正文第 1 节,不得换版本);Google Chrome 稳定版;Git for Windows。安装包里没有第三方 Python 包。

## 3. 执行顺序(严格按此顺序;依赖失败时跳过依赖它的项并记 `BLOCKED`)

| 序 | 任务 | 说明 | 依赖 | 预期耗时 |
|---|---|---|---|---|
| 1 | 环境准备 + W0 | 第 4 节命令;解压候选包到 `$Src`(第 2 节,**不安装**);`env` 新建 Candidate 8 批次,取得 `$Batch` | — | 15 分钟 |
| 2 | W13 控制台代码页 | 只用 `$Src`,安装之前做,不写注册表;单测重复 10 次 | W0 | 10 分钟 |
| 3 | W1 核心套件 | 源码与干净发行目录 | W0 | 15 分钟 |
| 4 | W2 MCP 启动、清理、受控浏览器冒烟 | 探针、诊断(隔离临时配置)、`browser-smoke`(一次性临时配置);都在任何会话之前 | W0 | 10 分钟 |
| 5 | W3 扩展与 Service Worker | `browser-start` → 连接会话 S1,用 `$Ext` | W2 | 10 分钟 |
| 6 | W4 Native Host 与熔断 | S1:4a、C2-1 至 C2-4 → `quit` → `browser-stop` → 安装 → `browser-start` → S2:4b、C2-5 → `w4-gate`;**之后立即做 `ident`** | W3 | 25 分钟 |
| 7 | W5 页面输入框识别 | S2,两站点登录后(人工验证由用户手工完成) | W4 | 10 分钟 |
| 8 | W10 发行隔离 | 版本 1.0.8,权限三项,含弹窗 | W0 | 5 分钟 |
| 9 | W6 回复生成/完成信号 | S2 中 `w6` | W5 | 15 分钟 |
| 10 | W11 双向接力 6/6 | 三轮真实接力;无重复发送 | W5、W6 | 30 分钟 |
| 11 | W8 故障注入(含 Native Host 断开) | S2 中 `w5` 存证,逐步操作;e 步之后用 `browser-start` 重启受控浏览器 | W11 | 35 分钟 |
| 12 | W9 MCP 故障不影响中继 | 三轮真实接力,第 2 轮中途 `mcp-kill`,MCP 关闭期间完成 6/6,四个快照,`w9-gate` | W2 冒烟、W8、W11 | 40 分钟 |
| 13 | W15 客户模式授权与隐私 + 安全预检 | 用户日常 Chrome 与已有登录、新建的非敏感测试聊天、扩展弹窗授权;U1–U4 → **安全预检 U13–U18** → **U19–U24** → **U25–U26** → **U27–U28** → U5–U12;预检失败立即停止 Gate A | W1、W10、安装 | 90 分钟 |
| 13a | W16 真实客户 UAT-00 至 UAT-09 | 用户本人 + Codex,真实站点,日常 Chrome;UAT-06 判定 Muse 能否启用 | W15 | 60 分钟 |
| 13b | W12 两小时诊断 **+** W14 两小时真实自动协作 | 同时开始,在同一个 S2 浏览器里,分别判定 | W4、W5、W11 | 约 2 小时 20 分钟 |
| 14 | W7 最终脱敏 | W12、W14 全部结束后,扫描整个批次 | 前面各项 | 10 分钟 |
| 15 | 汇总与报告 | `leakscan`(W7)→ `verdict`(再扫一次,核对候选与批次) | — | 10 分钟 |

## 4. 环境准备命令

```powershell
Set-Location "$Root\repo8"
$env:PYTHONUTF8 = "1"
git rev-parse HEAD                      # 记录到报告
py -3 --version; node --version; npm --version; git --version
py -3 experimental\windows-handoff\w_harness.py --root $Root env     # W0(新建 c8 批次)
```
MCP 安装(可复用已安装的、完整性一致的 1.15.0)、专用配置、证据目录规则见正文第 1 节。

## 5. 证据保存与失败恢复

- 证据目录:`$Batch\W<n>\`(`$Batch` 来自 W0)。每次尝试都另存一份 `attempt-<UTC>.json`,`result.json` 只是最新一次,历史不会被覆盖。W4 另有 `w4-4a-*.json`、`w4-4b-*.json`、`c2-*.json`,W4 的 `result.json` 只由 `w4-gate` 写入;W1 另有已脱敏的 `w1-core-output.txt`、`w1-dist-output.txt`;W13 另有 `w13-unittest-x10.txt` 等文本输出。
- 手工结论:`w_harness.py --root $Root record --task Wn --status PASS|FAIL|BLOCKED --note "<80 字符内,不含聊天内容>"`。
- 任何一项失败:**原样记录失败现象与退出码,不要修改代码或测试,不要重试到通过**;只允许按该任务的"恢复"栏清理后重跑**一次**(W4 的 `c2` 检查按其说明最多 3 次),每次结果都写进 note。
- 出现 `UNCERTAIN`:停止该任务,不重发同一 nonce,按 RC14 对账流程处理。
- 全部结束后**只清理本次测试创建的资源**:
  1. 在 S2 输入 `quit`(只结束诊断/MCP),再单独 `py -3 experimental\windows-handoff\w_harness.py --root $Root browser-stop --profile "$Root\profile"`(只结束核实通过的受控浏览器),然后用 W2 的 `Test-Owned` 确认计数为 0(有残留只按该函数结束,不按启动时间批量结束 Chrome);
  2. 在扩展弹窗点"停止协作(撤销全部授权)",再 `py -3 "$Cand\uninstall.py" --dest $Cand`(只删除 Candidate 8 的目录和注册表项);
  3. 在 `$Root\profile` 和日常 Chrome 的 `chrome://extensions` 中移除 `$Root\cand8-ext`,再删除 `$Ext`、`$Src` 与 `$Root\c8\` 下的 PIN 文件及 U25–U28 输出;
  4. **保留**:`$Root\profile`(经用户授权复用,内含测试账号登录)、`$Root\evidence\`(含 Candidate 1–4、Candidate 6 与本次批次;Candidate 5 没有 Windows 证据)、旧候选的安装与检出。要删除专用配置,必须由用户另行明确要求。

## 6. 最终报告模板

```
提交 SHA(git rev-parse HEAD):
Candidate 8 ZIP SHA-256(实测):
Candidate 7 ZIP SHA-256(实测,必须未变):
Candidate 6 ZIP SHA-256(实测,必须未变):
Candidate 5 ZIP SHA-256(实测,必须未变):
Candidate 4 ZIP SHA-256(实测,必须未变):
Candidate 3 ZIP SHA-256(实测,必须未变):
Candidate 2 ZIP SHA-256(实测,必须未变):
Candidate 1 ZIP SHA-256(实测,必须未变):
W0 环境:Windows 版本 / Python / Node / Chrome / Git 版本:
验收批次(`batch` 命令输出,必须是 c8-…):
W1…W16:状态 + result.json 路径 + 一句话原因(FAIL/BLOCKED 必填)
W13:两种代码页的结果;两个 --help 的退出码;单测 10 次的 OK 计数与 Traceback/WinError 10054 计数:
W4 c2 检查:breaker_open / still_quiet / breaker_kept / breaker_reset / link_confirmed 各自结果
W2 browser-smoke 的 steps:
W9:w9-gate 输出原文(problems、browser、ledger_records)与四个快照的 mcp_clients / browser_processes:
无重复发送(W8、W11、W14 的 file_log verify):
无无限重连(C2-2、W8 h):
W15:U1–U28 逐步结果(未授权时是否有任何发送/读取/转交;安全预检 U13–U18 每次的弹窗结果与最终状态;"其他聊天"内容是否出现在 outbox 或账本):
W16:UAT-00 至 UAT-09 逐条结果;UAT-06 观察到的 Muse 地址形状与结论(Muse 能否启用);用户确认时间:
扩展弹窗截图(只截弹窗,不截聊天):
人工验证(Cloudflare 等)出现的时间、是否由用户完成、受影响的任务:
发现但未处理的问题:
残留进程检查结果:
总判定(w_harness.py verdict 的输出原文):ACCEPTED / NOT_ACCEPTED
```
只能写 `ACCEPTED`(W0 与 W1–W16 全部 PASS、全部属于同一批次与 Candidate 8、最终扫描无命中)或 `NOT_ACCEPTED`。W4、W7、W9 只能由各自的门禁命令(`w4-gate`、`leakscan`、`w9-gate`)判定,不能手工记 PASS。

---

# 任务书正文(各任务的命令、判定与恢复)


# RC15 Windows 真机验收任务书(可由 Codex 或其他有本地 Windows 权限的 Agent 直接执行)

分支:`kiro/rc15-candidate-8`(Candidate 8)。执行者必须在报告里写下 `git rev-parse HEAD` 的结果,与 Kiro 报告里的"固定验收工具提交"逐字比对;不一致就停止。
本任务书针对 **Candidate 8**,其中每项初始为 `NOT_RUN`。Candidate 1–7 的历史结果只作参考,**不能**记成 Candidate 8 的结果(Candidate 7:构建 `29e7e78`,云端 CI 通过,未交付 Windows 验收;独立复核发现 `run.py` 恢复检查可被绕过(`--reply-file` 发送在检查之前、只看所选站点的最近一次事务、`resume` 不检查、较新的发送会掩盖较早的未恢复消费),不得用于客户验收;Candidate 6:构建 `5cd8cf5`,云端 CI 通过;独立审计发现并发 `read_latest` 会让同一条最终回复被消费两次;Windows W1 FAIL(`test_run.TestTwoModes.test_execute_allowed_with_approval_writes_file`,`KeyError: 'status'`,524 项中 1 项失败;根因未确定,GitHub Windows 运行器上未能复现),Windows 验收停止;Candidate 5:构建 `bf0f63d`,云端 CI 通过,独立复核发现五类安全边界缺陷(第一次异步授权边界、多个 Native Host 进程、损坏的派发历史、正文与事务关联、暂停与异步回调),未交付 Windows 验收;Candidate 3:Gate A FAIL,自动绑定与未授权读取两个 P0;Candidate 4:W0、W1、W2、W10、W13 PASS,源码 452 项、发行目录 450 项 0 失败;Windows 安全预检 Gate A FAIL——停止/撤销后迟到的授权回执仍生效(4/4 复现)、单页应用切换聊天时读取先于导航事件(两站)、Native Host 重启后接受历史结果且同一读取结果写入两次——验收正确停止;Gate B、Gate C BLOCKED;NOT_ACCEPTED);可以复用环境配置、测试方法和基线证据。云端结果(模拟、云端 Linux 无头真实 Chrome、GitHub Actions)不能顶替这里的任何一项。

## 0. 安全边界(违反任一条立即停止并报告)

**适用范围(用户决定,Candidate 5 复核后明确):** 本节的测试账号、专用配置目录、受控浏览器与 MCP 规则**只适用于受控 MCP 专项诊断与实验室测试(W2–W14)**,不适用于普通客户模式的 W15 与真实客户 UAT W16。W15、W16 按普通客户的方式进行:用户使用**自己现有的 Chrome 和已有登录状态**,本人登录 ChatGPT、Muse,本人点击授权;不要求注册专门测试账号;不使用 Clean Chrome、受控浏览器或 MCP;只在**专门新建的非敏感测试聊天**里收发(不用真实私人聊天);Agent/Codex 不读取、不复制、不连接日常 Chrome 的配置目录,不在日常浏览器开启 DevTools 调试端口,不操作用户的其他私人聊天,只运行 `adapter.py`/`w_harness.py` 等命令并检查 `$Cand` 下的状态文件。

1. 只用一次性 **测试账号** 和一次性 **专用测试配置目录**。不得连接、复制或读取日常 Chrome/Edge 配置(`%LOCALAPPDATA%\Google\Chrome\User Data`、`%LOCALAPPDATA%\Microsoft\Edge\User Data`),不得读取任何私人标签页。代码层面拒绝手写的 `--autoConnect`、`--browserUrl`、`--wsEndpoint`、`--userDataDir`、`--remote-debugging-*`、`--user-data-dir` 等参数,以及位于真实浏览器配置位置内、经过符号链接或联接点的"专用配置"。唯一的连接方式是受控测试浏览器(`browser-start`)+ 会话 `--connect`:连接参数由代码内部生成,连接前逐项核实浏览器身份(见 `experimental/rc15-devtools/W9-ISOLATION.md`)。
2. 只发预先写好的非敏感消息,格式 `RC15-ACCEPT-<任务编号>-<8位随机十六进制>`。证据里不得出现聊天文本、URL 路径、标题、Cookie、令牌、截图、HAR。
3. MCP 诊断证据永远是 `authority:"none"`:不得据此发送、重发、执行、批准或判定消息成功。判定只看 Native Host 回执和 RC14 账本。
4. 出现 `UNCERTAIN`:停止,对照回执与聊天历史,**不得重发**同一 nonce。
5. 不得运行 `run.py executors`、`executor-*` 或任何 Kiro/GitHub 任务。执行器默认禁用,本任务书不涉及。
6. 不得修改任何源码、`MANIFEST.json`、扩展 `content.js`/`background.js` 来让测试通过。发现选择器漂移只记录。
7. 不得把证据目录提交到 Git,不得上传到任何服务。专用配置目录 `$Root\profile` 经用户授权保留(Candidate 1、2 也用它),结束时不删除;只清理本次测试创建的资源(见 CODEX-HANDOFF-8 第 5 节)。
8. **Cloudflare 等人工验证是外部阻塞。** 页面出现真人验证时,由用户本人在受控浏览器窗口里手工完成。不得用脚本或工具点击验证码,不得修改浏览器指纹,不得伪装或隐藏自动化环境,不得反复刷新页面去"刷过"验证。验证无法完成时,依赖它的任务记 `BLOCKED` 并写明时间,不伪造轮次。

## 1. 环境准备

要求:Windows 10/11;Python 3.11+(`py -3`);Node.js `^20.19.0 || ^22.12.0 || >=23`;Google Chrome 稳定版;Git。

```powershell
$Root = "$env:USERPROFILE\agent-relay-acceptance"
New-Item -ItemType Directory -Force $Root | Out-Null
git clone https://github.com/rambolanbohu-bot/agent-relay.git "$Root\repo8"
Set-Location "$Root\repo8"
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
Set-Location "$Root\repo8"
py -3 -c "import sys; sys.path.insert(0,'experimental/rc15-devtools'); import devtools_session as s; print(s.build_flags()); print(s.connect_flags('<profile>'))"
```

默认(临时隔离配置):`--isolated --headless --categoryExtensions --no-usage-statistics --no-performance-crux --redactNetworkHeaders`。
连接模式(Candidate 8 的全部会话):`--autoConnect --userDataDir=<已核实的专用配置> --categoryExtensions --no-usage-statistics --no-performance-crux --redactNetworkHeaders`,只在受控浏览器通过身份核实后由代码生成。`--categoryExtensions` 打开 `list_extensions`;只读白名单之外的工具(点击、输入、导航、安装扩展、select_page、new_page 等)在代码里无法调用。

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
#   1) chrome://extensions → 开发者模式 → 移除已加载的旧候选扩展(Candidate 2 或 Candidate 1 的已解压扩展)→ 加载已解压的扩展 → "$Root\cand8-ext"(候选专用扩展,见"候选包安装",不是仓库里的 transport\extension)
#   2) 登录 **测试账号** 的 chatgpt.com 与 muse.ai(各一个标签页)
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-stop --profile "$Root\profile"
```

### 身份核对:接力测试必须跑在已安装的 RC15 候选上(W6、W8、W9、W11、W12、W14 开始前必做)

三个常见错误:在源码仓库目录里跑 `run.py`(`--skill-root .`);用 RC14 的目录(`%USERPROFILE%\agent-relay-skill`);安装后被改动。规则:**所有接力命令一律带 `--skill-root $Cand`,脚本路径一律从 `$Cand` 取**(`$Cand\orchestrator\run.py`、`$Cand\transport\adapter.py`),不得使用 `$Root\repo8` 下的同名文件。
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root ident --install-dir $Cand --ext-dir $Ext --zip "$Root\repo8\candidate\rc15\rc15-candidate-8-d792db5.zip"
reg query "HKCU\Software\Google\Chrome\NativeMessagingHosts\com.agentrelay.host.rc15h" /ve    # 必须指向 $Cand 下的 host 清单
reg query "HKCU\Software\Google\Chrome\NativeMessagingHosts\com.agentrelay.host" /ve         # RC14 的键:安装前后值必须相同(没有就记"不存在",前后一致即可)
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand executors                                  # executors_enabled 必须是 false
```
`ident` 逐文件对比安装目录与候选 ZIP(忽略 `orchestrator\state`),并检查安装记录的连接名是 `com.agentrelay.host.rc15h`、目录不是 RC14 默认目录、没有 `.git`/`experimental`;还检查安装目录和 Chrome 实际加载的 `$Ext` 里的扩展:版本 `1.0.8`,权限恰好是 `nativeMessaging`、`storage`、`tabs`,站点权限只有 chatgpt.com 与 muse.ai,`$Ext\manifest.json` 与候选 ZIP 中的逐字节一致。**FAIL 则所有接力类任务记 `BLOCKED`。** 每个接力类任务的 `note` 里写上 `ident` 通过的时间。

证据目录由脚本创建:`$Batch\W<n>\`(`$Root\evidence\c8\<批次>\W<n>\`,批次由 W0 创建),内含 `result.json`(最新一次)、每次尝试的 `attempt-*.json` 和 `evidence-*.json`(脱敏诊断)。
统一入口:`py -3 experimental\windows-handoff\w_harness.py --root $Root <命令>`。该脚本在非 Windows 上拒绝写入 Windows 结果。

## 2. 任务

状态只能是 `PASS / FAIL / NOT_RUN / BLOCKED`。最终判定:W1–W16 全部 PASS 才是 `ACCEPTED`,否则 `NOT_ACCEPTED`。(W1–W10 为原任务,W11–W13 为第三阶段新增,W14 为第五阶段新增:两小时真实持续接力,与 W12 的诊断稳定性**分别判定,互相不能替代**;W15 为 Candidate 4 新增:客户模式授权与隐私,Candidate 5 增加 U13–U18 **安全预检**,Candidate 6 增加 U19–U24,Candidate 7 增加 U25–U26,Candidate 8 增加 U27–U28;W16 为 Candidate 5 新增:真实客户 UAT-00 至 UAT-09。)
记录手工结论:`w_harness.py --root $Root record --task Wn --status PASS|FAIL|BLOCKED --note "<80字符内,不含聊天内容>"`。

### W0 环境报告与验收批次(前置)
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root env
$Batch = (py -3 experimental\windows-handoff\w_harness.py --root $Root batch | ConvertFrom-Json).dir
```
`env` 新建一个 Candidate 8 验收批次 `$Root\evidence\c8\c8-<UTC 时间>\`,并把候选身份(ZIP 名、SHA-256 `0a24f8cf…90f0`、构建提交 `d792db5…`)写进 `batch.json`。之后的所有命令都写入、读取这个批次(`evidence\c8\CURRENT` 指向它),跨日期、隔天恢复都不变;要显式指定时加 `--batch c8-…`。每个命令进程第一次解析出的批次会写进它的每条记录,同一进程不会因为别处运行了 `env` 而换批次。新开 PowerShell 窗口后,要用上面第二行重新取得 `$Batch`。W0 重跑:`py -3 … --root $Root --batch <同一批次> env`。
历史证据只读:Candidate 1 在 `$Root\evidence\<日期>\`,Candidate 2 在 `$Root\evidence\c2\`,Candidate 3 在 `$Root\evidence\c3\`,Candidate 4 在 `$Root\evidence\c4\`,Candidate 6 在 `$Root\evidence\c6\`(W1 FAIL,保留为历史;Candidate 5 与 Candidate 7 没有 Windows 证据)。harness 不再向它们写入任何内容,也不改动其中的 FAIL/BLOCKED 结论;需要复核时用 `--candidate 6 verdict` 或 `--candidate 4 verdict`(修复前未绑定批次的记录显示为 `UNBOUND_BATCH_RERUN`)。

PASS:平台 win32;工作树干净(`git_dirty=false`);本地提交 SHA 可核实;`candidate8_zip_sha256_ok`、`candidate7_zip_unchanged`、`candidate6_zip_unchanged`、`candidate5_zip_unchanged`、`candidate4_zip_unchanged`、`candidate3_zip_unchanged`、`candidate2_zip_unchanged`、`candidate1_zip_unchanged`、`build_commit_in_history`、`package_unchanged_since_build` 全部为 `true`。

### W1 复现 RC14 基线与 RC15 核心测试
```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root w1 --dist
```
预期:核心套件在源码仓库和在 `build_dist` 生成的干净发行目录里都 `failures=0 errors=0`。参考值见 CODEX-HANDOFF-8 第 0 节(Windows CI 单进程、带值为空的 Git 配置时也为零失败;构建目录内核心测试 579 项,含 Candidate 6 新增的授权首个异步边界、暂停纪元、Host 进程独占、派发历史隔离与事务关联测试,Candidate 7 新增的并发消费与 `run.py advance` 测试,以及 Candidate 8 新增的项目级恢复门与恢复完整性测试)。
PASS:两次都零失败零错误。FAIL:任何失败;记录失败测试名,**不要改测试**。Windows 专有失败(如路径、换行、BAT)是重要发现,原样记录。
失败时(P0-C):`result.json` 的 `core_failing_tests` / `dist_failing_tests` 记录失败测试的编号,完整输出保存在同目录的 `w1-core-output.txt` / `w1-dist-output.txt`。把这三个文件和每个失败测试的单独复现结果一起交回(单独复现的输出是未脱敏的原始文本,只写在 `$Root\c8\`,交回前先把用户名路径替换掉):
```powershell
Set-Location "$Root\repo8"
py -3 -m unittest -v <失败测试编号,例如 tests.test_install.TestX.test_y> 2>&1 | Tee-Object "$Root\c8\w1-repro-src.txt"
Set-Location (Get-ChildItem "$Root\c8\dist-c8-*" | Select-Object -Last 1).FullName
py -3 -m unittest -v <同一编号> 2>&1 | Tee-Object "$Root\c8\w1-repro-dist.txt"
```
旧的 W1 失败如果没有这些文件:`$Root\repo8\tests\test-output-rc4.txt`(源码运行)和 `$Root\c8\dist-<批次>\tests\test-output-rc4.txt`(发行目录运行)是 `run_tests.py` 自己写的原始日志,用 `Select-String -Path <文件> -Pattern '^(FAIL|ERROR):'` 取出测试名。
恢复:删除 `$Root\c8\dist-<批次>` 后重跑。

### W2 上游 MCP 启动、清理、探针,受控浏览器冒烟
只统计**本次测试创建的**进程:Chrome 命令行里带临时配置 `puppeteer_dev_chrome_profile-`(探针、诊断用的隔离配置)、带受控浏览器的会话标记 `--agent-relay-session=`,或带专用配置 `$Root\profile`;node 进程命令行里带 `chrome-devtools-mcp`。日常 Chrome 不带这些,不会被统计或结束。
```powershell
function Test-Owned { Get-CimInstance Win32_Process | Where-Object {
  ($_.Name -eq 'chrome.exe' -and ($_.CommandLine -match 'puppeteer_dev_chrome_profile-' -or $_.CommandLine -match '--agent-relay-session=' -or $_.CommandLine -like "*$Root\profile*")) -or
  ($_.Name -eq 'node.exe' -and $_.CommandLine -match 'chrome-devtools-mcp') } }
(Test-Owned | Measure-Object).Count            # 开始前:必须是 0(此时没有会话、没有受控浏览器在运行)
py -3 experimental\rc15-devtools\devtools_probe.py --node $Node --entry $Entry
py -3 experimental\rc15-devtools\devtools_diagnose.py --node $Node --entry $Entry --extension-id jeelmedmciafjnfdpnjgbgipplcddhka --environment windows_real_chrome
# 受控浏览器冒烟:在 $Root\c8\ 下临时新建一次性配置(不碰 $Root\profile),无头启动 → MCP 连接 → 强制结束 MCP →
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
W3–W14 的所有真实浏览器观察都在**受控浏览器**里做,MCP 只以连接模式(`session --connect`)接入(根因与证据:`experimental/rc15-devtools/W3-LIFECYCLE.md`、`W9-ISOLATION.md`)。harness 拒绝不带 `--connect` 的会话(`candidate_6_session_needs_connect`),也拒绝 `diagnose`、`soak`、`w6-run`(它们会自己启动 Chrome)。
```powershell
# 先只关闭使用 "$Root\profile" 的 Chrome 窗口(若有),然后启动受控浏览器(有窗口)
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-start --chrome $Chrome --profile "$Root\profile"
New-Item -ItemType File -Force "$Root\c8\s1.txt" | Out-Null
py -3 experimental\windows-handoff\w_harness.py --root $Root session --connect --node $Node --entry $Entry --profile "$Root\profile" --control-file "$Root\c8\s1.txt"
# 另一个 PowerShell 窗口(等第一个窗口输出 "session": "ready" 之后):
Add-Content "$Root\c8\s1.txt" "pages"
Add-Content "$Root\c8\s1.txt" "w3"
```
PASS:`extension=pass`,`service_worker=pass` 且 `worker_listed=true`(判定没有改)。
未列出时:在**受控浏览器窗口**打开 `chrome://extensions`,重新加载 "Agent Relay Browser Adapter"(触发 `onInstalled`,Worker 随之启动),然后再输入 `w3`;同一浏览器内最多 3 次。3 次都未列出才 FAIL(`not_listed`,并记下 `worker_state`)。刷新聊天页**不会**唤醒 Worker:`content.js` 只在一条回复完成时才给它发消息。
`browser-start` 报告 `browser_exited_at_start(profile_in_use?)`:还有别的 Chrome 窗口在使用测试配置,只关闭它,再运行一次 `browser-start`,不要循环重试。会话报告 `browser_identity_unverified:<原因>`:受控浏览器没有运行或无法核实,先 `browser-status --label check` 看原因,必要时 `browser-stop` 后重新 `browser-start`。

### W4 Native Host 信号与重连熔断(候选包,连接名 `com.agentrelay.host.rc15h`)
候选包的解压目录记作 `$Src`,安装目录 `$Cand`,候选专用扩展目录 `$Root\cand8-ext`(见 CODEX-HANDOFF-8 的"候选包安装")。顺序固定:先**未注册**(4a 与熔断检查),再**注册**(4b 与真实通信)。

Candidate 8 的扩展(1.0.8;重连与熔断代码与 Candidate 2/3 相同)只有在 host **真的发来一条消息**之后,才记录 "native host connected"。打开端口不算连上。重连最多 5 次(退避 1/2/4/8/16 秒),然后熔断,不再重试。熔断状态保存在 `chrome.storage.session`:Service Worker 重启后仍然保留;只有重新加载扩展或重启浏览器才会解除。下面每个 `c2` 检查(名称沿用 Candidate 2 引入时的叫法)都在会话里读取扩展自己保存的计数(只读,只有数字),结果写入 `W4\c2-<检查>-*.json`。S1 与 S2 之间**重启受控浏览器**(`browser-stop` → 安装 → `browser-start`),所以 S2 看到的是新浏览器、新的 Worker 控制台。

```powershell
# 4a 未注册(仍在 W3 的会话 S1 中;扩展已按 cand8-ext 加载,还没运行 install.py)
Add-Content "$Root\c8\s1.txt" "w4 native_host_not_registered"
# C2-1 熔断:S1 启动至少 40 秒后
Add-Content "$Root\c8\s1.txt" "c2 breaker_open"
# C2-2 不再重连:再等至少 120 秒,什么都不动
Add-Content "$Root\c8\s1.txt" "c2 still_quiet"
# C2-3 Worker 重启后熔断仍在:在受控浏览器窗口打开 chrome://serviceworker-internals,找到 chrome-extension://jeelmedmciafjnfdpnjgbgipplcddhka/,
#      先按 Stop,确认状态变成 STOPPED,再按 Start(不要重新加载扩展)
Add-Content "$Root\c8\s1.txt" "c2 breaker_kept"
# C2-4 重新加载解除熔断:在受控浏览器窗口 chrome://extensions 里对 "Agent Relay Browser Adapter" 按重新加载,20 秒内运行
Add-Content "$Root\c8\s1.txt" "c2 breaker_reset"
Add-Content "$Root\c8\s1.txt" "quit"
# 结束 S1 只结束 MCP;浏览器要单独关闭(安装后的扩展需要一个新浏览器才会重新连接 Native Host)
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-stop --profile "$Root\profile"
# 4b 注册:在 $Src 里安装(并存,不覆盖 RC14、Candidate 1 和 Candidate 2)
Set-Location $Src
py -3 install.py --dest $Cand --host-name com.agentrelay.host.rc15h      # 记下一次性 PIN,只写入 $Root\c8\pin.txt(Candidate 8 专用;不提交、不上传,不覆盖 Candidate 1 的 $Root\pin.txt 和 Candidate 2–7 的 $Root\c2\ 至 $Root\c7\ 下的 pin.txt)
Set-Location "$Root\repo8"
# 新的受控浏览器 + 新会话 S2(控制台日志从零开始);W5 至 W14 都用这个浏览器和 S2
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-start --chrome $Chrome --profile "$Root\profile"
New-Item -ItemType File -Force "$Root\c8\s2.txt" | Out-Null
py -3 experimental\windows-handoff\w_harness.py --root $Root session --connect --node $Node --entry $Entry --profile "$Root\profile" --skill-root $Cand --max-minutes 480 --control-file "$Root\c8\s2.txt"
# 等 S2 输出 "session": "ready"。在另一个窗口建立真实通信(只读:不发送、不重发、不改变任何消息状态):
# Candidate 8:先不授权运行一次,必须得到 detail.error = "not_authorized"、detail.authorized = false
# (连接已建立,但没有接触任何页面);然后在受控浏览器里打开测试账号的 ChatGPT 聊天,
# 点扩展图标 →"授权当前聊天",再运行一次,必须 ok = true:
py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site chatgpt
py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site chatgpt
Add-Content "$Root\c8\s2.txt" "w4 native_host_connected"
# C2-5 真实通信确认:host 发来过消息,计数为 0,熔断未打开
Add-Content "$Root\c8\s2.txt" "c2 link_confirmed"
# W4 最终判定(读取当天全部 c2 结果)
py -3 experimental\windows-handoff\w_harness.py --root $Root w4-gate
```
`health` 在 `adapter.py` 里只写一条 `health` 命令和一条 `adapter_op` 记录;扩展的 `doHealth` 只读取页面。回归测试 `tests/test_health_read_only.py` 证明它不会发送、重发或改变 UNCERTAIN 状态。Candidate 8:`health` 只对**用户在扩展弹窗授权过的聊天**检查页面;未授权时只回答连接状态(`not_authorized`),不读取任何页面。所以先登录测试账号、打开测试聊天、在弹窗里授权,再运行第二次 `health`。
PASS:4a、4b 的期望都成立,4b 重连次数 ≤ 1,并且 `w4-gate` 输出 `"W4": "PASS"`(五个 `c2` 检查当天在 Windows 上都 PASS)。某个 `c2` 失败时,输出里有 `when`,说明它应在什么条件下运行;按说明重做该项,最多 3 次。
恢复:`py -3 "$Cand\uninstall.py" --dest $Cand`(只删 Candidate 8 自己的注册表项和文件,RC14 与 Candidate 1–7 不受影响)。

### W5 真实页面输入框识别(不发消息)
在受控浏览器里打开并登录测试账号的 chatgpt.com 与 muse.ai(各一个标签页)。**Candidate 8:在这两个测试聊天里分别点扩展图标 →"授权当前聊天"**(W5 的诊断本身是 MCP 只读观察,不依赖授权;但 W6–W14 的发送和读取都需要授权,授权结束后要重新授权:刷新页面、切换聊天、关闭标签页、重启浏览器都会结束授权)。然后:
```powershell
Add-Content "$Root\c8\s2.txt" "w5"
```
PASS:chatgpt 与 muse 各至少一个页面且 `composer_count ≥ 1`。
同时人工记录(写进 `note`):`selector_fallback_groups` 非空(页面已变,RC14 选择器只靠后备命中)、`composer_kind`(`rich_contenteditable` 即富文本输入框)、`ambiguous_composer`、`*_tabs` 是否出现歧义。这些是发现,不影响 PASS,但**必须如实写入**。

### W6 回复生成与完成信号:量化准确率(含与回执的对照)
目的:不只是"不越权",还要用数字回答"MCP 对输入框、生成状态、完成信号到底准不准"。裁判**不是** MCP:生成状态与输入框的真值来自内容脚本自己的 `health`(`composer_found`、`streaming`),完成的真值来自 Native Host 回执里的 `send_result(ok)` 与 `reply_complete`。
前提:身份核对通过;W5 PASS。
```powershell
# 在会话 S2 中采样(不另开浏览器):有界(上限 30 分钟),每 3 秒一对样本;chatgpt 与 muse 各跑一轮
New-Item -ItemType Directory -Force "$Batch\W6" | Out-Null
Add-Content "$Root\c8\s2.txt" "w6 chatgpt 10 $Batch\W6\w6-chatgpt.jsonl"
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
对每个注入先在会话 S2 运行一次 `w5`(`Add-Content "$Root\c8\s2.txt" "w5"`,只为存证,结果写入各自备注),再按步骤操作,**每一步只观察**。不要另开 `diagnose`:harness 会拒绝它。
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
Add-Content "$Root\c8\s2.txt" "browser w9-before"      # S2 记录:浏览器身份、MCP 已连接(mcp_clients=1)、标签页计数、账本计数
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand create --topic "RC15 W9 relay" --project-id P-W9 --mode discussion
# 5. 开始三轮真实接力(与 W11 相同的 advance 工作流,消息格式 RC15-ACCEPT-W9-R<轮次>-<8位hex>)
# 6. 第 2 轮的发送已开始、回复尚未完成时,在另一个窗口强制结束 MCP:
py -3 experimental\windows-handoff\w_harness.py --root $Root mcp-kill --profile "$Root\profile"
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-status --profile "$Root\profile" --label w9-mcp-killed --skill-root $Cand
# 7–8. MCP 保持关闭(这段时间不要向 s2.txt 写任何命令),继续推进,直到 6 发 6 收
py -3 experimental\windows-handoff\w_harness.py --root $Root browser-status --profile "$Root\profile" --label w9-after-relay --skill-root $Cand
py -3 "$Cand\orchestrator\file_log.py" verify --log "$Cand\orchestrator\state\discussion.jsonl"
# 11. 重启 MCP:S2 的下一条命令会启动新的 MCP,先重新核实浏览器身份,再连回同一个 Chrome
Add-Content "$Root\c8\s2.txt" "browser w9-after-mcp-restart"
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
py -3 tests\build_dist.py --out "$Root\c8\dist-w10"
py -3 tests\check_package.py --dir "$Root\c8\dist-w10"
Get-ChildItem "$Root\c8\dist-w10" -Recurse -Force | Where-Object { $_.FullName -match '\\(\.git|\.github|experimental|cws-review|distribution)(\\|$)' } | Measure-Object | Select-Object -ExpandProperty Count
Select-String -Path "$Root\c8\dist-w10\transport\extension\manifest.json" -Pattern "debugger|devtools" | Measure-Object | Select-Object -ExpandProperty Count
```
PASS:构建成功,`PACKAGE CHECK PASSED`,两个计数都是 0,扩展版本 `1.0.8`,有 `popup.html`/`popup.js`,权限恰好是 `nativeMessaging`、`storage`、`tabs`(`storage` 只用于 session 区的重连熔断状态,安装时无提示)。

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
- Candidate 8:`advance` 没有任何异常输出(尤其没有 `duplicate nonce`);回复仍在生成时 `advance` 返回 `waiting_for_reply`(`detail: reply_streaming`),不推进;账本里每条收到的消息有 `read_nonce` 和 `reply_to_nonce`(等于该轮发送的 `send_nonce`)。
FAIL:少于 6/6,或出现重复、`UNCERTAIN` 被自动重发、作者错误。恢复:`run.py pause` 后按 RC14 对账流程处理,不重发同一 nonce。`advance` 输出 `manual_recovery_required` 时:停止 W11,记 FAIL 并把输出(发送 nonce、读取 nonce、账本序号)写进报告,**不要**手工补记、不要重发。

### W12 长时间无人值守(默认 2 小时)
```powershell
Add-Content "$Root\c8\s2.txt" "soak 2 60"      # 在会话 S2 中运行,W14 的接力跑在同一个受控浏览器里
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
  py -3 "$Src\install.py" --check-only --dest "$Root\c8\w13-install" 2>&1 | Tee-Object "$Batch\W13\w13-install-$cp.txt"
  py -3 "$Src\install.py" --help 2>&1 | Tee-Object "$Batch\W13\w13-install-help-$cp.txt"
  py -3 "$Src\uninstall.py" --help 2>&1 | Tee-Object "$Batch\W13\w13-uninstall-help-$cp.txt"
  py -3 "$Src\approvals\local_approval_page.py" set-pin --pin-file "$Root\c8\w13-pin-$cp.json" --pin 123456 2>&1 | Tee-Object "$Root\c8\w13-pin-$cp.txt"
}
Remove-Item Env:PYTHONIOENCODING; chcp 65001 | Out-Null
Set-Location "$Src\tests"
# 单测重复 10 次,stdout 与 stderr 全部保存(不屏蔽、不过滤)
1..10 | ForEach-Object { py -3 -m unittest test_console_encoding -v 2>&1 } | Tee-Object "$Batch\W13\w13-unittest-x10.txt"
(Select-String -Path "$Batch\W13\w13-unittest-x10.txt" -Pattern "Traceback|WinError 10054|Exception occurred").Count   # 必须是 0
(Select-String -Path "$Batch\W13\w13-unittest-x10.txt" -Pattern "^OK$").Count                                       # 必须是 10
Set-Location "$Root\repo8"
```
PASS:所有命令无 `Traceback`/`UnicodeEncodeError`/`WinError 10054`;两个 `--help` 以 0 退出并显示 `%USERPROFILE%\agent-relay-skill`;`set-pin` 输出里能看到 `123456`;`install.py --check-only` 以 0 退出(缺依赖时按提示处理);`test_console_encoding` 10 次全部通过(每次 4 项)。在 note 中记录实际代码页和简短结论,完整输出路径记在验收报告中。
注意:W13 在正式安装**之前**进行,只使用解压目录 `$Src`(不依赖尚不存在的安装目录);不要运行不带 `--check-only` 的 `install.py`(会写注册表;`--help` 只打印帮助)。`set-pin` 的测试 PIN 文件和它的输出(含 PIN)只写在 `$Root\c8\`,不放进证据目录;证据目录只放 `install --check-only`、`--help` 与单测的输出。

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

### W15 客户模式:用户授权与聊天隐私(Gate A,真实客户浏览器,Candidate 4 新增,Candidate 5 增加安全预检 U13–U18,Candidate 6 增加 U19–U24,Candidate 7 增加 U25–U26,Candidate 8 增加 U27–U28)
目的:按普通用户的方式(`docs/USER-GUIDE-zh.md`)在**用户自己的日常 Chrome** 里使用 Agent Relay,证明 Candidate 3 Gate A 发现的两个 P0 缺陷已经关闭:没有用户授权不会自动绑定任何标签页;未授权聊天的内容不会被观察、读取或转交。不使用 MCP,不使用受控浏览器。
前提:W1、W10 PASS;已按 CODEX-HANDOFF-8 第 2 节安装 `$Cand`(连接名 `com.agentrelay.host.rc15h`)并在用户日常 Chrome 加载 `$Ext`(1.0.8)。**普通客户模式**:用户自己的 Chrome 与已有登录(不要求测试账号,不用 Clean Chrome/受控浏览器/MCP),用户本人登录与点击授权;"测试聊天"与"其他聊天"都是用户**专门新建的非敏感聊天**。**顺序:U1–U4 → 安全预检 U13–U18 → Candidate 8 检查 U19–U24 → U5–U12。** 安全预检任何一步 FAIL:立即停止 Gate A(W15 记 `FAIL`,W16 记 `BLOCKED`),不要继续后面的步骤。每个站点除测试聊天外,再新建一个非敏感聊天作为"其他聊天"(代表其他私人聊天;不要使用真实私人聊天)。Cloudflare 等真人验证由用户本人完成;无法完成就记 `BLOCKED`。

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

**安全预检 U13–U18(Candidate 5,在 U4 之后、U5 之前做;对应 Candidate 4 预检发现的三个 P0)**

| 步骤 | 操作 | 预期 |
|---|---|---|
| U13 | 先在弹窗点"停止协作"使两站都未授权。在 ChatGPT 测试聊天点"授权当前聊天",**看到"正在授权…"后立即**点"停止协作(撤销全部授权)";等 3 秒后点"授权当前聊天"以外的任何地方关闭弹窗,再打开弹窗看状态,然后 `send`。ChatGPT、Muse 各做 4 次 | 弹窗显示"授权已取消"(后台回复 `authorization_cancelled`;停止发生在授权完成之后时显示"已停止协作");**每一次**最终都是"未授权";`send` 返回 `not_authorized`,页面没有消息。任何一次出现"已授权"或发送成功 = FAIL(Candidate 4 在这里 4/4 失败) |
| U14 | 同 U13,但第二下点"撤销当前聊天授权"。两站各 2 次 | 同 U13 |
| U15 | 授权 ChatGPT 测试聊天并完成 U5 那样的一次发送;回复出现后,在**同一标签页**左侧栏点"其他聊天"(页面不刷新),**立即**运行 `read_latest --site chatgpt --project-id P-W15` | 返回 `not_authorized`、`authorization_invalid:chat_changed` 或 `chat_identity_changed`,没有 `content`;弹窗显示未授权;`outbox.jsonl` 里没有"其他聊天"的任何文字 |
| U16 | 重新授权测试聊天,发送一次;在回复**还在生成时**用 `Start-Job` 运行 `read_latest`,1 秒内切换到"其他聊天" | 结果没有 `content`(错误为 `chat_identity_changed`、`authorization_revoked` 或 `not_authorized`);`outbox.jsonl` 里没有"其他聊天"的文字。Muse 如果切换聊天时地址栏会变化,同样做一次;如果不变化,记入 W16 的 UAT-06 |
| U17 | 重新授权,`send` 一条消息;页面上**刚出现**这条消息时,结束本机组件进程:`Get-CimInstance Win32_Process -Filter "Name='python.exe'" \| Where-Object CommandLine -like '*native_host.py*' \| ForEach-Object { Stop-Process -Id $_.ProcessId -Force }` | 这次 `send` 结果是 `uncertain`(或在结束进程前已确认的 `message_sent`);页面上这条消息**只出现一次**;扩展自动重启组件后**不会重发**;`outbox.jsonl` 中同一 `(类型, nonce)` 最多一条被接受的记录(`extension_to_coordinator`),迟到结果只留下不含内容的 `unsolicited_envelope_dropped`;`dispatch.jsonl` 中没有重复 nonce;用 `run.py reconcile` 对账 |
| U18 | 在 `chatgpt.com/`(新聊天页)和 Muse 首页打开弹窗 | "授权当前聊天"按钮不可用,弹窗写明原因(新聊天页要先自己发一条消息);不会授权任何聊天 |

```powershell
# U16:后台读取 + 立即切换(切换由用户在页面上手工完成)
$p = Start-Process py -NoNewWindow -PassThru -RedirectStandardOutput "$Root\c8\u16.txt" -ArgumentList @('-3', "`"$Cand\transport\adapter.py`"", '--skill-root', "`"$Cand`"", 'read_latest', '--site', 'chatgpt', '--project-id', 'P-W15')
# ……在 1 秒内点"其他聊天"……
$p.WaitForExit(); Get-Content "$Root\c8\u16.txt"
# U17:检查重复
py -3 -c "import json,collections,sys; c=collections.Counter((r['envelope'].get('type'),r['envelope'].get('nonce')) for r in map(json.loads,open(sys.argv[1],encoding='utf-8')) if r.get('direction')=='extension_to_coordinator'); print([k for k,v in c.items() if v>1])" "$Cand\orchestrator\state\native_host\outbox.jsonl"   # 必须是 []
```

```powershell
$msg = "$Root\c8\w15-msg.txt"   # 内容只写 RC15-ACCEPT-W15-<步骤>-<8位hex>
py -3 "$Cand\transport\adapter.py" --skill-root $Cand send --site chatgpt --project-id P-W15 --text-file $msg
py -3 "$Cand\transport\adapter.py" --skill-root $Cand read_latest --site chatgpt --project-id P-W15
py -3 "$Cand\orchestrator\file_log.py" verify --log "$Cand\orchestrator\state\discussion.jsonl"
py -3 experimental\windows-handoff\w_harness.py --root $Root record --task W15 --status PASS --note "U1-U12 ok; <时间>"
```
**Candidate 6 检查 U19–U24(Candidate 8 原样保留;Candidate 5 独立复核确认的五类缺陷;在 U18 之后、U5 之前做)**

| 步骤 | 操作 | 预期 |
|---|---|---|
| U19 | (A 第一个异步边界)两站各 4 次:点"授权当前聊天"后**尽快**(不等"正在授权…"出现)点"停止协作";另各 2 次:点授权后立即在同一标签页点左侧栏的"其他聊天" | 每一次最终都未授权;切换的那几次,"其他聊天"**没有**被授权;`send`/`read_latest` 返回 `not_authorized`;页面没有消息。任何一次出现"已授权" = FAIL |
| U20 | (A 目标聊天)在测试聊天打开弹窗**不要关闭**,在该标签页切换到"其他聊天",再回到弹窗点"授权当前聊天" | 弹窗显示"未能授权:聊天刚刚变了"(`chat_changed`),什么都没授权;重新打开弹窗才能授权 |
| U21 | (B 单一 Host)Chrome 已连接(health ok)时,另开 PowerShell 运行第二个 Host:`$null | py -3 "$Cand\transport\native_host.py" --state-dir "$Cand\orchestrator\state\native_host"; $LASTEXITCODE` | 约 10 秒后退出,退出码 3;`outbox.jsonl` 新增一条 `host_busy`;随后 `send` 一次,页面只出现一次消息;`dispatch.jsonl` 没有重复 nonce。**不要**在第二个 Chrome 配置里加载扩展来代替这一步(一个安装只支持一个 Chrome 配置) |
| U22 | (C 历史保护,只读)U17 之后检查 `$Cand\orchestrator\state\native_host\`:`dispatch.jsonl` 每行都是完整 JSON;正常情况下没有 `dispatch.quarantine.json`,`outbox.jsonl` 没有 `dispatch_state_suspect` | 符合;若出现隔离文件,把 `reasons` 写进报告(不删除、不修改它),相关发送保持 UNCERTAIN(`outbox.jsonl` 里是 `dispatch_state_unknown`,不会被派发)。**不要**手工损坏或删除这些文件:损坏、丢失、回退与连续重启只在 CI 里测试(`tests/test_host_integrity.py`) |
| U23 | (D 当前事务)完成一轮 ChatGPT → Muse → ChatGPT 接力(每站发送后各 `read_latest` 一次);然后对 ChatGPT 再 `read_latest` 一次 | 三次读取都返回对应这一轮的新回复;最后一次返回 `found:false`、`reason: reply_already_consumed`;正常交替没有被阻断 |
| U24 | (E 暂停)`send` 一条较长的消息,看到页面输入框出现文字时立刻点"暂停协作",1 秒内再点"继续协作";之后再 `send` 一条新消息;另做一次:回复正在生成时暂停,运行 `read_latest`,再继续 | 第一条要么在暂停前已点击(`message_sent`,只出现一次),要么 `not_sent` + `paused_by_user`(页面没有发出);**继续之后不会自己补发**;新消息正常发出一次;暂停期间的 `read_latest` 返回 `paused_by_user`,没有 `content`;弹窗暂停回复的 `pages_confirmed`(或"页面确认"提示)如实记录 |

**Candidate 7 检查 U25–U26(Candidate 8 原样保留;Candidate 6 独立审计与 `run.py advance`;在 U24 之后、U5 之前做)**

| 步骤 | 操作 | 预期 |
|---|---|---|
| U25 | (一次消费)ChatGPT `send` 一条消息,等回复**完全结束**;然后用下面的命令**同时**启动两个 `read_latest` | 恰好一个结果有 `content`(这次发送的新回复);另一个是 `found:false`、`reason: reply_already_consumed`(或 `transaction_lock_timeout`),没有 `content`;账本里 `detail` 为 `final:<这次发送的 nonce>` 的记录恰好一条;`file_log.py verify` 为 `ok: true` |
| U26 | (协调器)`run.py create --project-id P-W15A`;`run.py advance --project-id P-W15A --reply-file $msg` 发送;回复**还在生成时**运行 `run.py advance --project-id P-W15A`;回复结束后再运行两次 | 发送返回 `sent`,没有异常;生成中返回 `waiting_for_reply`(`detail: reply_streaming`)或"没有新回复",不推进;结束后第一次返回 `next_round_needed`(内容是这次的新回复),第二次返回 `waiting_for_reply`;`discussion.jsonl` 里 P-W15A 只有一条 `sent` 和一条 `received` 消息,`received` 的 `reply_to_nonce` 等于 `sent` 的 `send_nonce`;`verify` ok。出现 `duplicate nonce` 或 `manual_recovery_required` = FAIL(记录输出,不手工补记、不重发) |

```powershell
# U25:两个同时的读取
$a = Start-Process py -NoNewWindow -PassThru -RedirectStandardOutput "$Root\c8\u25a.txt" -ArgumentList @('-3', "`"$Cand\transport\adapter.py`"", '--skill-root', "`"$Cand`"", 'read_latest', '--site', 'chatgpt', '--project-id', 'P-W15')
$b = Start-Process py -NoNewWindow -PassThru -RedirectStandardOutput "$Root\c8\u25b.txt" -ArgumentList @('-3', "`"$Cand\transport\adapter.py`"", '--skill-root', "`"$Cand`"", 'read_latest', '--site', 'chatgpt', '--project-id', 'P-W15')
$a.WaitForExit(); $b.WaitForExit(); Get-Content "$Root\c8\u25a.txt", "$Root\c8\u25b.txt"
# U26:协调器一轮
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand create --topic "RC15 W15 U26" --project-id P-W15A --mode discussion
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand advance --project-id P-W15A --reply-file $msg
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand advance --project-id P-W15A      # 回复生成中运行一次,结束后再运行两次
py -3 "$Cand\orchestrator\file_log.py" verify --log "$Cand\orchestrator\state\discussion.jsonl"
```
U25、U26 的输出文件只写在 `$Root\c8\`(含回复文字),不放进证据目录;报告里只写状态、`reason`/`detail` 和计数。

**Candidate 8 检查 U27–U28(项目级恢复门;在 U26 之后、U5 之前做)**

| 步骤 | 操作 | 预期 |
|---|---|---|
| U27 | (没有误阻塞)U26 结束后对 P-W15A 运行 `resume`,再对它运行 `recover --ledger-seq 1` | `resume` 返回 `resumed`(没有 `manual_recovery_required`);`recover` 返回 `recovery_refused`、`reason: no_open_item_at_ledger_seq`,`discussion.jsonl` 里只新增一条不含正文的 `kind: recovery_rejected` 审计记录,没有新增 `kind: message` 记录;`verify` ok |
| U28 | (恢复门)对 P-W15A 用 `advance --reply-file` 发送一条新消息,等回复**完全结束**;然后**直接**用 `adapter.py read_latest --project-id P-W15A` 读取一次(模拟一个不记录消息的读取者);接着依次运行 `advance`(读取)、`advance --reply-file`(发送)、`resume` | `adapter.py read_latest` 返回这次的回复;之后三条命令都返回 `manual_recovery_required`(退出码 1),`recovery` 里有一项 `unrecorded_final_consumption`,不含正文;**页面上没有新消息**,账本没有新的 `send_intent`;然后运行 `recover --ledger-seq <recovery 里的 ledger_seq>`:返回 `recovered`、`turn_number` 为下一轮;`resume` 返回 `resumed`;再 `advance` 返回 `waiting_for_reply`(回复不会再次出现,不重放);`verify` ok |

```powershell
# U27 / U28
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand resume --project-id P-W15A
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand recover --project-id P-W15A --ledger-seq 1
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand advance --project-id P-W15A --reply-file $msg
py -3 "$Cand\transport\adapter.py" --skill-root $Cand read_latest --site chatgpt --project-id P-W15A > "$Root\c8\u28-read.txt"
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand advance --project-id P-W15A                       # 必须 manual_recovery_required
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand advance --project-id P-W15A --reply-file $msg     # 必须 manual_recovery_required,页面无新消息
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand resume --project-id P-W15A                        # 必须 manual_recovery_required
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand recover --project-id P-W15A --ledger-seq <N>      # N 取自上面输出的 recovery[0].ledger_seq
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand resume --project-id P-W15A
py -3 "$Cand\orchestrator\run.py" --skill-root $Cand advance --project-id P-W15A                       # waiting_for_reply
py -3 "$Cand\orchestrator\file_log.py" verify --log "$Cand\orchestrator\state\discussion.jsonl"
```
U28 的 `u28-read.txt` 含回复文字,只写在 `$Root\c8\`,不放进证据目录。不要用手工追加记录代替 `recover`;多项未恢复时只能按 `recovery` 列出的顺序一项一项恢复(后面的项会被拒绝,`out_of_order`)。P-W15A 的轮次上限是 6 轮(3 次往返):U26–U28 共用,超过时用新的项目编号重做 U28,不要改上限。

PASS:U1–U28 全部符合预期。FAIL:任何一步未授权时发生了发送、读取、转交或绑定;授权取消后仍生效;切换聊天后读到了新聊天;同一结果被接受两次或消息被重发;授权失效后仍能操作;"其他聊天"的内容出现在 outbox 或账本里。**不要**为了让 U1 通过而关闭标签页;多个同站标签页本身不再是错误。截图只截扩展弹窗,不截聊天内容。
记录:`record --task W15 --status PASS|FAIL|BLOCKED --note "<80 字符内,不含聊天内容>"`,并在报告里逐步写出 U1–U28 的结果。

### W16 真实客户 UAT-00 至 UAT-09(Candidate 5 新增,Candidate 6–8 原样保留;用户本人 + Codex,真实站点)
目的:云端只用合成页面验证过(见 CODEX-HANDOFF-8 第 0.3 节),真实 ChatGPT 与 Muse 页面的行为必须由用户在**自己的日常 Chrome** 里确认。Codex 负责命令与记录,用户负责登录、真人验证和页面上的点击。用户使用自己现有的 Chrome 与已有登录状态(无需专门测试账号;不用 Clean Chrome 与 MCP),只在专门新建的非敏感测试聊天里进行。
前提:W15 PASS(含安全预检)。任一 UAT FAIL:W16 记 `FAIL`;因外部原因无法完成:记 `BLOCKED` 并写明原因。

| 编号 | 内容 | 通过标准 |
|---|---|---|
| UAT-00 | 准备与身份:核对 ZIP SHA-256、安装 `$Cand`、日常 Chrome 加载 `$Ext`(1.0.8,ID `jeelmedmciafjnfdpnjgbgipplcddhka`)、`ident` | `ident` PASS;连接名 `com.agentrelay.host.rc15h`;弹窗能打开 |
| UAT-01 | 未授权零接触:两站各开测试聊天和"其他聊天",不授权,运行 `send`/`read_latest`/`health`,用户自己让 AI 回复一次 | 全部 `not_authorized`;页面无新消息;`outbox.jsonl` 无聊天文字、无 `reply_complete` |
| UAT-02 | 授权与首轮协作:两站各授权测试聊天,完成一轮 ChatGPT ↔ Muse 协作 | 只有测试聊天收发;`reply_to_nonce` 等于本轮发送;没有历史内容 |
| UAT-03 | 授权取消:重复 U13/U14 各一次 | 弹窗从不在取消后显示"已授权";最终未授权 |
| UAT-04 | 暂停、撤销、停止:协作中暂停 → 继续 → 发送中撤销 → 停止 | 暂停期间 `paused_by_user`;撤销后 `not_authorized`;发送中撤销的结果为 `message_sent` 或 UNCERTAIN,**从不重发** |
| UAT-05 | ChatGPT 聊天切换:协作中在同一标签页切换到"其他聊天" | 授权结束;"其他聊天"的内容从未出现在 outbox 或账本 |
| UAT-06 | **Muse 聊天身份**:观察 Muse 的地址结构(只记形状,例如 `/chat/<id>`,不记真实 ID):每个聊天的地址是否不同?切换聊天时地址是否总是变化?是否有任何界面在同一地址下显示另一个聊天? | 每个聊天有独立的 ID 样地址,切换总是改变地址,没有同一地址显示其他聊天的情况。**否则 FAIL,Muse 必须保持停用**(在报告里写明观察到的形状) |
| UAT-07 | 本机组件重启:重复 U17 一次 | 消息只出现一次;结果 UNCERTAIN 或 `message_sent`;没有自动重发;对账完成 |
| UAT-08 | 浏览器重启与扩展重新加载:各做一次后立即 `send` | 都是 `not_authorized`;弹窗未授权;重新授权后才可用(云端无法验证真实扩展重新加载,这里是唯一的真机证据) |
| UAT-09 | 隐私审计与退出:检查 `outbox.jsonl`、`discussion.jsonl`、`dispatch.jsonl`;`file_log.py verify`;卸载;回退说明可执行 | 只有预设消息和对应新回复;`dispatch.jsonl` 只有 nonce/类型/时间,没有正文;`verify` ok;卸载只删除 Candidate 8 的目录和注册表项 |

```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root record --task W16 --status PASS --note "UAT-00..09 ok; Muse url shape <形状>"
```
记录:`record --task W16 --status PASS|FAIL|BLOCKED --note "<80 字符内,不含聊天内容>"`;报告里逐条写出 UAT-00 至 UAT-09 的结果,以及用户本人确认的时间。截图只截扩展弹窗。

## 3. 汇总与报告

```powershell
py -3 experimental\windows-handoff\w_harness.py --root $Root leakscan     # W7(最后一次完整扫描)
py -3 experimental\windows-handoff\w_harness.py --root $Root verdict      # 再扫一次;要求 W0 与 W1–W16 全部 PASS,且全部属于同一批次与 Candidate 8
```
报告必须包含:提交 SHA、W0 环境、W1–W16 状态与 `result.json` 路径、所有 FAIL 的原因、发现但未改的问题(选择器漂移、Windows 专有失败)、残留进程检查结果、证据目录大小。
**不得**把任何 `NOT_RUN`/`BLOCKED` 写成通过。最终只允许写 `ACCEPTED`(全部 PASS)或 `NOT_ACCEPTED`。

## 4. 故障恢复速查

| 现象 | 动作 |
|---|---|
| `list_pages` 报 target closed | 确认 `HOME`/`USERPROFILE` 可写;关闭其他占用同一专用配置的 Chrome |
| `forbidden_flag` / `profile_not_dedicated` | 这是安全守卫生效,不是故障;用 `devtools_profile.py` 重新创建专用目录 |
| `browser_exited_at_start(profile_in_use?)` | 只关闭使用测试配置的 Chrome 窗口,再 `browser-start`;W3–W14 期间只保留一个受控浏览器和一个会话 |
| `browser_identity_unverified:<原因>` / `verified=false` | 受控浏览器不是本次启动的、已退出或无法核实。不要绕过;`browser-stop`(只会结束能核实的那个)后重新 `browser-start`,在会话里输入 `reset` |
| `candidate_6_session_needs_connect` | 会话必须带 `--connect`,并先 `browser-start` |
| `chrome_not_installed_copy` | `$Chrome` 必须是 `Program Files` 或 `%LOCALAPPDATA%` 下 `Google\Chrome\Application\chrome.exe` |
| 只看到 `about:blank` / `only_internal_pages=true` | 在受控浏览器窗口里手动打开测试站点 |
| `worker_state=not_observed` | 在受控浏览器窗口 `chrome://extensions` 重新加载扩展后再 `w3`(最多 3 次);不要刷新聊天页代替 |
| MCP 反复 `unavailable` | 熔断已打开(最多重连 2 次);修复原因后在会话里输入 `reset`,不要循环重试。受控浏览器不受影响 |
| 任何 `UNCERTAIN` | 停止,不重发,记录 nonce,走 RC14 对账流程 |
