# RC15 剩余发布门清单

发布状态:**HOLD**。下面每一项只有在有对应证据时才能改为 PASS。证据等级:S 模拟,C 云端 Linux 无头真实 Chrome,CI GitHub Actions(真实 Windows/Linux 操作系统,无浏览器扩展),W Windows 真机,K 真实 Kiro。

| 门 | 内容 | 当前状态 | 证据 / 阻塞 |
|---|---|---|---|
| G1 | 核心测试在 Git 仓库与干净发行目录通过(Linux + Windows) | **PASS(CI)** | 提交 `b855441`,CI 运行 `47006681275`,12/12 作业成功(我与 ChatGPT 各自核实) |
| G1b | 冻结候选 `1d84bba` 的 CI(运行 `47012589697`) | 见 `candidate/rc15/BUILD-INFO.json` 与最终报告 | 单次查询结果,不在此预先声称 |
| G1d | 候选 ZIP 与分支顶端的差异:候选 `b156d5b` 之后 `executors/kiro_github.py` 修了"无证据报 RUNNING"(见 RESULTS-limited-connectivity.md)。候选 ZIP 保持可追溯、不改;**若执行器要进入验收,必须重建新候选**(Windows W1–W14 不涉及执行器,不受影响) | 已记录 | CODEX-HANDOFF 的核对命令只检查冻结提交到构建提交之间无逻辑差异,仍然成立 |
| G1c | 候选安装包已构建,哈希与文件清单已记录 | **完成(构建后)** | `candidate/rc15/`;**这不是发布,也不是真机验收** |
| G2 | RC14 基线在 Windows 真机复现(W1) | NOT_RUN | 需要 Windows 真机 |
| G3 | 上游 MCP 在 Windows 真实启动、清理(W2) | NOT_RUN | 同上 |
| G4 | 扩展 + Service Worker + Native Host 在真实 Chrome(W3、W4);**接力测试必须跑在已安装的候选上(`ident` 核对)** | NOT_RUN | 同上 |
| G5 | 真实页面输入框、富文本、选择器漂移(W5) | NOT_RUN | 同上 |
| G6 | 回复生成/完成信号:量化准确率与回执对照(W6;输入框≥95%、生成状态≥90%、稳定对完成≥90%、误判稳定=0) | NOT_RUN | 同上 |
| G7 | 证据脱敏人工抽查(W7) | NOT_RUN | 同上 |
| G8 | 故障注入、多标签页、焦点隔离、多窗口(W8) | NOT_RUN | 同上 |
| G9 | MCP 故障不影响中继(W9) | NOT_RUN(云端 S/C 已证明代码独立) | 需真实三轮 |
| G10 | 发行包隔离(W10) | 部分:CI 已验证干净目录构建与检查;Windows 真机构建待做 | |
| G11 | 真实 ChatGPT↔Muse 双向接力 6/6(W11) | NOT_RUN | 同 GATE-AUTONOMY/SEAMLESS 的既有未验证状态 |
| G12 | 长时间无人值守 ≥2 小时(W12) | NOT_RUN | 云端 soak 只有秒级,不算 |
| G12b | 两小时真实持续接力(W14,与 W12 分别判定) | NOT_RUN | 需要 Windows 真机;`w14-score` 要求 ≥2h、≥20 轮、成功率≥95%、重复与重发为 0 |
| G13 | Windows 控制台代码页实测(W13) | NOT_RUN(CI 已在 Windows 运行器上通过 cp1252 回归测试) | 真机 cp437/cp1252 待测 |
| G14 | Kiro Web 正式 PoC | **未通过;有限连通性 PoC 已完成并保留证据** | 规范与能力清单:`docs/KIRO-WEB-INTEGRATION-SPEC.md`。**首选触发=GitHub Issue + `kiro` 标签(R)**;`/kiro` API 评论未验证、不作默认。仍缺:经审批链的适配器 PoC(任务书 `kiro-poc/PHASE2-APPROVAL-POC.md`,等所有者 PIN)、人工标签、credits。**分支保护永久 BLOCKED**(免费套餐,不重复尝试)。`poc_verified=false`,执行器默认禁用 |
| G14b | 执行器缺陷:预检失败被记成 UNCERTAIN 且无法释放名额(规范 5.1) | **已修复,待合入候选 2**(分支 `kiro/fix-executor-p0`) | 确定未发送记为 FAILED;状态 B/C 保持 UNCERTAIN;经审批的操作员释放路径;`expectedFailure` 已移除。PoC 增加第 12 项分支保护检查,当前真实结果 BLOCKED |
| G14c | 候选 2 构建方案(`experimental/CANDIDATE-2-BUILD-PLAN.md`) | 方案已写,**未构建** | 触发条件 A–E |
| G15 | 执行器接入生产使用 | **关闭** | 必须 G14 通过且证据哈希写入配置;默认禁用 |
| G16 | harness 原件(`rc14v5_b4_harness.js`、`rc14v6_stop_harness.js`)与清单一致 | **BLOCKED** | 缺原始发行 ZIP;见 RC15-STATUS 第 1 节 |
| G17 | 冻结 RC14 ZIP(`81f3505b…`)可复现 | 不可复现 | ZIP 不在仓库;当前构建是新候选 |
| G18 | RC14 既有门:GATE-AUTONOMY、GATE-HITL、GATE-SEAMLESS-CONTINUITY | PENDING(继承) | 本阶段未改变 |
| G19 | 文档版本漂移(docs/ 仍有 rc4 内容) | 未处理 | 用户指南草稿以 RC15 现状为准;正式文档需重写 |
| G20 | 干净 Windows 安装、卸载、更新 | NOT_RUN | 继承自 RC14 的"未验证" |
| G21 | 未签名构建、扩展非商店版 | 已知限制 | `.exe` 与 CWS 分发另有 review 分支,不在本分支范围 |

最终发布建议:**HOLD**。解除条件:G2–G13、G16 取得证据,G14/G15 按需。
