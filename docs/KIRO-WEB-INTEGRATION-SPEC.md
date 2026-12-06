# Kiro Web 接入技术规范(基于有限连通性 PoC 的真实观察)

状态:**草案,不是正式验收**。依据:2026-12-03 在一次性私有仓库 `rambolanbohu-bot/agent-relay-kiro-poc` 上的真实运行(`experimental/kiro-poc/RESULTS-limited-connectivity.md`、`results/`)。执行器继续默认禁用,`poc_verified=false`。每条结论都标注证据等级:**R** = 真实 Kiro 上观察到;**S** = 只在模拟里验证;**U** = 未验证。

## 1. 决策

| 项 | 决策 |
|---|---|
| 首选触发方式 | **GitHub Issue + `kiro` 标签**(创建 issue 时带标签,或事后给已有 issue 加标签)。执行器默认 `trigger: "label"` |
| `/kiro` API 评论 | **未验证(U),不作默认**。两种文本都没触发,保留代码路径但不推荐使用 |
| 人工加标签(`manual` 触发) | 代码已支持;真实结果 U(issue #5 等所有者操作) |
| 分支保护 | **不可验证**:免费套餐不支持私有仓库分支保护([GitHub REST 文档](https://docs.github.com/en/rest/branches/branch-protection) 与[规则集文档](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)都写明私有仓库需要 Pro/Team/Enterprise)。不再尝试;不购买、不改公开;相关验收永久标 BLOCKED,直到有付费套餐的所有者另行决定 |
| 安全标准 | 不降低。`default_branch_protected` 在结果里照实报告 `false`,不豁免 |

## 2. 真实观察到的流程(R)

```
Agent Relay → POST /repos/{poc}/issues  {title, body: <隐藏标记>+任务文本, labels:["kiro"]}
            (或:POST /issues 不带标签,随后 POST /issues/{n}/labels {"labels":["kiro"]})
GitHub      → issues.labeled 事件(actor = 打标签的账号)
Kiro        → ≈25–30 秒:issue 里出现评论,作者 kiro-agent[bot](type=Bot),
              内含 https://app.kiro.dev/session/<uuid>      ← 任务启动证据 + 会话 ID
            → ≈1 分钟:新分支(add-hello-kiro 或 agent-relay/add-hello-kiro)+ PR,
              作者 kiro-agent[bot],正文以 "Closes #<issue>" 结尾,不含我们的隐藏标记
            → PR 不合并;main 不变(两个仓库的 main SHA 前后一致)
```

观察到的数据:

| 数据 | 值 / 形态 |
|---|---|
| Kiro 账号 | `kiro-agent[bot]`,类型 `Bot` |
| 启动评论 | 固定句式 + 会话链接;长度 297 字符(两个任务一致);另含 `/kiro` 字样的使用提示 |
| 分支名 | 第一个任务 `add-hello-kiro`;第二个并发任务 `agent-relay/add-hello-kiro`(Kiro 自己避让重名) |
| PR | 1 个 commit、1 个文件(`added`,+1/−0),非草稿,`mergeable_state: clean`,无 CI 检查(仓库没有工作流) |
| 并发 | 两个标签同时在跑,两个会话 ID、两个分支、两个 PR,**互不串线** |
| 重复 | 对已触发 issue 再加一次标签:无新事件、无第二个会话;再发 `/kiro` 评论:无反应 |

## 3. Agent Relay 侧规范

### 3.1 发出什么

- Issue 标题 `[agent-relay] <title>`;正文 = 隐藏标记 `<!-- agent-relay-task:<task_id> sha256:<spec_sha256> -->` + 已批准的任务文本,**原样**,无其他内容。
- 触发:`labels:["kiro"]` 随 issue 一起创建。`kiro` 标签在仓库里不存在时由 GitHub 自动创建(R)。
- 任务文本不得含 `/kiro` 或"加 kiro 标签"字样(`spec_contains_trigger`),避免文本自己再触发。
- 白名单请求:读仓库元数据、读 issue/评论/PR/文件/检查;写只有 POST issue 与 POST issue 评论。**没有**加标签、合并、关闭、写分支的请求(PoC 里的"事后加标签"是测试专用工具做的,不在执行器里)。

### 3.2 读什么、怎么判状态

| 状态 | 依据(只读) | 证据等级 |
|---|---|---|
| `SUBMITTED` | 账本里 `send_success`;issue 存在;**尚无** Kiro bot 评论 | R(#3 报此状态) |
| `RUNNING` | issue 里有 `kiro-agent[bot]`(Bot)的评论 → 记录 `kiro_started=true` 与 `kiro_session_id`(只取 UUID 形状的链接,不复制评论文本) | R |
| `PR_OPEN` | 找到关联 PR 且为 open | R |
| `COMPLETED` | 关联 PR 已合并(**合并由人完成**) | S |
| `FAILED` | 关联 PR 被关闭未合并,或 issue 被关闭且无 PR | S |
| `NEEDS_ATTENTION_SUSPECTED` | 无 PR,且超过 `stall_after_seconds` 没有新活动。官方说"Needs attention"状态在 Kiro 侧存在,**GitHub 侧是否有可见信号:未知(U)**,所以只能叫"疑似" | U |
| `UNCERTAIN` | 提交结果不明;只有 `reconcile` 找到证据才解除 | S |
| 超时 | `task_timeout_seconds` 到期只报告 `operator_review`,不改状态 | S |

### 3.3 关联与回传(不串线)

关联键:issue 号 ↔ 任务 ID(隐藏标记)↔ Kiro 会话 ID(启动评论)↔ PR(正文 `#<issue>`,实测是 `Closes #<issue>`)。
`_linked_prs` 以 `#N`(整词,`#12` 不匹配 `#1`)或隐藏标记匹配;**对 Kiro,只有 `#N` 路径有效**(R)。风险:无关 PR 的正文提到 `#N` 会被误关联(U,真实误关联测试 NOT_RUN)。
回传内容(元数据):PR 号与地址、状态、分支名(净化)、改动文件数、敏感路径命中、分支隔离三项、检查结论计数、`kiro_session_id`。**不复制**评论、PR 标题或正文;所有外部名称经标识符字符集净化,结果带 `untrusted_external_data:true`。

## 4. 能力清单

| 能力 | 状态 |
|---|---|
| 标签触发(创建时) | **R** |
| 标签触发(事后加) | **R**(测试工具;执行器本身不加标签) |
| 启动识别(bot 评论 + 会话 ID) | **R** |
| 分支与 PR 关联(`Closes #N`) | **R** |
| 结果回传:改动文件、内容、分支隔离标志 | **R** |
| 并发任务互不串线 | **R**(2 个) |
| 重复标签/重复评论不重复触发 | **R** |
| 递归(Kiro 自己的评论含 `/kiro`)无连锁 | **R**(本次观察范围内) |
| `/kiro` API 评论触发 | **U**(两次尝试未触发) |
| 人工加标签触发 | **U**(等所有者) |
| 经 Human Approval Gate 的适配器提交 | **U**(需所有者 PIN;见 `PHASE2-APPROVAL-POC.md`) |
| 状态:完成(合并后)、失败、需人工介入、超时 | **S**(真实未观察到) |
| 真实网络中断、查询超时、回执丢失 | **U**(模拟已覆盖) |
| 分支保护强制 | **BLOCKED**(套餐限制) |
| Credits 消耗 | **U**(无可读接口,所有者读数) |
| 正式仓库 | **禁止**(未通过正式 PoC,代码拒绝) |

## 5. 已知缺口(1 和 5 已在候选 2 修复;其余仍待决策)

1. **【已修复,候选 2,分支 `kiro/fix-executor-p0`】预检失败被记成 UNCERTAIN 且无法释放名额。** 修复后:只读预检的任何失败、`gh` 无法启动、写入标记无法落盘,都记为确定未发送,结果为 `FAILED`,名额立即释放;不自动重提,已消耗的审批不恢复,同一任务再提交在消耗审批之前就以 `duplicate_submission` 拒绝。第一次远程写入之前,先把写入标记持久写入账本和独立的尝试日志(`<ledger>.attempts.jsonl`);意图记录带 `write_marker_protocol`。有标记的任务(状态 B/C:已发送但回执不明,或无法判断)保持 UNCERTAIN,只能靠 `reconcile` 找到的远程证据解决;查询失败、超时、空结果或改账本都不能释放。进程在意图之后、写入之前崩溃造成的残留,由操作员释放路径处理:`executor-release-check`(只读)→ `executor-prepare-release` → 本地审批页一次性批准 → `execute`(action `executor_release`,仅执行模式)。释放前依次检查:提交锁、没有活着的提交进程(按任务的进程内锁)、账本 `seq` 完整、资格(协议字段存在,无标记、无句柄、无结果)、意图哈希与规范一致、远程(不限标签)无标记 issue;全部通过后才消耗审批,写入 `executor_release` 审计记录和 `FAILED`。旧代码留下的 UNCERTAIN 没有协议字段,永远不能释放。回归测试:`tests/test_executor_recovery.py`、`tests/test_executors.py::PreflightFailureFixedTests`(原 `expectedFailure` 已移除)。
2. 终态需要人:`COMPLETED`/`FAILED` 要靠合并或关闭 PR/issue;没人处理的任务会一直占着每仓库 1 个名额。
3. `_find_existing` 只看前 100 个 issue,更多时找不到并保持 UNCERTAIN(安全方向)。
4. 无 CI 的仓库里 `check_conclusions` 为空,不能当成"检查通过"。
5. **【已修复,候选 2】** PoC 证据改为 12 项,schema 为 `rc15-kiro-poc-v2`。第 12 项 `branch_protection_enforced` 只能由 `poc_record.py verify-protection` 实时只读机检写入,不能手工 `set`。结果必须是 `VERIFIED`:默认分支 `protected=true`,要求 PR 且至少 1 个审批,对管理员生效,禁止强推和删除;证据绑定 PoC 仓库与分支,24 小时内有效。`BLOCKED`、`FAIL`、`UNVERIFIABLE`、未运行,`finalize` 都拒绝,不生成证据文件。11 项的 v1 证据报 `legacy_evidence_not_upgraded`,不会自动升级。正式(已验证)执行器每次提交前都重新实时检查,不是 `VERIFIED` 就以 `branch_protection_not_enforced` 拒绝,且不消耗审批。真实只读检查 `rambolanbohu-bot/agent-relay-kiro-poc`:`BLOCKED`(403,免费套餐私有仓库;`experimental/kiro-poc/results/branch-protection-probe-20261203.json`),`finalize` 被拒,`poc_verified=false`。
