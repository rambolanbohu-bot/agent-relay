# RC15 开发状态与基线修正(Kiro 工作分支)

分支:`kiro/rc15-devtools-executor`,基于 `origin/dev/rc15-devtools` @ `09a9612`。
未改 `main`,未改 `dev/rc15-devtools`,未合并、未发布、未部署。
本文只记录已核实的事实;模拟测试、云端 Linux 真实浏览器测试、Windows 真机测试严格分开。

## 1. RC14 v6 与 RC15 的实际差异(`git diff main origin/dev/rc15-devtools`)

| 项目 | 事实 |
|---|---|
| 共同祖先 | `860801d`(main,RC14 v6 发布说明) |
| RC15 新增提交 | 3 个(`9883c75`、`08bd893`、`09a9612`),作者 rambolanbohu-bot,2026-12-03,提交说明相同 |
| 变更文件 | 仅 3 个新增文件,共 244 行,全部在 `experimental/rc15-devtools/` |
| 对 RC14 的改动 | **0 个**。RC14 的扩展、Native Host、协调器、审批门、测试、MANIFEST 均未改动 |
| `devtools_probe.py`(151 行) | 只读冒烟探针:经 stdio 协商 MCP,发现工具,调用 `list_pages` 与 `list_extensions`;报告只含固定状态码;启动参数含 `--isolated --headless --categoryExtensions --no-usage-statistics --no-performance-crux`,不含 `--autoConnect/--browserUrl/--wsEndpoint` |
| `test_devtools_probe.py`(49 行) | 6 项模拟测试,假传输,**非真实 Chrome**。我复跑 6/6 通过 |
| `README.md`(44 行) | 阶段 1 说明与 7 项后续门(复现 232 项、固定依赖版本、隔离 Chrome、扩展与 Service Worker 检测、与 Native Host 回执对照、异常场景、不进入 CWS/便携发行物、Gemini 适配器) |

与任务描述的对照:"MCP 工具发现与调用""隐私隔离设计""6/6 模拟测试"属实。
任务描述里的"MCP Server 生命周期管理"在原型里**只有启动和关闭**,没有重连、超时恢复、能力检测、诊断检查、脱敏层和证据落盘。这些是本分支补的部分。
仓库里另有 3 个 review 分支(`review/cws-rc14v6-20261124`、`review/cws-commerce-20261124`、`review/portable-rc14v6-20261125`),内容是 Chrome 商店候选包与 Windows 便携分发,与 RC15 无代码交集。本分支没有触碰它们。

## 2. 双层架构(保持不变)

```
RC14 传输层(不改):Chrome 扩展 ⇄ Native Host ⇄ Python 协调器 ⇄ 消息账本 ⇄ 审批门
RC15 诊断层(独立):Chrome DevTools MCP(上游,不重写)← devtools_session ← devtools_diagnostics → 脱敏证据
RC15 执行器(独立):Executor 接口 → Kiro Web + GitHub 后端 →(复用)file_log 账本 + approvals 审批门
```

隔离由测试强制(`test_relay_isolation.py`、`test_executors.py::CoreIsolationTests`):
- RC15 诊断模块不 import `orchestrator/transport/approvals`,也不碰 `state/`、inbox/outbox、PIN。
- RC14 核心代码不 import 任何 RC15 模块。
- 扩展 manifest 权限仍是 `nativeMessaging`、`tabs`,站点仍只有 chatgpt.com 与 muse.ai。
- MCP 不可用时:诊断命令以退出码 2 结束并输出固定原因,不抛异常,不写中继状态。

## 3. 基线缺陷(此前审计发现,本次复核)

| 编号 | 缺陷 | 状态 |
|---|---|---|
| D1 | `MANIFEST.json` 记录的是 CRLF 版本的哈希,仓库存的是 LF。29 个文件哈希不符,其中 27 个仅因换行符 | **已修**:新增 `.gitattributes`,对这 27 个文件按 CRLF 检出。检出后不符降为 2 个。只改检出行为,不改任何已存储文件 |
| D2 | `tests/rc14v5_b4_harness.js`、`tests/rc14v6_stop_harness.js` 与清单哈希不符,换行符无法解释 | **未改,需项目负责人决定**:不知道清单和已发布文件哪个是被审计的版本。另见 D3 |
| D3 | `rc14v5_b4_harness.js` 没有被任何 Python 测试引用;我用 node 直接运行:11 项检查中 `b4_unique_exact_prompt_new_reply_pass` 失败,`all_pass=false`,但进程退出码是 0 | **未改**:属于 RC14 冻结文件。孤立文件加"失败仍退出 0",CI 无法发现 |
| D4 | `tests/run_tests.py` 的 BATCHES 漏掉 `test_rc14_rich_editor` 与 `test_adapter_cli_encoding`,所以"232 项"不含它们 | **已核实**:这两个模块单独运行 2/2 通过(RC14 实际应为 234 项)。`run_rc15_tests.py --with-rc14-orphans` 会运行它们。BATCHES 本身未改(冻结文件) |
| D5 | `check_package` 的"真实包目录"测试(2 项)在 Git 检出上必败。原因不只是哈希:它会扫描 `.git/`,并把仓库里清单之外的公开文件(LICENSE、README、START-HERE、RELEASE-NOTES、`experimental/`)判为"未列入清单" | **未改**:这些测试面向打包后的 ZIP 目录,不是 Git 检出。RC15 发布前需要让发布门从干净导出目录运行并排除 `experimental/`(Gate 6)。这是发布工具改动,需要明确授权 |
| D6 | 无 CI、无 AGENTS.md、无 CONTRIBUTING.md | 未处理(超出范围) |
| D7 | 原型 README 里的示例入口 `build/src/index.js` 在 chrome-devtools-mcp 1.15.0 的 npm 包里不存在 | **已核实并记录**:实际入口是 `out/Default/gen/src/bin/chrome-devtools-mcp.js`。必须解析已安装包的 `bin` 字段(README 本来就写了"仅示例") |

RC14 batch 1+2+3 在 Linux 检出上的结果(此前审计):230/232 通过,失败的就是 D5 里的 2 项。本分支没有改动任何 RC14 文件,所以这个结果不变。

## 4. 本分支新增内容与证据等级

证据等级:**S** = 模拟(假 MCP 传输或假 GitHub);**C** = 真实上游 MCP + 真实 Chrome for Testing 151,运行在云端 Linux 无头;**W** = Windows 真机(本分支为 0)。

### 4.1 Chrome DevTools MCP 诊断层(`experimental/rc15-devtools/`)

| 模块 | 作用 | 证据 |
|---|---|---|
| `devtools_probe.py`(小改) | 抽出 `negotiate`/`discover_tools`;`StdioClient` 增加 `flags` 与 `alive()`。原有 6 项测试全部仍通过 | S |
| `devtools_session.py` | 生命周期:启动、关闭、最多 2 次带退避的重连、熔断(`unavailable`)、`reset`;隔离守卫(拒绝 `--autoConnect/--browserUrl/--wsEndpoint/--userDataDir/--no-isolated/--allowUnrestrictedPaths` 等);只读工具白名单(仅 `list_pages/list_extensions/list_console_messages/list_network_requests`);`evaluate_script` 只能执行模块内固定常量脚本;能力检测 | S + C |
| `devtools_diagnostics.py` | 扩展是否存在/启用、Service Worker 是否列出(区分"未列出可能只是休眠")、SW 里的 Native Host 信号(`native_host_not_registered/disconnected/connected`)、重连次数、控制台按类型计数加错误指纹、网络按来源类与状态类计数、DOM 输入框/发送按钮/停止按钮/助手节点计数与 `reply_state`(仅观察)、同站多标签歧义标记(对应适配器 `ambiguous_site_tabs` 规则) | S + C |
| `devtools_redact.py`、`devtools_evidence.py` | 来源分类(chatgpt/muse/extension_own/…);泄露扫描(URL、邮箱、凭据、长令牌、超长字符串);证据落盘前必须通过扫描,权限字段必须是 `authority:"none"`,环境标签必填(`simulated/cloud_linux_headless/windows_real_chrome`),文件不覆盖 | S + C |
| `devtools_diagnose.py` | 运维 CLI;退出码 0/2/3;MCP 故障只输出固定原因 | S + C |
| `test_relay_isolation.py` | 隔离与漂移测试:选择器与 `content.js` 同步;SW 日志字符串与 `background.js` 同步;扩展 ID 与 manifest `key` 推导一致 | 静态,对真实源码 |

测量得到的上游行为(1.15.0,云端 Linux):`list_network_requests` 返回完整 URL,查询串里的令牌原样出现;控制台消息带页面文本;`serviceWorkerId` 必须先经 `list_pages` 登记;RC14 扩展在无头 Chrome 里加载成功,扩展 ID 与 `EXTENSION_ID.txt` 一致;沙箱里没有注册 Native Host,SW 日志因此出现"native messaging host not found"和重连循环,被诊断层识别为 `native_host_not_registered`。所以脱敏层是必需的。

### 4.2 Executor Adapter 与 Kiro Web + GitHub(`experimental/rc15-executors/`)

| 模块 | 作用 | 证据 |
|---|---|---|
| `executor_base.py` | 通用接口:`TaskSpec`(含 SHA-256、凭据拒绝、长度上限 8000)、默认拒绝的授权器、提交事务复用 RC14 `file_log`(`send_intent → send_success/failed`;无法确认 → `send_uncertain`;不自动重发;`reconcile` 只查找证据,不提交) | S(用真实 `file_log`) |
| `kiro_github.py` | 经 `gh api` REST 提交:带 `kiro` 标签的 issue(或 `/kiro` 评论触发);隐藏标记便于对账;请求白名单只允许读,加 POST issue 与 POST 评论,合并、关闭、写分支、GraphQL 无法表达;公开仓库默认拒绝;无写权限、默认分支未保护(可选策略)拒绝;状态词汇含 `NEEDS_ATTENTION_SUSPECTED`(API 无法证明时才用"疑似");`collect` 只返回元数据:分支隔离标志、改动文件数、敏感路径(`MANIFEST.json`、`transport/extension/`、`approvals/`、`.github/workflows/` 等)、检查结论计数 | S(假 GitHub) |
| `approval_bridge.py` | 用真实 `ApprovalStore.check_execution` 做授权器;审批绑定 repo、task_id、spec 哈希、trigger;一次批准只能提交一次;改 spec 需要重新批准 | S(真实 ApprovalStore,测试用与 `test_approvals.py` 相同的凭证流程) |

**没有接入 `run.py`**:`EXECUTION_WHITELIST` 仍是 `("write_file",)`,有测试断言这一点。接入需要修改 RC14 核心文件,按你的要求"保留 RC14 全部功能",我没有擅自改。
**没有提供实时提交的 CLI**:一个任何人都能写的"授权文件"不是审批。实时提交只能通过 Python 接口配合 `approval_bridge`。

### 4.3 测试结果(本次运行)

| 套件 | 结果 | 等级 |
|---|---|---|
| rc15-devtools | 76 项,72 项运行通过,4 项(真实 Chrome)在未设置环境变量时跳过 | S |
| rc15-devtools 真实套件 `test_real_cloud_chrome.py` | 4/4 通过,连续 3 次运行均通过,收尾后无残留 chrome/MCP 进程 | **C**(云端 Linux,Chrome for Testing 151.0.7922.10,chrome-devtools-mcp 1.15.0) |
| rc15-executors | 37/37 通过 | S |
| 变异检查 | 8 项刻意破坏(放行合并、去掉授权、UNCERTAIN 记成失败、放行 click、放行 `--autoConnect`、去掉两处泄露扫描、`redact_text` 保留 URL)均被测试发现 | 测试有效性 |
| RC14 孤立模块 | 2/2 通过 | S |
| RC14 batch 1-3 | 本分支未改任何 RC14 文件;此前结果 230/232(D5) | S |

**这些都不是 Windows 真机通过。** C 级只证明:传输、解析、隔离参数、观察白名单、脱敏、以及真实 RC14 扩展在无头 Chrome 中的加载与 Service Worker 信号。它不涉及 chatgpt.com/muse.ai 真实页面、真实 Native Host、`agent-relay-host.exe`、有头 Windows Chrome,也没有任何消息发送。

## 5. 剩余任务

可在云端继续的:
1. 把 `executor_task` 接入 `run.py` 白名单与 `execute` 分发(需要你授权修改核心)。
2. 与 Native Host 回执对照的只读比对器(Gate 4):需要真实回执样本,当前仓库没有。
3. Gate 5 的故障注入:标签页重启、Worker 休眠、过期页面绑定、错误目标。需要真实浏览器与 Native Host,见下一节。
4. 让发布门从干净导出目录运行并排除 `experimental/`(D5)。

必须在 Windows 真机完成的:见 `WINDOWS-ACCEPTANCE-TASKS.md`。
需要你先决定的:D2、D3 的权威版本;是否授权修改 `run.py`;是否允许对一次性测试仓库做 Kiro 真实触发的 PoC。

## 6. Git 状态

- 工作分支:`kiro/rc15-devtools-executor`(从 `origin/dev/rc15-devtools@09a9612` 创建)。
- 未改:`main`、`dev/rc15-devtools`、3 个 review 分支、任何 RC14 源码、`MANIFEST.json`。
- 唯一对 RC14 范围外的既有文件的修改:`experimental/rc15-devtools/devtools_probe.py`(向后兼容的小重构,原测试全过)。
