# Kiro Web 真实 PoC 运行手册

**状态:NOT RUN。** 本 PoC 需要账户所有者明确授权、一个一次性私有测试仓库、已装 Kiro Agent GitHub 应用的 Kiro 订阅。云端会话没有这些条件,所以没有执行,也没有产生任何 PoC 证据。
未通过之前:`kiro_web_github` 只能用于 `poc_repos` 里的一次性私有仓库;正式仓库 `rambolanbohu-bot/agent-relay` 被代码拒绝(`protected_repo_requires_verified_poc`)。

## 授权与前置(缺一不可,缺则本 PoC 保持 BLOCKED)

1. 账户所有者书面确认(记在 PoC 草稿的备注里,不含凭据):允许创建一个一次性私有仓库并在其中运行 Kiro 任务。
2. 仓库名 `<owner>/agent-relay-poc-<日期>`,**私有**,不含任何真实用户信息、密钥、商业数据。内容只放一个 `README.md` 和一个几行的 `hello.py`、一个最小测试。
3. 只在该仓库安装 Kiro Agent GitHub 应用(Settings > Integrations,只选这一个仓库)。使用现有订阅;**不购买、不升级**。若 Web 版不可用或需要升级:停止,记 BLOCKED。
4. 不安装 Kiro CLI。
5. 默认分支开启保护(要求 PR),便于验证"不能直推"。

## 配置(只在本地 `orchestrator/state/executors.json`,该目录被 .gitignore 忽略)

```json
{"enabled": true, "executors": {"kiro_web_github": {
  "enabled": true, "poc_repos": ["<owner>/agent-relay-poc-<日期>"],
  "trigger": "label", "max_open_per_repo": 1, "stall_after_seconds": 900}}}
```

## 流程(每个任务都走真实审批门,聊天里说"批准了"无效)

```powershell
py -3 orchestrator\run.py --skill-root . create --topic "kiro poc" --project-id P-POC --mode execution
py -3 orchestrator\run.py --skill-root . executor-prepare --project-id P-POC --executor kiro_web_github --repo <owner>/agent-relay-poc-<日期> --title "Add a unit test" --task-id POC-1 --spec-file <任务文本文件>
# 用输出的 params 文件内容创建决策(approvals.create_decision),在本地审批页用安装 PIN 批准;
py -3 orchestrator\run.py --skill-root . execute --project-id P-POC --decision-id <id> --operation-id <op> --params-file <params 文件>
py -3 orchestrator\run.py --skill-root . executor-status  --project-id P-POC --params-file <params 文件>
py -3 orchestrator\run.py --skill-root . executor-collect --project-id P-POC --params-file <params 文件>
py -3 orchestrator\run.py --skill-root . executor-usage --executor kiro_web_github --task-id POC-1 --amount <app.kiro.dev 上读到的 credits 差值> --note "read from UI"
```

任务文本不得包含 `/kiro` 或"给它加 kiro 标签"之类的话(代码会拒绝)。

## 必须记录的 10 项(`poc_record.py set <check> pass|fail "<观察>"`)

| 检查 | 怎么做 | 通过条件 |
|---|---|---|
| `label_trigger` | trigger=label 提交 POC-1 | issue 带 `kiro` 标签,Kiro 在 app.kiro.dev 出现对应任务 |
| `comment_trigger` | 配置 `trigger: "comment"` 提交 POC-2(POC-1 完成后) | 由你的账号经 `gh api` 发出的 `/kiro` 评论触发了 Kiro。**不触发就记 fail**,这条路径随即不可用 |
| `task_start_detected` | 提交后观察 issue 活动 | 记录 Kiro 开始工作的可见信号(评论、PR 草稿、标签等)。没有 API 可见信号就如实写 |
| `branch_pr_link` | 任务结束 | `executor-collect` 找到该 PR;记录关联方式(`#N`、隐藏标记、其他) |
| `status_retrieval` | 反复 `executor-status` | 状态按 SUBMITTED→RUNNING→PR_OPEN→COMPLETED 推进,不倒退;记录 Needs attention 是否可见 |
| `result_collection` | `executor-collect` | 分支隔离三项为真,文件数与 GitHub 页面一致,敏感路径列表正确,检查计数一致 |
| `failure_timeout_handling` | 提交一个无法完成的任务(如要求修改不存在的模块),`stall_after_seconds` 设小 | 到期后状态为 `NEEDS_ATTENTION_SUSPECTED` 或 FAILED,**没有自动重试、没有重复 issue** |
| `duplicate_and_recursion_guard` | 同一审批再执行;第一个任务未结束时提交第二个;检查 Kiro 的评论/PR | 都被拒绝(`approval_refused`、`open_task_limit`);仓库里只有我们创建的那一个 issue;Kiro 的产出没有再触发新任务 |
| `approval_revocation` | 创建并批准决策后 `revoke`,再 `execute`;另试未批准的决策 | 两次都 `approval_refused`,仓库没有新 issue |
| `credit_usage_recorded` | 任务前后读 app.kiro.dev 的 credits | `executor-usage-summary` 与 UI 差值一致,来源标 `manual_observation` |

```powershell
py -3 experimental\kiro-poc\poc_record.py --file poc-draft.json status
py -3 experimental\kiro-poc\poc_record.py --file poc-draft.json finalize --out docs\poc\kiro-web-poc.json
```

`finalize` 在任何一项缺失或失败时拒绝生成证据。生成后把输出的 `poc_evidence_sha256` 写入 `executors.json`,并配 `allowed_repos`。只有哈希匹配且 10 项全部 passed,`poc_verified` 才成立。
**任何一项 fail:证据不生成,Kiro 自动执行保持关闭。** 把失败原因写进报告,不要重试到通过为止。

## 结束

关闭并删除测试仓库,在 Kiro 设置里移除该仓库授权。不保留任何账户信息在本仓库里。
