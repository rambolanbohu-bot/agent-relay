# 下一阶段 PoC 任务书:经过真实 Human Approval Gate 的 Kiro 任务

**状态:未执行,等所有者在本机操作。** 目标:把有限 PoC 里"绕过审批的测试工具"换成**真实的执行器适配器 + 本地审批页 PIN**,验证 `run.py execute` 一整条链。前置的有限 PoC 结果见 `RESULTS-limited-connectivity.md`。
**范围不变**:只用 `rambolanbohu-bot/agent-relay-kiro-poc`;触发方式只用标签(`trigger: "label"`);分支保护 BLOCKED(免费套餐,不重复尝试);不合并、不发布、不部署;不购买;不改公开;`poc_verified` 保持 false;正式仓库继续被拒绝。

## 0. 在哪里跑(重要)

在**源码仓库的分支顶端**(`git clone --branch kiro/rc15-devtools-executor ...`),**不要**用候选 ZIP:候选 `b156d5b` 早于"无证据不报 RUNNING"的修复。需要 Python 3、`gh`(已登录且能访问 PoC 仓库)。**所有者本人必须在场**:要输入安装 PIN。以下用 `$R` 表示源码目录。

## 1. 准备(一次)

```powershell
Set-Location $R
py -3 approvals\local_approval_page.py set-pin --pin-file orchestrator\state\approval_pin.json     # 记下 PIN(只显示一次)
# executors.json(被 .gitignore 忽略):
@'
{"enabled": true, "executors": {"kiro_web_github": {"enabled": true,
 "poc_repos": ["rambolanbohu-bot/agent-relay-kiro-poc"], "trigger": "label",
 "max_open_per_repo": 1, "stall_after_seconds": 900, "task_timeout_seconds": 3600}}}
'@ | Set-Content orchestrator\state\executors.json -Encoding utf8
py -3 experimental\kiro-poc\poc_connectivity.py baseline      # 记录两个 main 的 SHA(此刻起为本阶段基线)
py -3 experimental\kiro-poc\poc_connectivity.py preflight     # ok:true;分支保护只会出现在 blocked_not_waived
py -3 orchestrator\run.py --skill-root . create --topic "kiro poc phase2" --project-id P-POC2 --mode execution
```
上一阶段的 issue #1、#3、#4、#5 与 PR #2、#6 还在。**先让所有者决定怎么处理**:合并或关闭 PR 都是所有者的人工动作(我们不做);仓库里同时有未处理的 PR 不影响这阶段,因为执行器的未完成上限只数**它自己账本里的**任务。

## 2. 任务 A1:标签触发,完整审批链

```powershell
py -3 orchestrator\run.py --skill-root . executor-prepare --project-id P-POC2 --executor kiro_web_github --repo rambolanbohu-bot/agent-relay-kiro-poc --title "Add HELLO-KIRO-2.md" --task-id P2-A1 --spec-file experimental\kiro-poc\hello-kiro-2.spec.md --trigger label
# 输出里有 params_file(相对 orchestrator\state)。生成决策文件(只写 JSON,不批准任何东西):
py -3 experimental\kiro-poc\make_decision.py --params-file orchestrator\state\<params_file> --project-id P-POC2 --operation-id OP-P2-A1 --out decision-a1.json
py -3 approvals\approvals.py --store orchestrator\state\approvals.json create-decision --decision-file decision-a1.json
# 输出里的 token 只出现一次:复制它(不要存文件、不要贴聊天)
py -3 approvals\local_approval_page.py serve --store orchestrator\state\approvals.json --pin-file orchestrator\state\approval_pin.json
```
在浏览器打开它打印的地址 → 输 PIN → 打开该决策 → **核对页面上的仓库、任务 ID、触发方式、范围** → 粘贴 token → 选 `dispatch` → 批准。
```powershell
py -3 orchestrator\run.py --skill-root . execute --project-id P-POC2 --decision-id <决策号> --operation-id OP-P2-A1 --params-file orchestrator\state\<params_file>
```
**预期**:`status: submitted`,状态 `SUBMITTED`;issue 被创建且带 `kiro` 标签;约 30 秒后 Kiro 评论,约 1 分钟 PR。

观察(只读,**每次一个命令,不要写 sleep 循环**):
```powershell
py -3 orchestrator\run.py --skill-root . executor-monitor --executor kiro_web_github --budget 30
py -3 orchestrator\run.py --skill-root . executor-status  --project-id P-POC2 --params-file orchestrator\state\<params_file>
py -3 orchestrator\run.py --skill-root . executor-collect --project-id P-POC2 --params-file orchestrator\state\<params_file>
```
**预期**:`SUBMITTED` → `RUNNING`(带 `kiro_session_id`)→ `PR_OPEN`;`collect` 里改动文件数 1、三项分支隔离为真、`untrusted_external_data:true`。PR 号与任务 ID 能对上,不与上一阶段的 PR #2/#6 混淆。

## 3. 真实审批链上的负向测试(每项都要确认**没有新 issue**)

| # | 操作 | 预期 | 说明 |
|---|---|---|---|
| N1 | **重放**:对 A1 再运行一次同样的 `execute` | `approval_refused`(或 `duplicate_submission`/`open_task_limit`),仓库无新 issue | 审批一次性 |
| N2 | **撤销**:为 P2-A2 建决策并批准,然后 `approvals.py --store ... revoke --decision-id <id>`,再 `execute` | `approval_refused`,无新 issue | 需先让 A1 终态(见 §4)或把 A2 放到 A1 之后 |
| N3 | **未批准**:创建决策但不批准就 `execute` | `approval_refused` | |
| N4 | **篡改**:改 params 文件里的 `repo` 或 `title` 一个字符再 `execute` | `repo_not_allowed`/`unverified_executor_poc_repos_only`/`params_do_not_match_spec`(取决于字段),无新 issue,**审批仍未被消耗** | 策略拒绝发生在消耗审批之前 |
| N5 | **过期**:`make_decision.py --ttl 60`,批准后等一分钟再 `execute` | `approval_refused`(过期) | 用 `executor-*` 以外的方式等待,不要写 sleep 轮询脚本 |
| N6 | **并发**:A1 未终态时,为 A3 建决策并批准,`execute` | `open_task_limit`,**审批不被消耗**(再看 `approvals.py ... status` 仍是 approved、未使用) | 验证"先本地策略、后消耗审批" |
| N7 | **网络中断**:A2 的 `execute` 前把 `gh` 临时指向不可用(例如改 PATH),观察 | 候选 2 起:结果 `refused`、原因 `gh_unavailable`,状态 `FAILED`,`open_tasks` 不含该任务,没有任何 issue;恢复 `gh` 后同一任务再提交报 `duplicate_submission`,不消耗新审批 | 只在含 P0-B 修复的候选 2 上做;候选 1 上仍跳过 |

## 4. 释放名额(都是所有者的人工动作)

任务要变成终态才会释放每仓库 1 个名额:所有者**合并** PR(→ `COMPLETED`)或**关闭** issue 且无 PR(→ `FAILED`)。这是在测试仓库里的人工操作,执行器与本任务书都不会做。若不想合并,可以只在 A1 做完整链,N2–N5 用同一时间窗口里"创建决策但不 execute 到远端"的方式(N3、N4、N5 在 `execute` 被拒时不会创建 issue,不需要名额)。

## 5. P7 Credits(所有者读数,不估算)

每个任务前后各读一次 app.kiro.dev 余额;`executor-usage --executor kiro_web_github --task-id P2-A1 --amount <差值> --note "read from UI"`。读不到就空着。`executor-monitor` 的状态查询只发 GitHub GET,不应消耗 Kiro credits;这一点要用"只做 monitor 前后读数"单独验证一行。

## 6. 记录与收尾

- 结果写进 `RESULTS-phase2-approval.md`(新文件,不要改有限 PoC 的记录);每项写"真实/模拟/NOT_RUN"。
- `final-check` 再比一次两个 main 的 SHA。
- 候选 2 起,`finalize` 需要第 12 项 `branch_protection_enforced` 为 `VERIFIED`(只能由 `verify-protection` 写入)。本仓库实测为 `BLOCKED`,所以 `finalize` 会被拒绝,不会生成证据。有限 PoC 与本阶段的通过都**不是**正式接入通过。
- 结束:关闭测试 issue(所有者),停止审批页,删除 `orchestrator\state\approval_pin.json` 与 `executors.json`,在 Kiro Integrations 里移除授权。
