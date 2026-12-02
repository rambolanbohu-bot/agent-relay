# RC15 Windows 真机独立验收任务

云端沙箱没有 Windows、有头 Chrome、Native Host 注册表项,也不能登录 chatgpt.com 或 muse.ai。
下面所有任务都必须由有 Windows 机器的操作者执行。云端测试结果不得写成这些任务的结果。
每个任务产出的证据文件环境标签必须是 `windows_real_chrome`;没做的任务保持 `NOT RUN`。

通用规则:
- 使用一次性 Windows 测试账号与一次性 Chrome 配置,不用个人或客户会话。测试用 ChatGPT/Muse 账号只发预先写好的非敏感消息。
- 上游依赖由操作者显式安装并固定版本(参考版本 `chrome-devtools-mcp@1.15.0`,npm integrity `sha512-aTzn91oqq4e/uHE8NJvXF21yGS4svisILdBisKJ1jx1BZEuxRbuZTokCAYe2cD7KimB3MY/PTJH4gkIPMu67Pw==`;要求 Node `^20.19.0 || ^22.12.0 || >=23`)。本仓库代码不自动安装任何依赖。
- 入口脚本路径要从已安装包的 `bin` 字段解析,不要照抄 README 示例。1.15.0 的实际路径是 `out/Default/gen/src/bin/chrome-devtools-mcp.js`。
- 诊断只观察。任何 DOM、网络、控制台证据都不能用来授权重发、标记完成或绕过审批。
- 出现 `UNCERTAIN` 就停,对照 Native Host 回执和聊天历史,不盲目重发。

| 编号 | 任务 | 步骤 | 通过标准 | 状态 |
|---|---|---|---|---|
| W1 | 复现 RC14 基线 | 在 Windows 上取 RC14 v6 包(校验 ZIP SHA-256 `81f3505b…0def3f`),运行 `tests/run_tests.py` 三个批次与 `tests/release_gate.py` | 232 项全过,发布门通过;另运行 `test_rc14_rich_editor`、`test_adapter_cli_encoding`(2 项)。结果与云端 230/232(2 项因 Git 检出布局失败)对照 | NOT RUN |
| W2 | 上游 MCP 启动与清理 | 固定版本后运行 `experimental/rc15-devtools/devtools_probe.py`;再运行 `devtools_diagnose.py --environment windows_real_chrome` | 退出码 0;结束后无残留 node/chrome 进程;一次性配置目录已清理;云端未覆盖的 `--headless` 与有头 Chrome 差异要记录 | NOT RUN |
| W3 | 扩展类别在有头 Chrome 下可用 | 有头模式加载 RC14 扩展 `transport/extension`(ID `jeelmedmciafjnfdpnjgbgipplcddhka`) | `list_extensions` 列出扩展且 Enabled;`list_pages` 列出其 Service Worker | NOT RUN |
| W4 | Native Host 信号 | 安装 RC14 Native Host(`com.agentrelay.host`);先在未注册状态运行诊断,再在注册后运行 | 未注册:`host_signal = native_host_not_registered`;注册后:`native_host_connected` 且无持续重连 | NOT RUN |
| W5 | 真实页面 DOM 状态 | 在测试账号的 chatgpt.com 与 muse.ai 页面运行诊断(不发消息) | `dom.composer_count ≥ 1`;空输入框时 `send_present` 的实际值如实记录(RC14 文档说空输入框没有发送按钮);选择器漂移要记录,但不要在本任务里改 `content.js` | NOT RUN |
| W6 | 回复生成与完成状态 | 由 RC14 正常流程发一条预设消息;期间重复运行诊断 | 生成中 `reply_state = streaming`,完成后 `idle`;与 Native Host 回执的 `MESSAGE_SENT/RESPONSE_COMPLETED` 对照,不一致只记录,不据此动作 | NOT RUN |
| W7 | 证据脱敏 | 对 W5、W6 的证据文件做人工检查 | 无 URL 路径、查询串、标题、消息文本、邮箱、令牌、Cookie;泄露扫描零命中 | NOT RUN |
| W8 | 故障注入(Gate 5) | 依次:关闭并重开标签页、让 Service Worker 休眠、保留过期标签页绑定、同站开两个标签页、把目的地改成错误站点 | 诊断报告对应状态(`not_listed`、`ambiguous_*_tabs` 等);**RC14 不产生重复发送**;随机取消一次 MCP 进程,中继仍正常 | NOT RUN |
| W9 | MCP 故障不影响中继 | 运行 RC14 三轮讨论,中途杀掉 MCP 进程并保持其关闭 | 讨论照常完成,账本无异常,没有任何依赖 MCP 的代码路径 | NOT RUN |
| W10 | 发布隔离(Gate 6) | 构建 Chrome 商店候选包与便携包 | 包内不含 `experimental/`、DevTools 工具、`debugger` 权限;`check_package` 在干净导出目录通过 | NOT RUN |

## Kiro 真实触发 PoC(不需要 Windows,但需要账号决定)

这些在云端没有执行,因为需要真实的 Kiro 订阅状态和一次性测试仓库,而且会产生公开的 issue。

| 编号 | 任务 | 通过标准 | 状态 |
|---|---|---|---|
| K1 | 在一次性私有仓库安装 Kiro Agent GitHub 应用,确认你的 Kiro 订阅可用 Kiro Web | 能在 app.kiro.dev 看到该仓库 | NOT RUN |
| K2 | 人工给测试 issue 加 `kiro` 标签 | Kiro 创建功能分支并开 PR;记录 PR 如何关联 issue(`#N`、标记还是别的) | NOT RUN |
| K3 | 用 `gh api` 以你的账号发 `/kiro` 评论 | 记录是否触发。脚本发出的评论能否触发没有官方文档,这是 `trigger="comment"` 能否使用的前提 | NOT RUN |
| K4 | 对 K2 的 PR 运行 `KiroGitHubExecutor.collect` | 分支隔离标志、敏感路径、检查计数与 GitHub 页面一致;`_linked_prs` 启发式命中 | NOT RUN |
| K5 | 找出"Needs attention"在 GitHub 上的表现 | 若没有 API 可见信号,保留 `NEEDS_ATTENTION_SUSPECTED` 超时策略并记录 | NOT RUN |
| K6 | 默认分支保护 | 在测试仓库开启保护,确认 Kiro 无法直推,只能 PR | NOT RUN |

Kiro CLI 无头模式是未来可选方案,不要求安装或购买,本批任务不包含。
