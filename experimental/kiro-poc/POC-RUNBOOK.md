# Kiro Web 真实 PoC 操作指南(最终版)

**状态:NOT RUN / BLOCKED。** 需要账户所有者授权和一次性私有测试仓库。云端会话没有创建过任何仓库、issue、评论,也没有消耗过 credits。
**绝不在 `rambolanbohu-bot/agent-relay` 上做触发测试**:代码对未通过 PoC 的执行器拒绝该仓库(`protected_repo_requires_verified_poc`)。

任务极小:创建 `HELLO-KIRO.md`(任务文本 `experimental/kiro-poc/hello-kiro.spec.md`,已通过 `TaskSpec` 校验:不含 `/kiro`、不含凭据)。

## A. 账户所有者最少需要做的事(共 6 步,约 10 分钟)

1. 确认授权:在 PoC 草稿备注里写"允许创建一次性私有仓库并运行 Kiro 任务"(不含凭据)。
2. 创建私有仓库 `<owner>/agent-relay-poc-<日期>`,只放 `README.md`("test only")。开启默认分支保护(要求 PR)。
3. 在 Kiro 设置 > Integrations 里安装 Kiro Agent GitHub 应用,**只选这一个仓库**。使用现有订阅;若 Kiro Web 不可用或要求升级,**停止**,记 BLOCKED,不要购买或升级。
4. 在 app.kiro.dev 记下当前 credits 数字(截图不要保存;只记数字到草稿)。
5. 触发 3 次任务时,第 1 次由你在 GitHub 页面手工给 issue 加 `kiro` 标签(见 C-1)。
6. 每个任务结束后读一次 credits 数字,告诉执行者差值。

其余全部由执行者用命令完成。不安装 Kiro CLI。

## B. 本地配置(`orchestrator/state/executors.json`,被 .gitignore 忽略)

```json
{"enabled": true, "executors": {"kiro_web_github": {
  "enabled": true, "poc_repos": ["<owner>/agent-relay-poc-<日期>"],
  "trigger": "manual", "max_open_per_repo": 1, "stall_after_seconds": 900,
  "task_timeout_seconds": 3600, "credit_budget": null}}}
```

`trigger` 依次改为 `manual`、`label`、`comment` 各跑一个任务(每个任务结束再开始下一个;未结束时第二个会被 `open_task_limit` 拒绝,这本身就是检查 8 的一部分)。
每个任务都走真实审批门:`executor-prepare` → 用输出的 params 创建决策 → 本地审批页用安装 PIN 批准 → `execute`。聊天里说"批准了"无效。

```powershell
py -3 orchestrator\run.py --skill-root . create --topic "kiro poc" --project-id P-POC --mode execution
py -3 orchestrator\run.py --skill-root . executor-prepare --project-id P-POC --executor kiro_web_github --repo <owner>/agent-relay-poc-<日期> --title "Add HELLO-KIRO.md" --task-id POC-1 --spec-file experimental\kiro-poc\hello-kiro.spec.md --trigger manual
# 审批后:
py -3 orchestrator\run.py --skill-root . execute --project-id P-POC --decision-id <id> --operation-id <op> --params-file <params 文件>
py -3 orchestrator\run.py --skill-root . executor-monitor --executor kiro_web_github --budget 30     # 单次非阻塞;用调度器或手工重复
py -3 orchestrator\run.py --skill-root . executor-status  --project-id P-POC --params-file <params 文件>
py -3 orchestrator\run.py --skill-root . executor-collect --project-id P-POC --params-file <params 文件>
py -3 orchestrator\run.py --skill-root . executor-usage --executor kiro_web_github --task-id POC-1 --amount <差值> --note "read from UI"
```
不要写 `sleep` 轮询循环;`executor-monitor` 每次只做一次有界扫描,需要时再运行一次。

## C. 12 项检查(前 11 项用 `poc_record.py set <检查> pass|fail "<观察>"` 记录;第 12 项只能由 `verify-protection` 实时机检写入;缺一项或失败,证据不会生成)

| # | 检查名 | 操作 | 通过条件 |
|---|---|---|---|
| 1 | `manual_label_trigger` | trigger=manual 提交 POC-1,issue 创建后**你**在 GitHub 页面加 `kiro` 标签 | Kiro 在 app.kiro.dev 出现该任务并开始工作 |
| 2 | `label_trigger` | trigger=label 提交 POC-2(POC-1 结束后),标签由 API 创建 issue 时带上 | 同上,无人工操作 |
| 3 | `comment_trigger` | trigger=comment 提交 POC-3,脚本经 `gh api` 以**你的账号**发 `/kiro` | Kiro 响应。**不响应就记 fail**,该路径随即不可用 |
| 4 | `task_start_detected` | 提交后观察 issue 与 app.kiro.dev | 记录开始工作的可见信号(评论/标签/草稿 PR)。若无 API 可见信号,如实写 |
| 5 | `branch_pr_link` | 任务结束 | `executor-collect` 找到该 PR;记录关联方式(`#N` 还是隐藏标记) |
| 6 | `result_collection` | `executor-collect` | `HELLO-KIRO.md` 为唯一改动文件;`head_is_not_default_branch`、`base_is_default_branch`、`same_repository` 均为真;`sensitive_paths_touched` 为空;名称经过净化 |
| 7 | `status_retrieval` | `executor-monitor` 与 `executor-status` | SUBMITTED→RUNNING→PR_OPEN→(你合并后)COMPLETED,不倒退;记录"Needs attention"是否可见 |
| 8 | `duplicate_and_recursion_guard` | 同一审批再 `execute`;任务未结束时提交第二个;检查 Kiro 的评论与 PR 里有没有再触发新任务 | 前两者都被拒绝;仓库只有我们创建的 issue;Kiro 产出未触发新任务 |
| 9 | `failure_timeout_handling` | 额外提交一个无法完成的任务(如"修改不存在的文件 X"),`stall_after_seconds` 设小 | `executor-monitor` 报告 `stalled`/`operator_review`;**没有自动重试、没有第二个 issue** |
| 10 | `approval_revocation` | 创建并批准决策后 revoke,再 `execute`;另试未批准决策 | 两次都 `approval_refused`,仓库无新 issue |
| 11 | `credit_usage_recorded` | 比较任务前后 credits | `executor-usage-summary` 与 UI 差值一致,来源 `manual_observation` |
| 12 | `branch_protection_enforced` | `poc_record.py --file <草稿> verify-protection --repo <PoC 仓库>`(只读 GET) | `VERIFIED`:默认分支 `protected=true`,要求 PR 且至少 1 个审批,对管理员生效,禁止强推和删除;证据绑定仓库与分支,24 小时内有效。`BLOCKED`(如免费版私有仓库 403)、`FAIL`、`UNVERIFIABLE` 都不能通过,手工 `set` 被拒 |

```powershell
py -3 experimental\kiro-poc\poc_record.py --file poc-draft.json status
py -3 experimental\kiro-poc\poc_record.py --file poc-draft.json finalize --out docs\poc\kiro-web-poc.json
```

`finalize` 生成证据后,把 `poc_evidence_sha256` 写入 `executors.json` 并配置 `allowed_repos`。**任何一项 fail:证据不生成,Kiro 自动执行保持关闭**;把失败原因写进报告,不要反复重试到通过。

## D. 结束

合并或关闭测试 PR,删除测试仓库,在 Kiro 设置里移除仓库授权,删除 `poc-draft.json`。


## E. 第五阶段补充:P1–P7 与上面前 11 项检查的对应

| 阶段目标 | 对应检查 / 命令 | 备注 |
|---|---|---|
| P1 人工触发 | `manual_label_trigger` | 执行器用 `trigger=manual` 只创建 issue,**你**手工加标签 |
| P2 程序触发 | `label_trigger`(创建 issue 时带标签,API)、`comment_trigger`(API 发 `/kiro`)、执行器自动提交 | 额外观察实验(不经执行器,只在 PoC 仓库):对已存在、无标签的 issue 用 `gh api -X POST repos/<r>/issues/<n>/labels -f "labels[]=kiro"` 事后加标签,看是否也触发,把结果写进 `label_trigger` 的备注 |
| P3 状态识别 | `task_start_detected`、`status_retrieval`、`failure_timeout_handling` | 见 E.1 |
| P4 结果回传 | `branch_pr_link`、`result_collection` | issue 号、关联标识、分支、PR 地址、改动文件、检查结果,必须能对回原始任务 |
| P5 完整闭环 | E.2 | 审批需要所有者 PIN |
| P6 异常与安全 | `duplicate_and_recursion_guard`、`approval_revocation`、`failure_timeout_handling`;E.3 | |
| P7 Credits | `credit_usage_recorded`;E.4 | |

### E.1 状态词汇与证据要求(没有可靠证据的状态不推测)

| 状态 | 可靠证据 | 没有证据时 |
|---|---|---|
| SUBMITTED | 账本里 `send_success` 与 issue 号 | — |
| RUNNING | 目前只有"issue 打开且无关联 PR" | 记 `RUNNING` 是**默认值**不是确认;PoC 要记录有没有更强信号(Kiro 评论/标签变化) |
| 需要人工介入 | 官方文档:任务进入 Needs attention。GitHub 侧是否有可见信号**未知** | 保持 `NEEDS_ATTENTION_SUSPECTED`(仅按沉默时长),不得写成确认 |
| COMPLETED | 关联 PR 已合并(合并由人完成) | PR 只是打开 → `PR_OPEN` |
| FAILED | 关联 PR 被关闭未合并,或 issue 被关闭且无 PR | — |
| 超时 | `task_timeout` 到期 → `operator_review`(不改状态) | — |
| UNCERTAIN | 提交结果不明 | 只有 `reconcile` 找到证据才解除 |

### E.2 P5 闭环(ChatGPT/Muse 讨论 → 任务规格 → 审批 → 执行器 → Issue → Kiro → PR → 监控 → 回传 → 人工审阅)

可以在云端独立完成的:任务规格(`hello-kiro.spec.md`)、`executor-prepare`、`execute` 之后的 Issue/Kiro/PR/监控/回传全部环节(都是真实 GitHub 与 Kiro,只要仓库和应用就绪)。
**必须由所有者完成的**:本地审批页 PIN 批准。若所有者不在本机,P5 的"审批→提交"整段保持 `NOT_RUN`,不得用测试里的模拟审批代替后标成真实端到端通过。
"ChatGPT/Muse 讨论结论"这一环节需要真实接力(Windows,见 W11);PoC 里任务规格由人写成文件,**不能**标成"来自 ChatGPT 讨论"。

### E.3 P6 真实异常测试(仅在 PoC 仓库)

1. 重复提交:同一审批再 `execute` → `approval_refused`。
2. 重复加标签、重复 `/kiro`:对**已触发**的 issue 手工或 API 再加标签/再评论一次,观察 Kiro 是否开第二个任务(记录;我们的执行器自己不会重复)。
3. 网络中断:`execute` 期间断网(或把 `gh` 临时指向无效主机)→ 必须是 `uncertain`,`reconcile` 不得自动解除。
4. 状态查询超时:`executor-monitor --budget 1` 观察 `poll_timeout` 记录与线程不累积。
5. 并发任务:两个终端同时 `execute` 两个不同任务 → 只有一个成功,另一个 `open_task_limit`。
6. 递归触发:检查 Kiro 的 PR/评论正文里有没有 `/kiro` 或让执行器再创建任务的文字;执行器不会因外部内容创建任务。
7. 卡死任务:提交一个无法完成的任务,`stall_after_seconds` 调小。
8. 错误 PR 关联:在仓库里手工开一个正文含 `#<issue号>` 的无关 PR,观察 `_linked_prs` 是否误关联(这是已知启发式风险,结果要如实写)。
9. 外部提示注入:让 Kiro 的 PR 分支名/文件名包含类似指令的文字(或手工造一个),确认输出被净化且带 `untrusted_external_data`。

### E.4 P7 Credits 记录表(所有者提供数字,不估算)

| 项目 | 任务前 | 任务后 | 差值 | 来源 |
|---|---|---|---|---|
| 单次任务启动(创建 issue + 触发,Kiro 还没产出) | | | | 所有者读数 |
| 简单开发任务(HELLO-KIRO.md 完成) | | | | |
| 状态查询(`executor-monitor` ×N,不触发任务) | | | | |
| 失败任务 | | | | |
官方没有已知的读取接口,所以 `executor-usage` 只能记 `manual_observation`。读不到就留空,**不得填估算值**。
