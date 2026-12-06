# Agent Relay V2 — 源码审查与复用清单（P0）

- 审查对象：`rambolanbohu-bot/agent-relay`。
- 本文件所在分支：`audit/v2-reuse`，从 `c47e53d` 切出，只新增本文件。
- 生产代码、`dev/agent-relay-oss-first`、`main`、Candidate 1–8 均未改动。
- Production Release：HOLD。

## 1. 历史版本与准确 SHA

| 版本 | SHA | 状态 | 说明 |
|---|---|---|---|
| RC14 v6 发布源码 | `23c6f06c…`（`git log` 中 `Publish audited RC14 v6 source code`，2026-11-23） | **已验证存在** | 仓库中最早的代码提交。发布说明 `docs/RC14-v6-RELEASE-NOTES.md`（`860801d`）记录 **ATTEMPT-11：一次运行 6/6 发送、6/6 回复**，有原生回执、作者、哈希、nonce 校验 |
| MCP 传输 PoC | `d45ec29` | 已验证存在 | `experimental/oss-first/`；官方 MCP 下的 3 轮合成接力 |
| 会话跟踪 / 身份 / 中文界面 | `a6ac90b` | 已验证存在 | `relay_app/`：新聊天 URL 跟随、身份抬头、@ 定向、中英界面 |
| 异常隔离 / 主持人替换 | `c47e53d` | 已验证存在 | 单个 Agent 异常隔离、额度检测、模型只读检查、综合者可替换、默认 2 轮 |
| Codex 与 Business 整合候选 | `7a392d1` | **不存在** | 本地 `git cat-file` 报 `Not a valid object name`，GitHub API 返回 HTTP 422；所有远端分支、PR、issue 中都没有。**本审查没有取得这份源码**，也没有假设其内容 |

关于“第一版真实双向通信”，需要区分：

- **已验证：** 仓库中能证明真实 ChatGPT ↔ Muse 双向通信的最早版本是 `23c6f06`（RC14 v6）。
  - 传输链路：`transport/extension/content.js`（页面识别、输入、发送确认、回复读取）、`transport/extension/background.js`（标签页路由）、`transport/native_host.py` + `agent-relay-host.exe`（Native Messaging 桥）、`transport/adapter.py`（发送事务、读取）、`orchestrator/run.py`（`advance` 推进）、`orchestrator/file_log.py`（账本）。
  - 证据只有发布说明里的结论。ATTEMPT-11 的原始记录不在仓库中。
  - 冻结 ZIP `81f3505b…` 无法从源码复现，见 `experimental/RC15-STATUS.md` 第 0a 节。
  - 更早的开发历史不在本仓库。
- **推断：** RC14 v6 的“双向”由 `run.py advance` 逐步推进：Muse 会话作为协调者生成文字，经扩展发给 ChatGPT，再读回回复。这不是两个网页 AI 之间的自动实时转发。`run.py` 把所有发出消息记为 `sender: muse` 也支持这一判断。
- **用户报告，未在仓库中：** Business 在 Windows 上，基于 `a6ac90b`/`c47e53d` 一线代码加未提交的现场修改（`relay_app/engine.py`、`relay_app/platforms.py`），完成了 ChatGPT ↔ Muse 第二轮交叉回复。该补丁至今没有出现在远端，**无法审查**。

## 2. 当前固定轮次机制与实时通信的差异

当前 `relay_app/engine.py`（`c47e53d`，726 行）的核心是轮次屏障：

| 点 | 当前（固定轮次） | V2 所需（实时群聊） |
|---|---|---|
| 推进 | `_run` 循环：`_next_plan` 决定本轮目标 → `_exchange` 给每个目标发同一轮任务 → **等所有目标都回复**才进入下一轮 | 任一 AI 完成发言即抓取、显示，**立即**转发给另一方；没有轮次屏障 |
| 消息内容 | 每轮由调度器重写一份任务（`build_prompt`：抬头、其他人最新观点摘录、AGREED/DISAGREE/STATUS 尾巴） | 转发对方的**原话**（带发送者抬头）；聊天窗口自己保留上下文，只发增量 |
| 结束 | `max_rounds`、`STATUS: CONVERGED`、`synthesis` 阶段、综合者 | 由人控制：暂停 / 停止 / 跳数预算；综合是可选的“请某 AI 总结” |
| 人类发言 | `add_requirement` 并入**下一轮**任务 | 立即显示并广播给两个 AI（忙则排队） |
| 忙碌 | 同轮内顺序发送；对方忙时整轮等待 | 每个 AI 一个独立队列；对方在生成时，消息排队，完成后合并成一条发送 |
| 状态不明 | 单个 Agent 暂停（`c47e53d` 已实现隔离） | 同样：该 AI 的队列冻结，不重发；另一方继续 |

结论：**废弃轮次调度层，保留它下面的传输、账本和安全层。**

## 3. 模块清单

### 3.1 直接复用（不改或只做极小改动）

| 文件 / 函数 | 理由 |
|---|---|
| `relay_app/browser.py`：`Browser.connect` / `disconnect` / `_call`（三工具白名单）/ `pages` / `bindable_tabs` / `pin` / `page_id` / `_transition_ok` / `script` / `_send` / `_read_latest` / `write` / `wait` | 官方 MCP 之上的全部页面操作：精确 URL 绑定、新聊天 URL 跟随（同标签页 + 文本核对）、插入并回车、发送确认、流式检测、额度横幅检测。V2 的“完成发言 → 抓取”就是现有 `_read_latest`（两次采样稳定且无 stop 按钮） |
| `relay_app/platforms.py`（`BUILTIN`、`classify`、`probe` / `insert` / `state`、`UNAVAILABLE`） | 平台配置化；ChatGPT、Muse 选择器来自 RC14 v6 的 `content.js`（`23c6f06` 中已有 `data-message-author-role`） |
| `experimental/rc15-devtools/devtools_probe.py`：`StdioClient`、`negotiate`、`discover_tools`；`devtools_diagnostics.py`：`parse_pages` | 现有 MCP stdio 客户端与页面列表解析，`browser.py` 已在用 |
| `transport/adapter.py`：`send`（`send_intent` → 确认 / `uncertain`，事务锁）、`read_latest`（一次消费、回复绑定当前事务）、`_recovery_blockers` | Candidate 8 审核过的“不重发、不重复消费” |
| `orchestrator/file_log.py`：`append_record`、`read_records`、`project_view`、`recovery_blockers`、`verify_log`、`send_reconciled` | 只追加、去重、fsync 的账本，恢复门，有效记录校验 |
| `orchestrator/locking.py`：`FileLock` | 跨进程锁 |
| `relay_app/registry.py` | 多 Agent、同平台多实例、名称唯一、URL 跟随 |
| `relay_app/server.py`：`make_handler`（仅 127.0.0.1、令牌 + Host 校验）、`serve`、`precheck`（模型只读检查） | 标准库，无新依赖 |
| `relay_app/static/`：`i18n.js`（中英字典）、群聊消息流、头像色、@ 按钮、状态芯片；vendor：Pico CSS、marked、DOMPurify | 已经是群聊形态 |
| `relay_app/engine.py` 的小函数：`parse_mentions`、`detect_lang`、`label`、`_uncertain`、`resolve_uncertain`、`recover`、`export_markdown` 的格式部分 | 与轮次无关 |
| `start.bat` / `start.sh`、`relay_app/package.json` + `package-lock.json` | 一键启动，MCP 固定版本 |

### 3.2 需要修改

| 文件 / 函数 | 改动 |
|---|---|
| `relay_app/engine.py` | 用约 200–300 行的实时路由器替换 `_run`、`_next_plan`、`_exchange`、`build_prompt`、`synthesis_prompt`（见第 5 节）。保留 `_send` / `_read` / `_record_sent` / `view` 的账本写法 |
| `browser.py` `_read_latest` 的回复绑定 | 现在绑定“发给该 Agent 的最后一条 sent 记录”。合并发送后仍然成立，无需改语义；需要在真实页面验证：**对方生成中时不插入**（`insert` 已拒绝 `reply_in_progress`） |
| `file_log.project_view`（`engine: multi` 规则） | 保持；新增的 `chat` 记录类型（人类发言）沿用 `user_input`，不进恢复门 |
| `server.py` 路由 | 由“讨论 / 轮次”改为“会话 / 发消息 / 暂停 / 停止 / 搜索” |
| `static/app.js` | 去掉轮次、模式、综合者等表单；保留消息流与输入栏 |

### 3.3 废弃（停止维护，保留在历史中）

- **`relay_app/engine.py` 的轮次层：** `_next_plan`、`plans` / `pairs`、`MODES`、`build_prompt` 的 AGREED/DISAGREE/STATUS 协议、`parse_reply` 的收敛判断、`synthesis` 阶段、`max_rounds`。
- **`experimental/oss-first/`：** PoC，已被 `relay_app` 取代。
- **旧扩展架构：** `transport/extension/*`（3,265 行）、`transport/native_host.py` + `native_host/*.c` + exe、`install.py` / `uninstall.py` 注册表安装、`windows_e2e_test/`、旧扩展与 Host 的测试（约 10,400 行）。
- **`orchestrator/run.py` 的 `advance` 流程：** V2 不使用。账本与恢复规则通过 `file_log` 复用。
- **RC15 验收工具：** `experimental/rc15-devtools` 中受控浏览器生命周期与 W9 隔离工具、`experimental/windows-handoff`（W0–W16）。

## 4. 开源依赖与许可证

| 依赖 | 版本 | 许可证 | 状态 |
|---|---|---|---|
| ChromeDevTools/chrome-devtools-mcp | **1.15.0**，`package-lock.json` 固定（`sha512-aTzn91oq…`）；npm 最新仍为 1.15.0（2026-12-02） | Apache-2.0 | 已在用。使用工具：`list_pages`、`evaluate_script`、`press_key`；`type_text` 在白名单中但当前未用 |
| Pico CSS | 2.1.1 | MIT | 已 vendored |
| marked | 15.0.12 | MIT | 已 vendored |
| DOMPurify | 3.5.1 | Apache-2.0 / MPL-2.0 | 已 vendored |
| SQLite FTS5（Python 标准库 `sqlite3`） | 沙箱 3.40.0，`fts5` + `trigram` 分词实测可用（中文子串检索命中） | Public domain | 未使用；零依赖 |
| Python 3.11+、Node.js ≥ 20.19 | — | PSF / MIT | 已要求 |

不引入：消息中间件、数据库服务、云端、AutoGen、LangGraph、Browser Use、Stagehand、前端框架（理由见 `experimental/oss-first/README.md` 第 1 节）。

## 5. 最小重造架构

```
人类输入 ─┐
          ▼
   Router（单进程，约 200–300 行，替换 engine._run）
     ├─ 每个 AI 一个 Agent 工作线程 + 待发队列
     │    状态：idle → sending → waiting_reply → idle
     │    完成发言（_read_latest 稳定、无 stop 按钮）→ 记账本 → 显示 → 投递给另一方的队列
     │    队列非空且本方 idle → 把排队消息合并为一条（每条带【发送者】抬头）→ Adapter.send
     ├─ 送达不明（uncertain）→ 该 AI 的队列冻结、不重发；等用户确认；另一方继续
     ├─ 额度 / 横幅 / 无回复 → 该 AI 暂停（沿用 c47e53d 的 issues 机制）
     └─ 防循环：AI↔AI 连续跳数预算（如 6，人类发言重置）+ 暂停 / 停止 + 总时长上限
          ▼
   Adapter + file_log（不变）：send_intent / 确认 / 一次消费 / 恢复门 / 项目锁
          ▼
   Browser（不变）→ chrome-devtools-mcp 1.15.0 → 用户日常 Chrome（autoConnect）
          ▼
   SQLite（可选，只做索引）：messages(seq, conv, sender, recipient, ts, text) + FTS5(trigram)
      从账本增量生成，可随时删除重建；账本仍是唯一权威记录
```

- **队列持久化：** 待发消息写入现有讨论 JSON（`pending`）。重启后，已确认送达的不再发；状态不明的进入“需确认”；未发出的继续排队。
- **Token：** 只发对方新增的原话，加一行抬头，不重复历史，因为聊天窗口自带上下文。合并排队消息，减少轮次。
- **成本估算（推断）：**
  - Router 与界面改造约 1–2 个开发日。
  - SQLite FTS 索引与搜索框约 0.5 日（标准库，约 60–80 行）。
  - 无新依赖。

## 6. 事实、推断、待验证

**已验证（本次在仓库或沙箱中核实）：**
- 上表中的 SHA 存在，`7a392d1` 不存在。
- RC14 v6 发布说明记录 ATTEMPT-11 为 6/6。
- `c47e53d` 的模块与函数清单如上；MCP 1.15.0 已固定，许可证为 Apache-2.0。
- SQLite FTS5 trigram 在 Python 3.11 / SQLite 3.40 可用。
- `relay_app` 定向测试在 `c47e53d` 时全部通过：engine 17/17、browser 9/9、恢复门 35/35。本次未重跑，因为代码未改。

**推断：**
- RC14 v6 的双向是协调者驱动，不是网页 AI 之间自动转发。
- 实时路由可完全复用现有传输与账本。
- Windows 版 Python 自带的 SQLite 通常包含 FTS5（trigram 需 3.34+），尚未在用户机器上确认。

**待验证（需要真实环境或缺失源码）：**
- **Business 补丁**（`relay_app/engine.py`、`relay_app/platforms.py`）与 `7a392d1` 的内容。
- **真实页面行为：** ChatGPT、Muse 当前页面上的选择器、插入回车提交、完成检测、额度横幅文字、模型按钮。
- **忙碌与合并：** 对方生成中时排队、完成后合并发送，在真实页面上的表现。
- **Chrome 授权：** 重连后 Chrome 弹出授权的频率。
- **Muse URL：** 新聊天与会话 URL 的规则（`platforms.py` 中为猜测）。

## 7. 建议的新开发基线

1. 新建 `dev/agent-relay-v2`，起点为 `c47e53d`（包含全部可复用模块与测试）。
2. **先**取得 Business 的现场补丁，作为 `c47e53d` 之上的第一个提交合入，并在审查后保留真实环境中有效的修改。若 `7a392d1` 被推送到远端，则以它为基线并重新核对本清单。
3. 第一个 V2 提交只做三件事：
   - 用实时 Router 替换轮次层；
   - 每个 AI 一个队列与跳数预算；
   - 界面改为单一群聊。

   不改 `browser.py`、`platforms.py`、`adapter.py`、`file_log.py`。
4. 之后再加 SQLite FTS 搜索。
