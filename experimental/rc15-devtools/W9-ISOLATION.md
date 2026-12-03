# W9:受控测试浏览器 + MCP 受限连接模式(已批准的方案 A,已实现)

状态:已在 `experimental/` 与验收工具中实现;Linux 真实 Chrome 已验证;**Windows 真机证据待 Codex**。产品代码与 Candidate 2 ZIP 未改。W9 的判定标准没有降低。

## 1. 架构

```
            ┌──────────── 核心传输(判定只看这里)────────────┐
 ChatGPT/Muse 标签页 ── 扩展 content.js/background.js ── Native Host ── Orchestrator(账本)
            └──────────────────────────┬────────────────────┘
                                       │ 同一个受控 Chrome
 devtools_browser.start ── 启动、拥有 ──┘(分离进程;随机回环调试端口;租约)
                                       │
 DevToolsSession(连接模式) ── chrome-devtools-mcp --autoConnect --userDataDir=<已验证的专用配置>
            可选诊断层,authority:"none";可以启动、断开、崩溃、重启,不影响上面任何一层
```

- **浏览器的生命周期属于启动器,不属于 MCP。** `devtools_browser.start` 启动 Chrome,与所有 Python/MCP 进程分离(Windows:`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`;POSIX:新会话),参数为 `--user-data-dir=<专用配置> --remote-debugging-port=0 --agent-relay-session=<32 位随机十六进制>`。结束诊断会话(`quit`)只结束 MCP;清理浏览器是另一步(`browser-stop`)。
- **MCP 只能连接。** `--autoConnect --userDataDir=<配置>` 只能由 `devtools_session.connect_flags()` 生成,前提是 `devtools_browser.verify()` 刚刚通过。`build_flags`/`extra_flags` 仍然拒绝 `--autoConnect`、`--userDataDir`、`--browserUrl`、`--wsEndpoint`、`--remote-debugging-*`;连接模式与 `extra_flags`/`dedicated_profile` 同时给出也被拒绝(`connect_mode_takes_no_other_flags`)。
- **每次(重新)连接 MCP 之前都完整验证一次**(`_spawn`);**每次诊断调用之前做一次廉价检查**(`quick_check`:磁盘上的租约与 `DevToolsActivePort` 仍是验证通过时的那一份)。浏览器被任何人重启后检查失败,会话丢弃当前 MCP(上游可能已经悄悄连上新浏览器),重新完整验证后才再连接。
- **连接模式下会话从不结束浏览器**(`owns_relay_browser=False`):MCP 卡住或死掉时,丢弃并重启的只是 MCP 进程。launch 模式下"超时不杀 MCP"的旧修复保留。

## 2. "这是本次测试的浏览器"如何证明(`verify`)

不信任标记文件。启动时在配置目录写租约 `.agent-relay-browser-lease.json`(会话 ID、PID、进程创建时间、可执行文件路径与 SHA-256、配置路径、端口、WebSocket 路径、启动时间)。验证时逐项从操作系统取得事实:

| 检查 | 拒绝原因 |
|---|---|
| 配置目录:绝对路径、有标记、不在日常 Chrome/Edge/Chromium/Brave 配置位置(文字与真实路径都查) | `profile_is_daily_browser_location`、`profile_not_dedicated` |
| 路径上任何一级是符号链接或重解析点(Windows 联接点) | `profile_path_has_link` |
| 真实路径与给出的路径不同(Windows 先展开 8.3 短名) | `profile_path_resolves_elsewhere` |
| 租约存在、属于这个配置、会话 ID 格式正确 | `no_browser_lease`、`lease_profile_mismatch`、`lease_session_invalid` |
| PID 存活,且创建时间与租约一致(防 PID 复用) | `browser_not_running`、`browser_pid_reused` |
| 进程的可执行文件与租约一致 | `browser_exe_mismatch` |
| 进程命令行带本次会话 ID 和这个配置 | `browser_session_mismatch`、`browser_profile_arg_mismatch` |
| `DevToolsActivePort` 写于本次启动之后,内容与租约的端口和路径一致 | `port_file_stale_or_missing`、`port_file_not_this_launch` |
| 端口处于监听、只在回环地址、监听者恰好是这个 PID | `debug_port_not_listening`、`debug_port_not_loopback`、`debug_port_owner_mismatch` |
| `http://127.0.0.1:<port>/json/version` 返回的 WebSocket 地址是租约里的那个 | `devtools_endpoint_mismatch` |

Chrome 可执行文件(`verify_chrome`):文件名必须是 `chrome.exe`/`chrome`/`chromium`;Windows 上必须位于 `Program Files`、`Program Files (x86)` 或 `%LOCALAPPDATA%` 下的 `Google\Chrome\Application`;Linux 上拒绝脚本包装;记录 SHA-256。
已在运行时再次 `start` → `browser_already_running`。`stop` 只结束验证通过的那个进程(先正常关闭,一半等待时间后再强制,强制前再核对创建时间);无法证明归属时拒绝,绝不结束别人的 Chrome。

操作系统事实的来源:Linux 读 `/proc`(`/proc/<pid>/{exe,cmdline,stat}`、`/proc/net/tcp{,6}` 与套接字 inode);Windows 用固定的 PowerShell 查询(`Get-CimInstance Win32_Process`、`Get-NetTCPConnection`),只把整数插入查询。

**谁连着这个浏览器**:按到调试端口的已建立 TCP 连接统计(`attachment`:`mcp_clients` = node 进程,`devtools_clients` = 全部客户端,`browser_processes` = 这个配置下的 Chrome 主进程)。不按命令行统计:上游 MCP 在 Linux 上会改写自己的进程标题(实测命令行只剩 `chrome-devtools-mcp`),而别的工具在别的浏览器上的 MCP 并没有连这个端口。`mcp-kill` 只结束连着这个端口的 node 进程。

## 3. 威胁模型与残余风险

保护对象:用户的日常浏览器配置与账号;测试账号会话;账本完整性(不重复、不重发、不越权)。

| 威胁 | 处理 |
|---|---|
| 让 MCP 连接日常 Chrome/Edge | 日常位置拒绝(文字与真实路径);链接/联接点拒绝;MCP 只能用内部生成的连接参数,目标必须通过 `verify` |
| 伪造标记或伪造租约,指向不是本启动器启动的 Chrome | 命令行里必须有本次随机会话 ID;创建时间、可执行文件、端口监听者都要吻合 |
| 旧的或伪造的 `DevToolsActivePort` | 写入时间必须晚于本次启动,端口与 WebSocket 路径必须等于租约,且端口确实由该 PID 在回环地址监听 |
| 任意 `browserUrl`/`wsEndpoint`/远程调试地址 | 参数层拒绝;连接模式不接受任何额外参数 |
| 诊断驱动发送/重发/批准 | 只读工具白名单不变;连接模式模块不导入编排器、账本、Native Host 或审批代码(有测试);W9 门禁要求 MCP 重启前后账本记录数不变 |
| 浏览器被重启后 MCP 悄悄连上新实例 | 每次调用前 `quick_check`;失败即丢弃 MCP 并重新完整验证 |

残余风险(接受,写入任务书):
1. **检查与使用之间的时间窗(TOCTOU)。** `verify` 通过到上游 MCP 读取 `DevToolsActivePort` 之间,同一用户的进程理论上可以替换该文件。缓解:窗口很短;每次调用前的 `quick_check` 会发现文件被换;只在一次性测试配置上运行。
2. **同一用户的本地进程在测试期间可以连接回环调试端口。** 这是 Chrome 远程调试本身的性质。缓解:端口随机、只在回环地址;只用测试账号与一次性配置;测试结束 `browser-stop`(删除租约与 `DevToolsActivePort`)。
3. **Windows 的进程与端口事实依赖 PowerShell(CIM、NetTCPIP 模块)。** 查询失败时一律按"无法确认"拒绝,不会放行;但会让验收命令失败,需要在报告里如实写出。
4. **上游 MCP 的版本检查子进程**(`check-latest-version.js`,实测存在)会访问网络;它不连接浏览器,不计入 `mcp_clients`。版本固定为 1.15.0。

## 4. 证据(区分类别)

| 类别 | 内容 | 位置 |
|---|---|---|
| 模拟(假操作系统) | 每个拒绝原因、日常 Chrome/Edge、联接点属性、PID 复用、端口归属与非回环、浏览器重启后丢弃 MCP、连接模式不发送;harness 的连接会话、快照、精确结束 MCP、W9 门禁全部失败分支 | `test_devtools_browser.py`、`test_w_harness.py::ControlledBrowserHarnessTests` |
| Linux 真实 Chrome(云端无头 Chrome for Testing 151 + MCP 1.15.0) | 8 项真实测试:结束/强杀 MCP 后浏览器身份不变、标签页保留、MCP 重启不产生第二个浏览器;错误身份、端口被他人占用、0.0.0.0 监听、旧端口文件、外来 Chrome(且 `stop` 不杀它)、符号链接、伪造日常路径、任意端点全部拒绝 | `test_real_browser_lifecycle.py` |
| Linux 真实 Chrome,完整 W9 流程演练 | 通过真实 harness 命令:`browser-smoke` PASS;四个快照 PID/创建时间/会话摘要一致;MCP 停止期间 `mcp_clients=0`、账本 4→8→12;MCP 重启后 `mcp_clients=1`、`browser_processes=1`、两个测试标签页保留、账本仍为 12;门禁只因"不是 Windows"FAIL | `windows-handoff/w9_cloud_rehearsal.py`、`results/w9-controlled-browser-cloud-20261203.json` |
| CI(windows-latest 与 ubuntu-latest,真实 Chrome 稳定版) | `test_real_browser_lifecycle.py`,包括 Windows 上的 `mklink /J` 联接点与 PowerShell 事实来源 | `.github/workflows/ci.yml` 的 `controlled-browser` 作业 |
| Windows 真机 | W2 `browser-smoke`、W9 十二步流程 | **待 Codex**(CODEX-HANDOFF-3.md,Candidate 3) |

## 5. 历史:为什么旧架构做不到(保留原测量)

证据 `results/w9-isolation-cloud-20261203.json`,复现脚本 `results/repro/`。

| 实验 | 结果 |
|---|---|
| E1 结束 MCP(MCP 启动的 Chrome) | 5 秒内浏览器从 1 个变成 0 个:Puppeteer 以 `pipe: true` 启动 Chrome,管道一关浏览器就退出 |
| E2 MCP 卡住 | 修复前:会话恢复逻辑结束了卡住的 MCP,浏览器随之关闭(我们自己的缺陷,已修复:launch 模式超时不杀 MCP) |
| E3 连接模式 | MCP 被杀后 Chrome 继续运行 → 方案 A 的依据 |

方案 B(两个浏览器)未采用;方案 C(永久 BLOCKED)不接受。
