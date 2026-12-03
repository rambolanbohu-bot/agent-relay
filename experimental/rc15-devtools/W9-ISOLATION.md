# W9(MCP 故障不影响中继):实测行为、设计限制、待审方案

结论:**用当前的持久会话架构,W9 按现有标准无法通过。** 本文不降低标准,不伪造通过。W9 在 Candidate 2 任务书里先记 `BLOCKED`(原因 `design_limitation_mcp_owns_relay_browser`),等 ChatGPT 审查下面的方案后再决定。

## 实测(云端 Linux 无头 Chrome 151,chrome-devtools-mcp 1.15.0,本地测试页;不是 Windows 证据)

证据文件 `results/w9-isolation-cloud-20261203.json`,复现脚本 `results/repro/w9_isolation_repro.py`、`results/repro/w9_hang_after_fix.py`。

| 实验 | 做法 | 结果 |
|---|---|---|
| E1 结束 MCP | 持久会话(MCP 启动并管理的 Chrome,即接力浏览器)中 `kill -9` node | 5 秒内,该配置下的浏览器进程从 1 个变成 0 个。接力标签页随浏览器一起关闭 |
| E2 MCP 卡住(修复前) | 对 node 发 SIGSTOP,然后诊断 | 诊断返回 `unavailable: timeout`。之后会话自己的恢复逻辑终止了卡住的 MCP,结果浏览器也被关闭:**是我们自己的缺陷** |
| E2 MCP 卡住(修复后) | 同上 | 两次诊断都是 `unavailable: timeout`,浏览器保持运行;恢复(SIGCONT)后,同一个 MCP 进程和同一个浏览器都恢复正常,标签页完整;结束会话时浏览器才关闭 |
| E3 连接模式(未采用,只作对照) | 先单独启动专用配置的 Chrome,再让 MCP 以 `--autoConnect --userDataDir=<专用配置>` 连接,然后 `kill -9` MCP | MCP 能连上并列出接力标签页;MCP 被杀后 Chrome 继续运行 |

原因:Puppeteer 以 `pipe: true` 启动 Chrome。管理 Chrome 的进程一退出,调试管道随之关闭,Chrome 也就退出(上游 `BrowserManager.#launch`)。连接模式下,`close()` 只断开连接,不关闭浏览器。

## 本次修复(只在 `experimental/`)

`devtools_session.DevToolsSession`:使用专用配置时(MCP 启动的 Chrome 就是接力浏览器),如果 MCP 只是超时而进程仍在,会话**不会**终止它。它报告 `unavailable: timeout`,下次在同一进程上重试。隔离配置的会话,以及 MCP 确实已退出的情况,行为不变。新增回归测试在 `test_devtools_lifecycle.py::RelayBrowserKeptOnTimeoutTests`。

修复的意义:诊断层"卡住或不可用"不再波及接力浏览器(对 W12 与 W14 并行进行尤其重要)。但它**不能**让"真正结束 MCP 进程"不影响浏览器:那是上游的启动方式决定的。

## 现有 W9 标准为什么做不到

W9 要求第 2 轮中途结束 `node.exe`,讨论仍完成 6 发 6 收。在持久会话里,结束 `node.exe` 就是关闭接力浏览器(E1),所以接力必然中断。产品代码本身并不依赖 MCP;是验收环境把"诊断层"和"浏览器"绑在了同一个进程上。

## 最小方案(需要 ChatGPT 审查;都没有实现)

**方案 A:连接模式,只允许已标记的专用测试配置(推荐审查)。**
- 做法:操作者用专用配置手动启动 Chrome(`--user-data-dir=<带标记的专用目录> --remote-debugging-port=0`),中继在其中运行。MCP 只以 `--autoConnect --userDataDir=<同一目录>` 连接,通过该目录下的 `DevToolsActivePort` 找到这个浏览器。结束 MCP 不影响浏览器(E3)。
- 需要放开的守卫:目前 `--autoConnect` 与原始 `--userDataDir` 都被拒绝。只在 `check_dedicated_profile()` 通过时允许这一种组合;`--browserUrl`、`--wsEndpoint` 和任意目录仍然禁止。
- 风险:测试期间,本机同一用户下的任何进程都能连接这个回环调试端口。缓解:只用一次性测试配置和测试账号;端口随机(`=0`);测试结束删除 `DevToolsActivePort`;不连日常浏览器。这是安全边界的变化,必须先审查。

**方案 B:两个浏览器。** 接力在操作者启动的浏览器里运行;MCP 只诊断另一个专用配置的浏览器。W9 能通过,但诊断就看不到接力标签页,W5、W6、W11 的对照意义下降。不推荐。

**方案 C:保持架构,W9 维持 BLOCKED。** 中继对 MCP 无依赖这一点,以代码证据和 E2 修复后的行为为准。最终判定因此保持 `NOT_ACCEPTED`,直到 W9 有决定。

方案 A 或 B 都需要改诊断层的安全守卫和任务书,但不涉及包内代码,也不需要重建 Candidate 2 的 ZIP。
