# RC15 独立安全复核报告

范围:`executors/`、`orchestrator/executor_dispatch.py`、`run.py` 的 executor 分支、`experimental/rc15-devtools/`、发布工具。方法:阅读代码、构造竞态与崩溃场景、变异检查(故意破坏防线,确认测试会发现)。证据等级:S 模拟(假 GitHub、假 MCP);所有结论**不是** Windows 真机或真实 Kiro 的结论。

## 结论摘要

发现并修复 **3 个真实缺陷**(1 个竞态、1 个状态误记、1 个资源累积)。其余 7 个关注点复核后成立,补了回归测试。没有做无意义重构。发布状态 HOLD。

## 一、发现并已修复

| # | 缺陷 | 影响 | 修复 | 回归测试(变异后失败) |
|---|---|---|---|---|
| S1 | **未完成任务上限的检查与写入意图之间有竞态**:两个并发提交可同时通过 `open_task_limit`,对同一仓库创建两个 issue | 破坏"同仓库同时只有 1 个任务"的防重复/防递归保障 | 检查、审批、写意图放进同一个文件锁临界区(网络调用在锁外);锁超时返回 `submit_busy`,发生在审批被消耗之前 | `test_open_task_limit_holds_under_concurrent_submissions`、`test_same_task_submitted_concurrently_creates_one_issue` |
| S2 | **评论触发时,issue 已创建后评论请求返回 4xx,被记成"确定未发送"(FAILED)**:账本说失败,远端却有 issue;FAILED 是终态,会放行第二次提交 → 重复任务 | 严重违反"状态不明保持 UNCERTAIN" | 评论步骤的任何错误都标为不确定;`reconcile` 能按隐藏标记找回该 issue | `test_comment_trigger_failure_after_issue_creation_stays_uncertain` |
| S3 | **监督层连续超时会累积线程**:每次超时放弃一个工作线程,无上限 | 长时间运行资源缓慢增长 | `max_abandoned_workers`(默认 2):达到上限后跳过新查询并记录 `too_many_hung_polls`,卡住的调用结束后自动恢复 | `test_repeated_hung_polls_do_not_accumulate_threads`、`test_monitor_recovers_once_stuck_calls_finish` |

同时修复两个相关弱点:
- 账本读取无锁:读者可能读到写了一半的行。现在读取与写入使用同一把锁;账本损坏或锁忙时**失败关闭**(`ledger_corrupt`/`ledger_busy`:拒绝提交,监督扫描只报告,不猜)。
- 审计文件损坏会中断一次提交(意图已写、结果未写)。审计改为尽力而为,失败只计数,不影响控制流。

## 二、复核后成立的结论

| 关注点 | 结论 | 依据 |
|---|---|---|
| 监督层残留线程/子进程 | 线程有上限(S3);`gh` 子进程由 `subprocess.run(timeout=30)` 超时后终止;诊断层的 MCP 子进程有 `close` 与有界重连,真实测试里杀掉后旧进程已退出、无残留 | `ResourceTests`;`RealRecovery`(云端 C 级) |
| 多任务并发与账本锁冲突 | 提交锁 → 账本锁的顺序固定,读者只拿账本锁,无锁序倒置;并发写读测试 150 条记录零撕裂 | `test_readers_never_see_a_torn_line...` |
| 断点恢复造成重复提交 | 不会。崩溃发生在"意图之后、远端调用之前"或"远端成功之后、确认之前"两处都测过:都不再提交,`reconcile` 找回已有 issue,远端始终只有 1 个。`_find_existing` 只看前 100 个 issue,超过则找不到并保持 UNCERTAIN(安全方向) | `CrashRecoveryTests` |
| 状态不明保持 UNCERTAIN | 是。UNCERTAIN 计入未完成任务;只有 `reconcile` 找到证据才变 SUBMITTED;监督层永不把超时任务改成 FAILED | `test_timed_out_task_stays_open...` |
| MCP 不可用时 RC14 | 独立。RC14 代码不导入诊断模块;诊断失败以退出码 2 结束且不写任何文件;在没有 node、gh 的 PATH 下 `create`/`status` 照常工作 | `McpFailureDoesNotAffectRelayTests`、`IsolationFromRelayTests` |
| 审批绕过、重放、重复消费 | 8 个并发调用者争用同一审批,恰好 1 个得到授权;撤销后、篡改任一绑定字段(仓库、标题、范围、触发方式、执行器)、spec 文件被改后都拒绝;策略拒绝不消耗审批 | `BridgeTests`、`test_one_approval_authorises_exactly_one...` |
| 诊断证据被用于授权 | 不可能:核心代码不引用证据或诊断模块(静态测试);审批门只读自己的存储,签名里没有证据输入;证据写盘强制 `authority:"none"` | `EvidenceAuthorityTests` |
| 外部任务结果的提示注入 | 已缓解。分支名、文件名等外部字符串只允许标识符字符集,否则替换为哈希;PR 标题和正文从不复制;结果带 `untrusted_external_data:true` 与说明。执行参数只来自已批准的 spec 文件及其哈希,外部输出无路径进入 `execute` | `InjectionTests` |
| 多执行端故障隔离 | 每个执行器独立账本;一个账本损坏不影响另一个;每仓库上限互不干扰;执行器异常被 `_executor_call` 隔离。预留的 `codex`、`kiro_cli` 无法创建 | `IsolationBetweenExecutorsTests` |

## 三、残余风险(未消除,已记录)

1. **配置文件由操作员控制**:`orchestrator/state/executors.json` 能启用执行器、改 `poc_repos`。拥有写权限的 Agent 可以改它。审批仍然必需且绑定仓库,但建议把该文件设为只读并用 OS 权限保护。代码不能防"已完全控制本机的攻击者"(与 RC14 审批页的既有边界一致)。
2. **提示注入只能缓解不能消除**:合法字符集内仍可构造像指令的分支名。防线是"外部输出永远是数据,不进入审批或执行参数",而不是文本过滤。
3. **`/kiro` 评论触发、PR 关联方式、"Needs attention"可见性**未经真实验证(PoC 未做)。`_linked_prs` 是启发式,可能漏关联(状态停在 RUNNING 并最终被报告为停滞)或误关联(`#N` 出现在无关 PR 里)。
4. **审批一次性**:审批已消耗而远端失败时,需要新的审批(设计如此,不是缺陷)。
5. **工作线程放弃**:超时的工作线程可能稍后才写账本(受锁保护,不会损坏),测试里用 `last_worker` 回收。
6. **Windows 真机**:所有并发/锁行为只在 Linux 与 GitHub Actions Windows 运行器上测过,没有在用户的 Windows 安装上测过。

## 四、变异检查记录

本阶段 6 项针对新增防线的变异(去提交锁、评论失败当作未发送、去线程上限、损坏账本放行、不净化外部名称、审计失败致命)全部被测试发现。此前阶段的变异记录见 `RC15-STATUS.md`。
