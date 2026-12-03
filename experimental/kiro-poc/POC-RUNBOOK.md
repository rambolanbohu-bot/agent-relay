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

## C. 11 项检查(用 `poc_record.py set <检查> pass|fail "<观察>"` 记录;缺一项或失败,证据不会生成)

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

```powershell
py -3 experimental\kiro-poc\poc_record.py --file poc-draft.json status
py -3 experimental\kiro-poc\poc_record.py --file poc-draft.json finalize --out docs\poc\kiro-web-poc.json
```

`finalize` 生成证据后,把 `poc_evidence_sha256` 写入 `executors.json` 并配置 `allowed_repos`。**任何一项 fail:证据不生成,Kiro 自动执行保持关闭**;把失败原因写进报告,不要反复重试到通过。

## D. 结束

合并或关闭测试 PR,删除测试仓库,在 Kiro 设置里移除仓库授权,删除 `poc-draft.json`。
