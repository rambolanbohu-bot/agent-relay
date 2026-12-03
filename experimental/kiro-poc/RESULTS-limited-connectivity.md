# Kiro Web 有限连通性 PoC 结果(2026-12-03)

**这不是正式接入验收。** 范围经所有者授权调整:免费套餐无法给私有仓库分支保护,所以"基础连通性"与"正式安全验收"分开。本文件只记录前者。
仓库:`rambolanbohu-bot/agent-relay-kiro-poc`(私有、空白、一次性)。所有请求只发往该仓库,由 `poc_connectivity.py` 的白名单强制(官方仓库只允许读 `main` 的 SHA;合并、关闭、删除、写分支、写内容、改设置都无法表达,有测试)。
**没有**经过 Human Approval Gate,**没有**使用 Executor Adapter 的提交路径,所以**不能**当作适配器或审批的证据。正式执行器的安全检查没有被修改或放宽,执行器仍默认禁用。

## 不变量

| 项 | 测试前 | 测试后 | 结论 |
|---|---|---|---|
| 官方 `agent-relay` 的 `main` | `860801d3da6c72ecd42fba56509a3684cd4b2990` | 同 | 未变化 |
| PoC 仓库 `main` | `a4d0d18768cfef057c34e35f94444a9cf502b53d` | 同 | 未变化(Kiro 只开分支和 PR,没有直推) |
| 自动合并/发布/部署 | — | 无 | PR #2、#6 保持打开 |

## 真实结果

| 项 | 做法 | 结果 |
|---|---|---|
| **P2a API 创建 issue 时带 `kiro` 标签**(issue #1) | `POST /issues` 带 `labels:["kiro"]` | ✅ **有效**。约 30 秒内出现 Kiro 的评论,约 1 分钟内出现分支 `add-hello-kiro` 与 PR #2("Closes #1"),只改 `HELLO-KIRO.md`,内容与任务要求逐字节一致 |
| **P2b API 给已存在 issue 加 `kiro` 标签**(issue #4) | `POST /issues/4/labels` | ✅ **有效**。25 秒内 Kiro 评论,随后分支 `agent-relay/add-hello-kiro` 与 PR #6("Closes #4") |
| **P2c API 发 `/kiro` 评论**(issue #3) | 以 `rambolanbohu-bot` 发 `/kiro`,后又发 `/kiro please start this task` | ❌ **未观察到任何反应**:约 6–8 分钟无 Kiro 评论、无分支、无 PR。不能断言"永远无效"(可能有延迟或要求特定身份),但本次两种文本都没触发 |
| 重复加 `kiro` 标签(已触发的 #4) | 再次 `POST /labels` | 无新事件,无第二个会话 |
| 对已处理的 #1 再发 `/kiro` | API 评论 | 45 秒内无反应,无新会话/PR |
| 并发任务 | #1 与 #4 几乎同时运行 | 两个独立分支、两个 PR,互不串线(PR #2 只关联 #1,PR #6 只关联 #4) |
| 递归触发 | Kiro 自己的评论里含 `/kiro` 字样 | 没有新会话、没有新 issue;执行器代码不会响应评论内容 |
| P1 人工加标签 | issue #5 已创建**无标签**,等所有者手工加 | **NOT_RUN**(需要所有者操作) |

## 新发现(并已落入代码)

1. **Kiro 的启动信号可从 API 读到**:触发后,账号 `kiro-agent[bot]`(类型 Bot)会在 issue 里评论,并带 `https://app.kiro.dev/session/<uuid>`。这是任务已启动的唯一可靠证据和会话关联标识。
2. **PR 关联**:Kiro 的 PR 正文含 `Closes #<issue>`,**不含**我们的隐藏标记;现有 `#N` 匹配规则命中,标记匹配路径对 Kiro 无效。
3. **状态词汇**:此前无 PR 时一律报 `RUNNING`,这是猜测。现在 `RUNNING` 只在看到 Kiro bot 的启动评论后才报,否则是 `SUBMITTED`(例如 #3 报 `SUBMITTED`,#4 报 `PR_OPEN` 并带会话 ID)。这是对"没有证据不推测"的修复,不是安全检查的变更;有 4 项新测试(账号冒充、类型不符、评论文本不被复制、静默超时)。
4. 触发方式结论:**用标签(创建时或事后)**,不要用 `/kiro` 评论。执行器的 `comment` 触发方式在本次实测中无效,保持"未验证,不推荐"。

## 未完成与 BLOCKED

| 项 | 状态 | 原因 |
|---|---|---|
| 分支保护相关验收(Kiro 不能直推、PR 必需) | **BLOCKED** | 免费套餐不支持私有仓库分支保护;不购买、不改公开 |
| 适配器自动提交(经审批) | **NOT_RUN** | 需要所有者在本地审批页输入 PIN;未用模拟审批冒充 |
| P5 完整闭环 | **NOT_RUN** | 同上,且"讨论结论"环节需要真实 ChatGPT/Muse 接力 |
| P6:网络中断、状态查询超时、审批撤销、提交成功回执丢失、卡死任务、错误 PR 关联的真实测试 | **NOT_RUN**(模拟已覆盖) | 需要审批路径或需要人为制造故障 |
| 状态:需要人工介入、执行失败、超时 | **未观察到** | 本次任务都顺利;"Needs attention"在 GitHub 侧是否可见仍未知 |
| 任务完成(COMPLETED) | **未观察到** | 需要有人合并 PR;按要求不自动合并 |
| P7 Credits | **NOT_RUN** | 没有可读接口;需要所有者提供数字。**测试前余额没有记录**,所以即使现在读数也只能给出"之后"的值,不能给出差值,除非所有者有触发前的记录 |

## 对"正式接入"的结论

有限连通性 PoC **部分通过**:标签触发、启动识别、分支与 PR 关联、结果回传(只改一个文件、内容正确)在真实 Kiro Web 上成立。**这不等于正式接入通过**:分支保护 BLOCKED、审批路径未验证、评论触发无效、credits 未测、人工标签未测。`docs/poc/kiro-web-poc.json` **不生成**,`poc_verified` 保持 false,执行器继续默认禁用,正式仓库继续被拒绝。


## 附:分支保护限制记录(不要重复尝试)

所有者确认免费套餐无法给私有仓库设置分支保护。官方文档同样写明:受保护分支(及规则集)在公共仓库对 GitHub Free 可用,私有仓库需要 Pro/Team/Enterprise([REST 文档](https://docs.github.com/en/rest/branches/branch-protection)、[规则集文档](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets))。已作的决定:不购买 Pro/Team,不把仓库改为公开,不再试图通过 API 开启保护(会得到 403 并浪费一次尝试)。因此"Kiro 无法直推默认分支"这一项**无法用本仓库验证**;本次观察到的只是事实:Kiro 通过分支和 PR 工作,两个仓库的 `main` 未变,这**不是**保护被强制的证据。该验收项永久标 BLOCKED,直到有付费套餐的所有者另行决定。

## 附:收尾期只读检查(Codex 提交)

`03091ac` 之后 Codex 的提交 `f65244d`、`d53bda3` 只改 `experimental/`(W0 验收工具、任务书、`devtools_redact.find_leaks` 加了对敏感键名的检查),与本分支同一提交链,已用 rebase 接上(无冲突、未覆盖)。
