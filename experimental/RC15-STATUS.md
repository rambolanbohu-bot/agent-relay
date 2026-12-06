# RC15 开发状态(Kiro 工作分支,第三阶段:集成验收与收尾)

分支 `kiro/rc15-devtools-executor`,基于 `origin/dev/rc15-devtools@09a9612`。`main`、`dev/rc15-devtools`、三个 `review/*` 分支未改动。不合并、不发布、不部署。发布状态:**HOLD**。

证据等级:**S** 模拟(假 MCP 传输、假 GitHub);**C** 云端 Linux 无头 Chrome for Testing 151 + 真实上游 `chrome-devtools-mcp@1.15.0`;**W** Windows 真机(本分支为 0);**K** 真实 Kiro Web(本分支为 0)。

## 0d. Kiro 接入阶段收尾

决策:**GitHub Issue + `kiro` 标签**为首选触发;`/kiro` API 评论保留为未验证、非默认;不购买 Pro/Team,不改公开;不降低安全标准;`poc_verified=false`,执行器默认禁用;有限 PoC 证据全部保留。已产出:技术规范 `docs/KIRO-WEB-INTEGRATION-SPEC.md`(含已验证/未验证清单与已知缺口)、阶段 2 审批链 PoC 任务书 `experimental/kiro-poc/PHASE2-APPROVAL-POC.md`(含 `make_decision.py`)、候选 2 构建方案 `experimental/CANDIDATE-2-BUILD-PLAN.md`、分支保护限制记录(含官方文档出处)。只读检查了 Codex 的 `f65244d`、`d53bda3`(同一提交链,rebase 接上,未覆盖)。
新发现并**复现**的执行器缺陷(冻结中未修,已加 `expectedFailure` 测试):预检阶段失败被记成 UNCERTAIN,且没有受支持的方式释放该仓库的名额。

## 0c. 第五阶段后半:Kiro Web 有限连通性 PoC(真实)

测试私有仓库 `rambolanbohu-bot/agent-relay-kiro-poc` 已由所有者创建;免费套餐不支持私有仓库分支保护,所有者授权把"基础连通性"与"正式安全验收"分开(分支保护相关项 BLOCKED,不购买、不改公开)。结果见 `experimental/kiro-poc/RESULTS-limited-connectivity.md`:API 标签触发有效(创建时与事后加),Kiro 约 30 秒内评论并带会话链接,约 1 分钟内给出分支与 PR(只改 `HELLO-KIRO.md`,内容正确),并发两个任务互不串线;`/kiro` API 评论未触发;官方仓库与 PoC 仓库的 `main` 前后 SHA 均未变化。
**据此修了一处真实缺陷**:此前无 PR 时无证据地报 `RUNNING`;现在只有看到 `kiro-agent[bot]` 的启动评论才报 `RUNNING`,否则 `SUBMITTED`。正式安全检查未改。**有限 PoC 通过不等于正式接入通过**;执行器仍默认禁用。

## 0b. 第五阶段:Kiro Web 真实接入与任务书补充

- **CI**:提交 `de477e1` 的运行 `47014073116` 为 `completed/success`(12/12,单次查询)。
- **PoC 实际结果:BLOCKED,没有创建任何东西。** 授权已给,但执行者凭据尝试 `POST /user/repos`(私有、`agent-relay-kiro-poc`)返回 **HTTP 403**,我没有绕过;Kiro Agent 应用安装只能所有者做。没有创建仓库、issue、标签、评论、分支或 PR,没有 Kiro 任务,**没有 credits 消耗**,也没有任何一项 P1–P7 的真实结果。
- 已准备:所有者 7 步清单(含"发评论的 GitHub 账号必须是 Kiro 里登记的用户,否则 `/kiro` 评论可能无效"这个关键风险)、只读预检 `poc_preflight.py`(只做 GET,10 项测试通过)、`POC-RUNBOOK.md` 第 E 节(P1–P7 对应表、状态证据表、9 项真实异常测试、credits 记录表、P5 闭环中必须由所有者完成的审批)。
- **任务书补充(三项)**:① 新增"身份核对"`ident`:接力测试只能跑在已安装的候选(逐文件对比候选 ZIP,连接名 `.rc15`,不是源码目录、不是 RC14),所有接力命令改为 `--skill-root $Cand`;② W6 量化:`w6-run`、`w6-annotate`、`w6-score`,以内容脚本 `health` 和 Native Host 回执为裁判,阈值与"误判稳定=0"写入判定;③ 新增 W14 两小时真实持续接力,与 W12 分别判定。任务总数 W1–W14,`CODEX-HANDOFF.md` 已重新生成。
- 传输逻辑、执行器逻辑、候选 ZIP **均未改动**(自候选构建提交 `b156d5b` 起 `executors orchestrator approvals transport install.py uninstall.py` 无 diff),候选包哈希不变。

## 0a. 第四阶段:候选冻结

- **冻结候选 `1d84bba2c0e34b10881313630ee4bcf9fecf4386` 的 CI**:运行 `47012589697`,`completed/success`,12/12 作业成功(单次查询,未轮询)。真实 Windows/Linux 操作系统上的测试,**不是**用户电脑真机验收。
- 冻结后只改了文档、确定性 ZIP 构建工具、验收工具(`git diff 1d84bba..<构建提交> -- executors orchestrator approvals transport install.py uninstall.py install.bat uninstall.bat protocol windows_e2e_test` 为空)。
- **候选安装包**在 `candidate/rc15/`:ZIP、`.sha256`、`FILE-LIST.txt`、`BUILD-INFO.json`。由 `tests/build_dist.py` 从 Git 树的原始 blob 生成,确定性(两次构建哈希相同),`check_package` 对目录与 ZIP 都通过,在构建出的目录里跑核心套件 370 项 0 失败 0 错误 8 跳过(跳过的是依赖 `.git` 的测试)。包内不含 `experimental/`、`.git`、`.github`、`candidate/`。执行器默认禁用。
- **不是发布、不是真机验收**;冻结的 RC14 v6 ZIP(`81f3505b…`)仍不可复现;没有重新生成或伪造任何 RC14 历史证据。
- **Codex 任务书**:`experimental/windows-handoff/CODEX-HANDOFF.md`(由 `make_handoff.py` 从头部模板和 `TASKBOOK.md` 生成,`--check` 校验同步)。**傻瓜式中文指南**:包内 `docs/RC15-CANDIDATE-GUIDE-zh.md`。**组件分类**:`docs/RC15-COMPONENTS.md`。**Kiro 账户所有者清单**:`experimental/kiro-poc/OWNER-CHECKLIST.md`(未获授权,未创建任何东西)。

## 0. 第三阶段:功能冻结与验收记录

**功能冻结**:RC15 进入集成验收与收尾,不再增加新功能,不重新设计架构。本阶段只做:独立安全复核及其发现的缺陷修复、PoC 与 Windows 交接材料、文档。DevTools MCP 诊断、RC14 浏览器传输层、通用 Executor Adapter 的边界保持独立。

**CI 验收记录(GitHub Actions,提交 `b855441`)**
- 运行 `47006681275`:`completed / success`,12 个作业全部成功:`core`(ubuntu、windows)× 批次 1–4、`experimental`(ubuntu、windows)、`clean release directory`(ubuntu、windows)。
- 由 ChatGPT 独立核实,我也用 API 复核了状态与 12/12 成功计数。这是真实 Windows/Linux 操作系统上的测试,**不是**真实 Chrome、扩展、Native Host 或用户安装,不能顶替 W1–W13。
- 取消的运行(未算结果):`46997905516`、`46999257663`、`47002068743`、`47006620709`。
- 本阶段改动之后的新 CI 结果:见最终报告,**此处不预先声称**。

**安全复核**:`experimental/RC15-SECURITY-REVIEW.md`(发现并修复 3 个真实缺陷:提交竞态、评论失败误记为未发送、监督线程累积;另加固账本读取与审计)。
**Kiro PoC 操作指南**:`experimental/kiro-poc/POC-RUNBOOK.md`(BLOCKED,等待授权)。
**Windows 任务书**:`experimental/windows-handoff/TASKBOOK.md`(W1–W13,全部 NOT_RUN)。
**剩余发布门**:`experimental/RC15-RELEASE-GATES.md`。**用户指南草稿**:`docs/RC15-USER-GUIDE-DRAFT.md`。

**历史 harness(记录,不再重复搜索同一来源)**
| 文件 | 当前 blob 大小 | 当前 SHA-256 | 清单记录的 SHA-256 | 现有测试结果 |
|---|---|---|---|---|
| `tests/rc14v5_b4_harness.js` | 73568 | `92278424034e9948…83dae` | `d848d12fb31bdd0e…85d0` | 原件对 v6 `content.js`:11 项中 `b4_unique_exact_prompt_new_reply_pass` 失败,退出码 1(v5 提示词过期);派生 v6 文件 11/11 |
| `tests/rc14v6_stop_harness.js` | 71178 | `029c233c0f5e242c…1c836` | `1d2d8097f9b4630e…a2b4` | 4/4 通过,退出码 0 |
原始发行 ZIP 缺失,无法核实哪一个是被审计的版本;大小核算只表明二者不是同一内容(间接推算)。没有修改清单哈希,没有伪造验收记录。待解决:取得原始发行 ZIP(G16)。

## 1. 两个 harness 哈希差异(任务 A)的证据链

| 证据 | 内容 | 能证明什么 |
|---|---|---|
| Git 历史 | 两个文件只在 `23c6f06` 出现一次,没有更早版本 | 无法从历史恢复原件 |
| `review/portable-rc14v6-20261125` 的 `ORIGINAL_MANIFEST_RC14v6.json` | 与仓库 `MANIFEST.json` 逐字节相同(SHA-256 `2876eadcdbd78ac9…`)。便携包说明称原始发行 ZIP 的 88 项哈希 88/88 通过 | 清单确实是原始发行 ZIP 的清单。"88/88 通过"是该次审阅的自述,发行 ZIP 本身不在仓库,**无法独立复核** |
| `review/cws-*` 的 REVIEW_GUIDE | 给出原始 ZIP 里 `background.js`、`content.js` 的哈希。我用 CRLF 版本的仓库内容算出完全一致 | 原始 ZIP 里这类文件是 CRLF。这是 `.gitattributes` 修复(D1)的独立旁证 |
| 大小核算 | 清单 `total_bytes` 减去其余 86 个文件(按原始 ZIP 形态)的大小,得出两个 harness 原件大小之和 148017 字节;仓库两个文件按 CRLF 形态之和 148066 字节 | **仓库里发布的两个文件与清单记录的原件不是同一内容**(差 49 字节)。这是间接推算,不是逐文件比较 |
| 内容分析 | 两个文件都是 `content_js_harness.js` 加一段插入检查。`rc14v6_stop_harness.js` 运行 4 项检查全部通过 | stop harness 内容自洽 |
| `rc14v5_b4_harness.js` | 直接运行:11 项里 `b4_unique_exact_prompt_new_reply_pass` 失败,进程退出码 **1**。把 `RC14-v5`/`RC14V5-B4` 换成 `RC14-v6`/`RC14V6-B4` 后 11/11 通过 | 它测的是 v5 提示词契约;`content.js` 是 v6,只接受 v6 提示词(`confirmMarkerCorroboratedBubble` 的正则)。**失败是版本过期,不是 content.js 缺陷** |

**更正:** 上一阶段报告写"该 harness 失败但退出码为 0"是**错的**。当时用管道测退出码,测到的是 `tail` 的退出码。直接运行:`rc14v5_b4_harness.js` 退出码 1,`rc14v6_stop_harness.js` 退出码 0。两个 harness 的退出码与 `all_pass` 一致。真正的缺陷是:没有任何测试运行它们,失败不会让 CI 变红。

**结论:** 原始被审计版本**无法恢复**(缺发行 ZIP)。没有修改 `MANIFEST.json`(也没有任何哈希被"对齐")。已做:
- 原件保持不动。新增 `tests/rc14v6_b4_harness.js`:仅两处版本令牌替换的派生文件,头部写明来源,**不是**审计原件。
- 新增 `tests/test_rc14_harnesses.py`:运行 v6 b4 harness 与 stop harness(都必须 `all_pass` 且退出码 0)、断言每个 harness 的退出码与 `all_pass` 一致、并固定"原 v5 harness 对 v6 `content.js` 恰好只失败 `b4_unique_exact_prompt_new_reply_pass`"这一已知状态。
- 两个原文件的清单哈希仍与仓库内容不符。**需要项目负责人**提供原始发行 ZIP 或明确指定以哪个为准。在此之前不得说原版已核实。

## 2. 主协调器集成(任务 B)

`orchestrator/run.py` 受控修改(约 60 行),`EXECUTION_WHITELIST = ("write_file",)` **未改**,有测试断言。逻辑在新文件 `orchestrator/executor_dispatch.py`,执行器代码在顶层 `executors/`(从 experimental 提升,默认禁用)。

| 要求 | 实现 | 测试 |
|---|---|---|
| 默认禁用 | 无 `executors.json`、格式错误、`enabled` 不是 `true`、条目未启用,都视为禁用 | `DefaultDisabledTests` |
| 保留 write_file 与两种模式 | `execute` 里只在 `action == "executor_task"` 时分支;Discussion 模式仍先被拒绝(`mode_is_discussion`) | `test_discussion_mode_still_refuses`、`test_executor_package_failure_does_not_affect_relay_or_write_file` |
| 审批绑定 | 审批的参数含:执行器、仓库、任务 ID、**任务文本 SHA-256**、标题、spec 文件路径、触发方式、**操作范围**(允许与禁止的动作)。`params` 必须与由 spec 重建的结果逐项相等,否则拒绝;审批用真实 `ApprovalStore.check_execution`(只认本地审批页、一次性、撤销有效) | `BridgeTests`、`test_params_tampering_is_refused`、`test_changed_repo_title_or_scope_is_refused`、`test_unapproved_and_revoked_decisions_are_refused` |
| 聊天内容绕不过审批 | 任务文本来自项目目录里的文件,哈希写在被批准的参数里;文件改动即 `spec_hash_mismatch`。路径逃逸、绝对路径、多余字段都被拒绝 | `test_chat_content_cannot_replace_the_approved_spec` |
| 本地策略拒绝不消耗审批 | 策略、预算检查都在 `check_execution` 之前 | `test_policy_refusal_does_not_consume_the_approval` |
| 禁止重复提交 | 同 task 的 `send_intent` 唯一;每仓库未完成任务上限(默认 1,UNCERTAIN 也算未完成);审批一次性 | `test_approved_task_is_dispatched_once`、`test_timeout_is_uncertain_and_blocks_resubmission` |
| 递归/反馈环 | spec 与标题含 `/kiro` 或"给它加 kiro 标签"类文字会被拒绝(`spec_contains_trigger`) | `SpecTriggerTests` |
| 无自动合并/发布/部署 | GitHub 请求白名单只有读、POST issue、POST 评论;合并、关闭、写分支、GraphQL 无法表达。`scope` 把 merge/push/close/delete/release/deploy 列为禁止项并随审批绑定 | `test_dangerous_requests_cannot_be_expressed` |
| 执行器不可用不影响中继 | 执行器模块在函数内按需导入;包缺失或抛任何异常只让执行器命令失败 | `IsolationFromRelayTests`、`CoreIsolationTests` |
| 真实 Kiro 自动执行须 PoC 通过后 | 未通过 PoC 的执行器只允许 `poc_repos` 里的一次性私有仓库,正式仓库(`rambolanbohu-bot/agent-relay`)一律拒绝。"已验证"必须有证据文件、哈希匹配、10 项检查全部 passed,单独一个布尔值不被信任 | `RepoPolicyTests`、`PocEvidenceTests` |

新命令:`executors`、`executor-prepare`、`executor-status`、`executor-collect`、`executor-reconcile`、`executor-usage`、`executor-usage-summary`。**没有 submit 命令**:提交只能经 `execute` + 审批。

### 通用执行器架构

`executors/`:`executor_base.py`(接口、任务生命周期状态机 PREPARED→SUBMITTED→RUNNING/NEEDS_ATTENTION_SUSPECTED→PR_OPEN→COMPLETED/FAILED、UNCERTAIN)、`registry.py`(注册表与能力发现:`kiro_web_github` 已实现,`codex`、`kiro_cli` 仅保留名字,创建时报 `executor_not_implemented`)、`policy.py`、`approval_bridge.py`、`usage.py`(积分记账:只接受 `manual_observation`;配了预算时,有已结束任务未记账就拒绝新任务)、`audit.py`(只追加审计日志,只存短标识和原因码,不存 spec 文本、URL、令牌)、`kiro_github.py`(失败恢复:UNCERTAIN→按隐藏标记对账,找不到就保持 UNCERTAIN,不自动重发)。

## 3. 发布工具(任务 C)

三个环境分开:
1. **Git 源码仓库**:`tests/run_tests.py --suite core`(批次 1–4)与 `--suite experimental`。
2. **干净发行目录**:`tests/build_dist.py` 从 Git 树读取原始 blob(不看工作树、不转换换行),只收**允许清单**里的路径(`RELEASE_ROOT_FILES`、`RELEASE_DIRS`)。必需文件缺失是错误,不会被跳过。`MANIFEST.json` 由真实内容生成,再由 `check_package` 核对。`check_package` 新增卫生检查:`.git`、`.github`、`.kiro`、`experimental`、`cws-review`、`distribution`、`state`、`.gitignore`、`.gitattributes` 出现在发行目录或 ZIP 里都是**错误**(没有扩大排除规则)。
3. **Windows 真实安装与运行**:`experimental/windows-handoff/TASKBOOK.md`。

`test_check_package` 的"真实包"测试现在:在已解压发行包里检查包本身;在 Git 检出里检查由 HEAD 构建的干净目录。源码目录不再被当作发行包,也没有被放行(`test_source_checkout_is_not_accepted_as_a_release`)。
补齐:`test_rc14_rich_editor`、`test_adapter_cli_encoding`、两个 harness 进入批次 4。`.github/workflows/ci.yml`:核心(批次 1–4)、实验、干净目录,每项在 ubuntu 与 windows 矩阵上运行。**CI 从未执行过**:本分支没有得到 GitHub Actions 的运行结果,Windows 作业是否通过未知。

这个构建产物是**新的候选**,不是冻结的 RC14 v6 ZIP(`81f3505b…`),后者不在仓库里,不能复现。

## 4. Chrome DevTools MCP 诊断层(核心升级方向)

保持 `authority:"none"`:所有证据不能授权发送、重发、执行、判定完成;写盘前强制校验。

| 关注点 | 实现 | 证据 |
|---|---|---|
| 不接入日常配置 | 默认临时 `--isolated` 配置。新增 `--chromeArg` 守卫:拒绝 `user-data-dir`、`profile-directory`、`remote-debugging*`、`remote-allow-origins`、`disable-web-security`(**上阶段遗漏的绕过路径,本阶段发现并修复**)。登录测试账号用"专用测试配置":必须是 `devtools_profile.py` 创建的带标记空目录,且不在任何真实浏览器配置位置内,伪造标记也无效 | S + 变异检查 |
| 输入框 DOM 变化 | `selector_fallback_groups`:选择器组只靠后备选择器命中时给出早期警告;`composer_kind`(富文本 contenteditable / textarea)、`ambiguous_composer`。选择器与 `content.js` 有漂移测试 | S;**C**(contenteditable 夹具真实识别为富文本并报告后备命中) |
| 发送按钮与生成状态 | 发送按钮存在/禁用、停止按钮;`reply_state` | S + C |
| 回复完成信号可靠性 | `observe_reply_stability`:多次采样回复节点数、长度、页内 FNV 指纹(只在采样间比较,不存储)。结果是 `streaming/stable/changing` 与 `completion_signal:"observation_only"` | S + C(生成中夹具 `streaming`,静态夹具 `stable`) |
| 多标签页 | 同站多标签 `ambiguous_*_tabs`,与适配器 `ambiguous_site_tabs` 规则对应 | S |
| Service Worker 生命周期 | `watch_service_worker`:列出/未列出翻转(`flapping`)、重连风暴;"未列出"不判失败(MV3 休眠) | S + C |
| Native Host 异常 | `native_host_not_registered/disconnected/connected` | C(真实扩展,无 Host) |
| 刷新与断线恢复 | 会话级有界重连与熔断;真实杀死 MCP 进程后自动换新进程 | C |
| 长时间无人值守 | `soak`:连续失败 3 次后 `degraded_stop`,不无限重试,`relay_affected:false`。真实短时 soak 8 轮通过 | S + C(**只有 8 轮约 2 秒,不是长时间运行**) |
| 不抢焦点 | 白名单不含 `select_page/new_page/close_page/resize_page/emulate/take_screenshot` 等;页面是否 hidden/focused 只读取不改变;真实测试:重复 collect 后页面列表(含选中页)完全不变 | S + C(无头模式,**不能证明有头 Windows 的焦点行为**) |
| MCP 异常安全降级 | 每项检查把失败变成固定状态;CLI 退出码 2;RC14 核心代码不依赖本层 | S + C |

## 5. 缺陷登记

| 编号 | 状态 |
|---|---|
| D1 MANIFEST 与 Git 检出换行不一致 | 已缓解:`.gitattributes`(27 个文件按 CRLF 检出);发行目录改由 blob 构建,不再依赖检出换行 |
| D2 两个 harness 与清单哈希不符 | **未解决**:原始发行 ZIP 缺失,见第 1 节 |
| D3 harness 无人运行 | 已修:`test_rc14_harnesses.py`。更正了上阶段"退出码为 0"的错误说法 |
| D4 BATCHES 漏模块 | 已修(批次 4) |
| D5 `check_package` 真实包测试在 Git 检出必败 | 已修:见第 3 节 |
| D6 无 CI | 已加工作流,**未运行** |
| D7 原型 README 的入口路径 | 已记录,任务书要求从 `bin` 字段解析 |
| D8 `--chromeArg` 可绕过配置隔离 | 已修(本阶段新发现) |
| D9 executors 在 `kiro_github._linked_prs` 的 PR 关联是启发式 | 未验证,PoC 项 `branch_pr_link` |
| D11 Windows 控制台代码页(cp1252/cp437)下,`install.py`、`uninstall.py`、本地审批页的中文 `print` 抛 `UnicodeEncodeError`。审批页的服务线程在 `serve_forever` 之前死亡;`install.py` 成功路径上"安装完成"之后才显示一次性 PIN,会在显示 PIN 之前崩溃 | **已修**(`_say`、`_tolerate_console_encoding`),有 3 项回归测试;变异检查确认旧行为会失败。**这是 RC14 产品缺陷**,在 GitHub Actions Windows 运行器上被发现。尚未在真实 Windows 安装上验证(那里常见代码页是 936/65001,可能从未触发) |
| D12 测试 `tearDown` 在服务线程已死时调用 `server.shutdown()` 会永远阻塞(这就是 CI 里 Windows batch 2 挂起 28 分钟的原因) | **已修**:只在线程存活时 shutdown,并加 join 超时;启动后断言线程存活,失败会立即报错而不是挂起 |
| D13 `test_install`/`test_run` 把整个源码目录(含只读 `.git`)复制成"已安装包",Windows 上清理失败 | **已修**:`tests/pkgcopy.py` 只复制包内容 |
| D14 Windows 检出时 autocrlf 把 BAT 改成 CRLF,`test_bat_cmd_safety` 失败 | **已修**:`.gitattributes` 固定 `eol=lf`(27 个清单文件仍按 CRLF) |
| D10 `Executor` 生命周期里 `FAILED` 为终态:PR 关闭后重新打开会被误判 | 已知限制,未处理 |
| D15 `install.py --help`、`uninstall.py --help` 崩溃:帮助文字里的 `%USERPROFILE%` 被 argparse 当作格式符 | **Candidate 3 已修**(只改帮助文字,回归测试在 `test_console_encoding`)。以下为 Candidate 2 时的记录:**后续维护项,未修**(产品冻结;不重建 Candidate 2)。验收命令不使用 `--help`,不受影响;`HandoffCommandTests` 把这两个脚本列为已知 `--help` 崩溃,改为读取其声明的选项。修复方法:帮助文字里写 `%%USERPROFILE%%` |
| D16 验收工具 `ident` 的证据里有 33 个字符的键 `install_dir_is_candidate_not_rc14`,被脱敏扫描当作令牌:真机上每次 `ident` 都会以 `evidence_leak` 拒绝 | **已修**(只改 `experimental/`):键与两个扩展问题码改短;新增端到端测试(真实 Candidate 2 ZIP,PASS 与 FAIL 都能写入证据),另有测试保证所有拒绝原因码和门禁问题码都能通过扫描 |
| D17 W13 真机 FAIL:`tests/test_console_encoding.py` 只读取响应状态(`conn.getresponse().status`)就关闭连接,响应正文未读。带未读数据关闭会让客户端发 RST;HTTP/1.1 保持连接的服务线程正在 `readline()` 等下一个请求,收到 `ConnectionResetError`(Windows 为 WinError 10054),`socketserver` 打印 traceback。测试本身通过 | **Candidate 3 已修**(获批后)。以下为 Candidate 2 时的记录:**未修(包内文件,等待批准)**。Linux 复现 33/60 次;最小修复(先 `response.read()` 再断言状态、再关闭)在临时副本上 0/60,3 项测试全部通过,cp1252 断言与 PIN 输出不变。修改它会改变 Candidate 2 包内文件(`MANIFEST.json` 中的哈希),需要新候选构建;W13 维持 FAIL,门禁不放宽 |
| D18 验收工具:`current_batch()` 从 `CURRENT` 解析出批次后没有写回 `ACTIVE["batch"]`,`identity_fields()` 因此给除 `env` 以外的命令写入 `"batch": null`;不带 `--batch` 的 `verdict` 也拿空值比对 | **已修**(只改 `experimental/`):解析结果绑定到进程;`identity_fields()` 拒绝空批次;`CURRENT` 原子替换(Windows 上重试);修复前的记录保留,`verdict` 标为 `UNBOUND_BATCH_RERUN`。10 项回归测试,其中 7 项在旧代码上失败 |
| D19 Windows CI 偶发失败(包内测试,内容自 `b032ad3` 未变):`test_executor_supervision.PollTests.test_successful_poll_records_heartbeat_and_state`(轮询超时,返回 `{"poll": "timeout"}`,无 `state`)与 `test_health_read_only`(真实 Native Host 子进程 2 秒读超时,`health` 返回 `ok=False`)。在繁忙的 Windows 运行器上依赖时钟 | **Candidate 3 已修**:模拟扩展把空闲读超时当成 EOF;成功路径的测试与 0.3 秒墙钟竞争。产品超时未改。以下为 Candidate 2 时的记录:**未修(产品冻结)**。CI 运行 47092999534 中各出现一次;同样内容在 47080637333、47081858179、47082533680 中通过。Codex 真机 W1 两次 425 项零失败 |

## 5b. 首次 GitHub Actions(Windows 运行器)运行的结果与处理

这是**真实 Windows 操作系统**上的 Python 测试,但不是真实 Chrome、Native Host 或用户安装,不能顶替 W1–W10。
- 第一次运行:Linux 全部通过;Windows batch 1、4、experimental 通过,batch 3 失败 8 项(D13、D14),batch 2 挂起 28 分钟被取消(D12 + D11)。
- 修复后第二次运行:Windows batch 3 通过。batch 2 与干净发行目录(Windows)仍挂起,原因确认是 D11/D12,**修复提交 `fac72d8` 之后的 CI 结果见最终报告,未在此处声称通过**。
- 已取消挂起的运行(`47002068743`),没有影响已完成的其他任务。
- 挂起防护:每个 CI 作业 `timeout-minutes`;`AGENT_RELAY_TEST_LIVE=1` 实时输出;`AGENT_RELAY_TEST_HANG_SECONDS`(CI 里 900/1500)到点用 `faulthandler` 打印所有线程栈并退出;不使用任何轮询等待 CI 的睡眠循环。
- 审查结论:HTTP 服务器都绑定字面量 `127.0.0.1`(没有 `localhost`,无 IPv4/IPv6 歧义);客户端有超时;`native_host`/适配器测试的读线程有 `join(timeout)`;`kiro_github` 的 `gh` 调用有 30 秒超时。未发现其他挂起点,但 Windows 上其余部分是否还有问题要等 CI 与真机任务。

## 5c. Executor 监督层(心跳、超时、非阻塞查询、恢复、续作)

`executors/supervision.py` + `run.py executor-monitor --executor X --budget N`:
- 状态全部从账本推导,一次调用只做一次有界扫描,没有循环、没有 sleep。中断后再次调用即续作;按"最久没轮询成功"优先,预算用完的任务进入 `deferred_to_next_pass`。
- 单次状态查询在工作线程里执行,最多阻塞调用者 `poll_budget` 秒(默认 20);超时、报错都记录为 `executor_poll_failure`,不抛异常;连续失败 3 次转 `check_connectivity`,成功一次即清零。
- 停滞(无活动超过 `stale_after`)和超时(超过 `task_timeout`)只**报告**(`operator_review`),不改状态为 FAILED,所以每仓库未完成上限仍然生效,不会因为"超时"而放行第二个任务。
- 不能提交、重发、关闭、合并或取消:测试断言扫描前后没有任何非 GET 请求。
- UNCERTAIN、崩溃在意图与结果之间的任务,指向 `reconcile`;有未完成状态但没有句柄的任务也指向 `reconcile`,不轮询。

## 6. 测试结果(本次运行)

| 套件 | 结果 | 等级 |
|---|---|---|
| 核心套件(Git 源码仓库,批次 1–4) | 327 项,0 失败,0 错误,0 跳过。上阶段 RC14 同等范围是 230/232 | S |
| 核心套件(在 `build_dist` 生成的干净发行目录里运行) | 327 项,0 失败,0 错误,7 跳过(依赖 `.git` 的测试)。发行目录 111 个文件,`check_package` 通过 | S |
| 实验套件 | `rc15-devtools` 103 项,windows-handoff 11 项,kiro-poc 5 项。未设置环境变量时 `rc15-devtools` 有 10 项真实测试跳过 | S |
| 真实上游 MCP + 云端 Linux 无头 Chrome | 10 项(8 项真实页面/扩展 + 2 项恢复)全部通过,连续 3 次,收尾无残留进程。`package-lock` 完整性字符串与任务书一致 | **C** |
| 变异检查 | 核心侧 9 项、诊断侧 5 项刻意破坏(默认启用、放行正式仓库、忽略证据哈希、spec 哈希不校验、桥接篡改检测、未完成上限、触发文本、记账、`--chromeArg`、日常配置检查、白名单、soak 停止、漂移检测)均被测试发现;1 项(params/spec 重复校验)存活,因为授权器里有同样的校验,属于冗余防线 | 测试有效性 |

**没有任何 Windows 真机或真实 Kiro 的测试通过。**

## 7. 未完成/受阻

- **Windows 真机 W1–W10**:任务书与脚本已备,全部 `NOT_RUN`。
- **Kiro Web 真实 PoC**:`BLOCKED`,需要账户所有者授权和一次性私有测试仓库(运行手册 `experimental/kiro-poc/POC-RUNBOOK.md`)。没有创建任何仓库、issue、评论,也没有产生 credits 消耗。
- **harness 原始版本**:`BLOCKED`,需要原始发行 ZIP。
- **CI 实跑**:需要把分支推到会触发 Actions 的位置并查看结果。

## 8. W3 阻塞修复(分支 `kiro/fix-devtools-session`)

Codex 报告 W3 FAIL(`not_listed`)。查明两个 Agent Relay 自身缺陷:诊断只在启动浏览器的那一次 `list_pages` 采样一次;解析器不认识带标题的页面行。另有两项上游行为:`about:blank` 覆盖启动页设置,以及专用配置只能被一个浏览器独占。修复限于诊断层与验收工具,扩展和 Native Host 未改。根因、证据、恢复命令见 `rc15-devtools/W3-LIFECYCLE.md`。云端真实 Chrome 证据见 `rc15-devtools/results/w3-lifecycle-cloud-20261203.json`(**不是 Windows 证据**)。W3 仍需在 Windows 上用持久会话重跑。

## 9. Candidate 2(分支 `kiro/rc15-candidate-2`,HOLD)

- 固定构建提交 `b032ad3b6e17150f56525dfa425f2f830e2f4501`,合并了 W3 会话修复、P0-A 扩展重连熔断(1.0.3)、P0-B 执行器修复、W1 测试隔离修复及衔接改动。
- `candidate/rc15/rc15-candidate-2-b032ad3.zip`,SHA-256 `3ff3a4525a56ef0ec70585059fa7329d28a7d756391f38f596248c85bbfadb83`。两次构建结果一致;构建目录内核心测试 425 项,0 失败。
- CI 运行 47050979570:13/13 成功,包括"Windows 单进程 + 值为空的 Git 配置"(即 Candidate 1 W1 的失败条件)。
- Candidate 1 原件、哈希与证据保留。更正后的 Candidate 1 真机历史:W0、W2、W3、W10、W13 PASS,W1 FAIL。
- 交接:`experimental/windows-handoff/CODEX-HANDOFF-2.md`。Candidate 2 的 W0–W14 尚未在 Windows 上执行。

## 10. Candidate 2 最终验收工具审计整改(只改 `experimental/` 与 CI;产品代码与 ZIP 未变)

- W0 按 Candidate 2 验证:ZIP `3ff3a452…fadb83`、构建提交 `b032ad3…`、包路径自构建以来未变;另外独立确认 Candidate 1 原件 `6a1860ba…8280` 未变。候选身份固定写在 harness 里,不读可编辑文件。
- 验收批次 `evidence\c2\c2-<UTC>\` 由 W0 创建并写入候选身份。每次尝试都另存,不覆盖;跨日期或隔天恢复读取的仍是同一批次。Candidate 1 的证据只读。
- W4 只由 `w4-gate` 判定:4a、4b、全部 5 个 c2 检查(含重连上限)都必须通过,遵守尝试次数上限,且属于同一批次、同一候选的 Windows 证据。
- W3–W14 全部在持久会话里进行;`diagnose`、`soak`、`w6-run` 对 Candidate 2 拒绝执行。
- W7 与 `verdict` 扫描整个批次,包括 JSON、JSONL、文本日志;W1 日志保存时已脱敏(含 8.3 短路径)。
- W9:实测 MCP 被杀会关闭它管理的浏览器;修复了"MCP 卡住时会话自己关闭接力浏览器"的缺陷。当时 W9 按现有标准无法通过,曾记为 `BLOCKED`;已由第 11 节的方案 A 取代。
- 发现但未修复(产品冻结):`install.py --help` 与 `uninstall.py --help` 会崩溃(帮助文字里的 `%USERPROFILE%` 被 argparse 当作格式符)。验收命令不使用 `--help`,不受影响。已登记为后续维护项 D15。

## 11. W9 方案 A:受控测试浏览器 + MCP 受限连接模式(只改 `experimental/`、验收工具与 CI;产品代码与 ZIP 未变)

- 接力 Chrome 由 `rc15-devtools/devtools_browser.py` 启动并拥有,生命周期独立于 MCP;MCP 只能用内部生成的 `--autoConnect --userDataDir=<已核实配置>` 连接。身份核实依据租约与操作系统事实(PID、创建时间、可执行文件、命令行中的随机会话 ID、端口文件新鲜度、回环监听者),不依据标记文件。设计、威胁模型、残余风险:`rc15-devtools/W9-ISOLATION.md`。
- harness:`browser-start`、`browser-status`、`browser-stop`、`mcp-kill`、`browser-smoke`(W2)、`w9-gate`;会话 `--connect`(Candidate 2 必须),会话命令 `browser <标签>`、`reset`。W9 只能由 `w9-gate` 判定。
- `devtools_diagnostics._host_signal` 改为取最近一次熔断复位之后的最新连接事件(连接模式下浏览器与 Worker 控制台跨会话保留)。
- 证据:模拟测试(`test_devtools_browser.py`、`ControlledBrowserHarnessTests`);Linux 真实 Chrome 9 项(`test_real_browser_lifecycle.py`)与完整流程演练(`results/w9-controlled-browser-cloud-20261203.json`);CI `controlled-browser` 作业(windows-latest、ubuntu-latest,真实 Chrome)。Windows 真机:待 Codex。

## 12. Candidate 3(分支 `kiro/rc15-candidate-3`,HOLD)

- 固定构建提交 `2ae459dd64e0eb122ca5931075e8de10877a7522`(父提交 `52b1e35`)。包内只改 5 个文件:`install.py`、`uninstall.py`(只改帮助文字)、`tests/test_console_encoding.py`、`tests/test_health_read_only.py`、`tests/test_executor_supervision.py`。扩展 1.0.3、Native Host、编排器、审批、执行器逐字节同 Candidate 2。
- `candidate/rc15/rc15-candidate-3-2ae459d.zip`,SHA-256 `3784b11b84f05dc7443caf371ed3c754357ad05c4ab1947bff5064eca511b915`。两次构建逐字节相同;构建目录内核心测试 426 项,0 失败,输出无 traceback。`MANIFEST-3.json`、`FILE-LIST-3.txt`、`DIFF-2-TO-3.txt`、`BUILD-INFO-3.json`。
- 验收工具:当前候选为 3(连接名 `com.agentrelay.host.rc15c`,批次 `evidence\c3\c3-<UTC>`,工作目录 `$Root\c3\`);Candidate 1、2 的证据只读。交接:`experimental/windows-handoff/CODEX-HANDOFF-3.md`;`CODEX-HANDOFF-2.md` 冻结(`TASKBOOK-2.md`)。
- 稳定性:`experimental/repeat_tests.py` 在 CI 两个平台上并行重复运行三个模块,另以 Candidate 2 原测试作阳性对照(必须检出连接重置)。
- 同类潜在问题(未在本轮范围内,未改):`tests/test_executor_security.py::ResourceTests::test_monitor_recovers_once_stuck_calls_finish` 最后一次轮询期望成功但预算 0.05 秒;`tests/test_adapter_nonce.py` 的模拟扩展同样把空闲超时当 EOF。CI 中尚未观察到失败。


## 13. Candidate 4(分支 `kiro/rc15-candidate-4`,HOLD)

- 起因:Candidate 3 Windows 真机 Gate A 核心客户模式 FAIL(Codex 在真实客户浏览器安装、发送之前发现,并正确停止):P0-A 自动绑定(唯一标签页、Host `tab_id`、内容脚本消息都能建立绑定);P0-B 页面加载即观察并转交未授权聊天正文。Candidate 3 的结论与证据不改。
- 修复(构建提交 `88ae202`):只有用户在扩展弹窗授权的聊天才可读写;授权绑定标签页、顶层框架、documentId、聊天身份、代际、协作会话、有效期;内容脚本默认休眠、只读本次事务的新回复;后台、Native Host、编排器三层边界。设计:`docs/AUTHORIZATION-MODEL.md`;用户指南:`docs/USER-GUIDE-zh.md`、`USER-GUIDE-en.md`。
- ZIP `rc15-candidate-4-88ae202.zip`,SHA-256 `88b2fe9e…b1c0`,两次构建一致;构建目录核心测试 450 项 0 失败。扩展 1.0.4,权限不变,exe 不变。
- 测试稳定性(只改测试):`test_executor_security`(并发测试的写线程失败时会让读线程无限循环,导致 Windows 上 61/150 与 600 秒挂起;成功路径轮询与 0.05 秒竞争)、`test_adapter_nonce`(模拟扩展把空闲超时当 EOF)。即 Candidate 3 报告里登记的两项同类潜在问题。
- 验收工具:当前候选 4(连接名 `.rc15d`,批次 `evidence\c4\c4-<UTC>`),新增 W15 客户模式授权与隐私;Candidate 1–3 证据只读;`TASKBOOK-3.md` 冻结。交接:`CODEX-HANDOFF-4.md`。
- 构建 `99a5e10`(ZIP `63c44455…dbfb`)在 Windows 重复负载作业中暴露出测试读线程让 FileLock 写线程超时;只改测试后在 `88ae202` 重建。`99a5e10` 的 ZIP 从未交付,已从 `candidate/` 移除(Git 历史保留)。残余风险:`FileLock` 是轮询式非公平锁,极端频繁的读者理论上可让写者超时(真实读者不会这样循环,产品锁未改)。

## 14. Candidate 5(分支 `kiro/rc15-candidate-5`,HOLD)

- 起因:Candidate 4 Windows 安全预检 Gate A FAIL(W0、W1、W2、W10、W13 PASS;Gate B、C BLOCKED;NOT_ACCEPTED):P0-A 停止/撤销后迟到的授权回执仍生效(4/4);P0-B 单页应用切换聊天时读取先于导航事件(两站);P0-C Native Host 重启后接受历史结果、同一读取结果写两次。Candidate 4 的结论与证据不改。
- 修复(构建提交 `bf0f63d`):授权请求生命周期与两段式 activate/commit;内容脚本与后台的实时聊天身份;ChatGPT 新聊天页不可授权、Muse 需 ID 样路径;Native Host 每进程请求表、按协议槽位消费、派发前持久化(偏移 fsync + `dispatch.jsonl`)、命令 30 秒过期、状态不明拒绝。设计:`docs/AUTHORIZATION-MODEL.md` 3.1、4.1、5。
- 偏移崩溃重放:在 Candidate 4 代码上故障注入实测复现(在转发中途杀死 Host,重启后两条 send 都被再次派发);Candidate 5 不再派发。证据:`experimental/RC15-CANDIDATE-5-EVIDENCE.md`。
- ZIP `rc15-candidate-5-bf0f63d.zip`,SHA-256 `2bc51a1e…b53e`,两次构建一致;构建目录核心测试 480 项 0 失败。扩展 1.0.5,权限不变,exe 不变。
- 首个构建 `bfdb822`(ZIP `686e1973…b429`)在 CI 真实 Chrome 作业失败(测试副本的补丁锚点不认 CRLF 检出),只改测试后在 `bf0f63d` 重建;`bfdb822` 的 ZIP 从未提交、从未交付。
- 验收工具:当前候选 5(连接名 `.rc15e`,批次 `evidence\c5\c5-<UTC>`,工作目录 `$Root\c5\`);W15 增加安全预检 U13–U18;新增 W16 真实客户 UAT-00 至 UAT-09;Candidate 1–4 证据只读;`TASKBOOK-4.md` 冻结。交接:`CODEX-HANDOFF-5.md`。
- 残余风险:Muse 身份是 URL 启发式(UAT-06 决定能否启用);Host 重启时进行中的 send 一律 UNCERTAIN;真实 Chrome 中扩展重新加载只在模拟中验证;`issued_at` 依赖本机时钟。

## 15. Candidate 6(分支 `kiro/rc15-candidate-6`,HOLD)

- 起因:Candidate 5 定向复核(`RC15-CANDIDATE-5-REVIEW.md`)确认五类发布阻塞缺陷;用户批准按复核提案修复,并补充安全检查。
- 修复(构建提交 `5cd8cf5`):A 授权请求在第一次异步调用前登记、目标聊天必填、唯一期限;B Host 进程操作系统锁;C 派发历史永久隔离、先查历史后查过期;D 正文绑定当前事务(会话、站点、最近一次已确认发送、只消费一次);E 暂停纪元。设计:`docs/AUTHORIZATION-MODEL.md` 第 8 节。证据:`RC15-CANDIDATE-6-EVIDENCE.md`。
- ZIP `rc15-candidate-6-5cd8cf5.zip`,SHA-256 `bdf62283…a46f`,两次构建一致;构建目录核心测试 524 项 0 失败。扩展 1.0.6,权限不变,exe 不变。
- 首个构建 `b9a9aa2`(ZIP `4ebe2786…6d6f`)在 Windows 发行目录作业中,变异 M15 因测试 C09 的时序(尚无偏移文件)未被发现;只改测试后在 `5cd8cf5` 重建;`b9a9aa2` 的 ZIP 从未提交、从未交付。
- 验收工具:当前候选 6(连接名 `.rc15f`,批次 `evidence\c6\c6-<UTC>`,工作目录 `$Root\c6\`);W15 增加 U19–U24;W16 原样保留;`TASKBOOK-5.md` 冻结。交接:`CODEX-HANDOFF-6.md`。
- 残余风险:Muse 身份(UAT-06);一个安装只支持一个 Chrome 配置;隔离永久,之后需要人工处理旧的 UNCERTAIN;真实 Chrome 中的扩展重新加载只在模拟中验证。

## 16. Candidate 7(分支 `kiro/rc15-candidate-7`,HOLD)

- 起因:Candidate 6 独立审计:并发 `read_latest` 让同一条最终回复被消费两次(复现 20/20);Windows W1 FAIL(`test_run.TestTwoModes`,`KeyError: 'status'`),根因未确定,GitHub Windows 运行器上 600 次单独、8,090 次负载、12 次完整套件未复现;诊断分支 `diag/rc15-c7-w1`、`diag/rc15-c7-w1-2` 保留。用户批准 Candidate 7 方向、R01–R14,之后批准 `run.py` 修正与构建。
- 修复(构建提交 `29e7e78`):账本事务锁(检查 + 持久消费记录一步完成,`send()` 写新事务也持锁);不可读账本 `ledger_integrity_unknown`,`verify` 报 `unreadable_record`;`run.py advance` 消息记录用 `send_nonce`/`read_nonce`(Candidate 6 及更早在 Native Host 模式下两侧都抛重复 nonce);流式回复不推进;按事务(`reply_to_nonce`)判断已记录;消费后崩溃 → PAUSED + `manual_recovery_required`,不重放、不重发。设计:`docs/AUTHORIZATION-MODEL.md` 第 9 节。证据:`RC15-CANDIDATE-7-EVIDENCE.md`、`RC15-CANDIDATE-7-TRACEABILITY.md`。
- ZIP `rc15-candidate-7-29e7e78.zip`,SHA-256 `c2c73a5b…0690`,两次构建一致;构建目录核心测试 544 项 0 失败。扩展 1.0.7,权限不变,exe 与 `native_host.py` 不变。
- 验收工具:当前候选 7(连接名 `.rc15g`,批次 `evidence\c7\c7-<UTC>`,工作目录 `$Root\c7\`);W15 增加 U25–U26;W16 原样保留;`TASKBOOK-6.md` 冻结。交接:`CODEX-HANDOFF-7.md`。CI:核心分批作业的挂起看门狗 900 s → 1500 s(Windows 批次 4 约 15 分钟,一直在推进;只改 CI 配置)。
- 残余风险:Candidate 6 的 W1 根因未知;真实 Chrome 的 Native Host 场景只在 Linux 上运行;Muse 身份(UAT-06);真实 ChatGPT/Muse 未验证;重复负载作业中执行器测试偶发 FileLock 超时(重跑通过,执行器未改)。

## 17. Candidate 8(分支 `kiro/rc15-candidate-8`,HOLD)

- 起因:Candidate 7 的 `run.py` 恢复检查可被绕过(两位独立复核者确认),Candidate 7 不得用于客户验收。
- 修复(批准的源码提交 = 构建提交 `d792db5`):项目级恢复门(所有站点、所有未恢复的消费与已确认发送;`advance`、`resume`、`Adapter.send`/`read_latest` 原子检查);每项目一把锁;恢复完整性(只有恰好关闭最早一项的有效记录才算,按发生顺序,被拒记录只作历史);`run.py recover`。复核报告:`RC15-CANDIDATE-8-PREBUILD-REVIEW.md`;构建报告:`RC15-CANDIDATE-8-BUILD-REPORT.md`。
- ZIP `rc15-candidate-8-d792db5.zip`,SHA-256 `0a24f8cf…90f0`,两次构建一致;构建目录核心测试 579 项 0 失败 38 跳过。扩展 1.0.8,权限不变,exe 与 `native_host.py` 不变。
- 验收工具:当前候选 8(连接名 `.rc15h`,批次 `evidence\c8\c8-<UTC>`,工作目录 `$Root\c8\`);W15 增加 U27–U28;`TASKBOOK-7.md` 冻结。交接:`CODEX-HANDOFF-8.md`。
- 状态:CANDIDATE 8 BUILT — READY FOR INDEPENDENT WINDOWS ACCEPTANCE;PRODUCTION RELEASE: HOLD。
