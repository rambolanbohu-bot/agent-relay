# Agent Relay RC15 用户安装与使用指南(草稿)

**状态:草稿,发布状态 HOLD。** 本文只写已经被测试证实的内容,没有在 Windows 真机验证的地方会明确标出。RC14 的基础安装请先读 `docs/START-HERE-English.md` / `docs/START-HERE-中文.md`;RC15 不改变它们。

## 1. RC15 新增了什么(三块,彼此独立)

1. **Chrome DevTools MCP 诊断(可选,只读)**:帮你判断"为什么接力没动":扩展是否加载、Service Worker 是否活着、Native Host 是否连上、页面输入框/发送按钮/生成状态、控制台与网络是否有错误。它**只观察**,结果不能用来发送、重发、批准或判定消息完成。
2. **通用执行器(默认关闭)**:把一个小的开发任务交给外部执行器(目前只有 Kiro Web + GitHub,且尚未通过真实验证)。需要你显式启用并通过本地审批页批准每一个任务。
3. **修复与工具**:Windows 控制台代码页导致安装器/审批页崩溃的修复;干净发行目录构建;CI。

关闭 2 和 3 不影响 ChatGPT↔Muse 接力;MCP 完全不可用时接力照常工作。

## 2. 安装 RC14 接力(与以前相同)

按 START-HERE 文档:安装 Python 3、Chrome,运行 `install.bat`,**记下一次性 PIN**,在 `chrome://extensions` 里加载 `transport\extension`。
RC15 修复:在 cp437/cp1252 之类的控制台里不再因为中文提示而崩溃,PIN 一定会显示(**尚未在真机验证**)。

## 3. 使用诊断(可选)

需要 Node.js 和官方 `chrome-devtools-mcp@1.15.0`(由你自己安装;本项目不会自动安装)。安全规则:
- 默认使用一次性临时浏览器配置,**不会**连接你日常的 Chrome 或标签页。
- 要看已登录的聊天页面,先用 `devtools_profile.py` 建一个专用测试配置,只登录**测试账号**。
- 报告里只有计数和固定状态词,不含网址、标题、聊天文字、Cookie。

```powershell
py -3 experimental\rc15-devtools\devtools_diagnose.py --node <node.exe> --entry <MCP 入口> --extension-id jeelmedmciafjnfdpnjgbgipplcddhka --environment windows_real_chrome
```
(`experimental/` 不在发行包里;从源码仓库运行。)

## 4. 执行器(高级,默认关闭)

不要启用,除非你已经完成了 `experimental/kiro-poc/POC-RUNBOOK.md` 的真实验证。
- 状态:`py -3 orchestrator\run.py --skill-root . executors` 显示是否启用、有哪些执行器。
- 即使启用,每个任务都必须在本地审批页用安装 PIN 批准,审批绑定仓库、任务文本哈希、触发方式和操作范围,一次有效。聊天里说"批准了"无效。
- 执行器**不会**合并、发布、部署、关闭或删除任何东西。结果只是一个分支和 PR,由你在 GitHub 上审阅。
- 外部返回的名称一律当数据,不会当指令。

## 5. 常见问题

| 现象 | 说明 |
|---|---|
| `executors_disabled` | 默认状态,正常。 |
| `protected_repo_requires_verified_poc` | 官方仓库被保护,必须先完成真实 PoC。 |
| `open_task_limit` | 同一仓库已有未完成(或状态不明)任务;先 `executor-monitor`/`executor-reconcile`。 |
| 任务状态 `UNCERTAIN` | 不知道远端有没有创建。**不要重发**;运行 `executor-reconcile`,再看仓库。 |
| 诊断报告 `service_worker: not_listed` | 扩展 Service Worker 可能只是休眠,不等于故障;刷新聊天页再试。 |
| `ambiguous_chatgpt_tabs` | 开了不止一个 ChatGPT 标签页,接力需要明确绑定,否则拒绝发送。 |

## 6. 卸载与清理

`uninstall.bat`;专用测试配置目录和 `orchestrator\state\` 下的执行器账本可手工删除。

## 7. 已知限制(与发布状态一致)

Windows 真机验收 W1–W13 尚未执行;Kiro Web 真实 PoC 尚未执行;harness 原件无法核实;长时间无人值守未验证;扩展为开发者模式加载,非商店版。
