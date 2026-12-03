# P0-A:扩展 Native Host 无限重连修复

分支 `kiro/fix-extension-reconnect`(基于 `486e0cf`)。属于包内组件,进入候选 2。发布保持 **HOLD**。

## 缺陷(证据)

`connectHost()` 在 `chrome.runtime.connectNative()` 同步返回一个端口后,立即记录 "native host connected" 并把 `reconnects` 清零。Host 不存在或启动失败时,断开是之后异步发生的。所以计数永远停在 1,`MAX_RECONNECTS=5` 从不生效,扩展每秒重连一次。另外,计数只存在全局变量里,Service Worker 每次重启都会从 0 开始。

修复前,真实 Chrome 151 中旧 `background.js` 的表现(`results/p0a-reconnect-cloud-20261203.json` → `before_fix_background_js`):

- Host 未注册:40 秒内 48 次 "reconnect attempt 1 in 1000ms",从不熔断;最后 8 秒仍有 24 行重连日志。
- Host 启动即退出:40 秒内启动了 36 个 host 进程。

## 修复(只改连接部分,路由、发送、回执逻辑未动)

| 要求 | 实现 |
|---|---|
| 不在 `connectNative` 返回时清零 | 端口打开只记 `native host port opened; waiting for the host to speak`,阶段为 `connecting` |
| 可靠确认才重置 | 第一条形如 `{type: <string>}` 的 host 消息才把阶段改为 `connected` 并清零计数;格式错误的消息不算 |
| 保留 5 次上限与退避 | 仍为 1/2/4/8/16 秒,第 6 次失败后熔断(`giving up reconnecting … circuit open`) |
| Host 不可用时停止 | 熔断后不再有定时器,也不再尝试 |
| 反复断开 | 确认过的连接在 10 分钟内断开 5 次也熔断 |
| 重复定时器、过期回调、竞态 | 每个端口的回调先检查 `p === port`;同时只允许一个定时器;状态加载完成前不尝试连接;`onStartup` 与 `onInstalled` 同时到达只开一个端口 |
| 状态区分 | `idle`、`connecting`、`connected`、`backoff`、`open`,日志文字各不相同 |
| 授权恢复 | 只有浏览器生命周期事件能解除熔断:重新加载扩展(`onInstalled`)或重启浏览器(`onStartup`,`storage.session` 也会被清空)。网页和 content script 都不能 |
| Worker 重启不绕过上限 | 计数、熔断、断开记录存在 `chrome.storage.session`(新增 `storage` 权限,无安装提示)。读不到时按失败关闭:只允许本次 1 次尝试,不自动重试 |
| 账本、回执、防重复、UNCERTAIN | 未改。重连不发送任何东西;断线期间 content script 的信封被丢弃并记录日志,协调器按原机制判 UNCERTAIN 后对账。状态加载前到达的信封最多只转发一次 |

其他改动:
- `manifest.json`:版本改为 1.0.3,权限加 `storage`;`key` 不变,所以扩展 ID 不变。
- `make_test_extension.py`:e2e 信标的锚点改到新的 "port opened" 行。
- 精确的权限测试(`test_extension_syntax`、`test_relay_isolation`)已改为包含 `storage` 的完整集合,仍是精确匹配。

## 测试

- `tests/test_background_reconnect.py` + `background_reconnect_harness.js`(模拟,26 项)。覆盖未注册、启动失败、确认后反复断开、退避序列、确认后重置、未确认端口不重置、Worker 重启(熔断后、计数中途)、重新加载扩展恢复、浏览器重启恢复、重复生命周期事件、过期端口回调、重复断开回调、启动队列只转发一次、断线期间不补发、状态读失败按失败关闭。旧 `background.js` 在其中 19 项失败;9 个变异中有 9 个被发现(另有 2 项属于冗余防线,详见报告)。
- `tests/test_background_reconnect_real.py`(选择加入,Linux 上的真实 Chrome,约 3.5 分钟,5 项全部通过):

| 场景 | 结果 |
|---|---|
| Host 未注册 | 退避 1/2/4/8/16 秒,熔断 1 次,之后 8 秒内 0 行日志,`storage.session` 记录 `open:true, reconnects:5` |
| Host 启动即退出 | 共启动 6 次后熔断 |
| Host 发一条消息后退出(反复) | 5 次确认,5 次启动后熔断 |
| 正常 host | 启动 1 次,确认 1 次,无重连;扩展页发出的信封 host 恰好收到 1 次 |
| Worker 重启 | 熔断后强杀扩展渲染进程,Worker 消失;用一条消息唤醒后 Worker 重新运行,host 启动次数仍是 6,状态仍为 `open`;重启浏览器后只有一轮新的 6 次 |

在本云端无头自动化环境中,`chrome.runtime.reload()` 之后新 Worker 没有运行,所以"重新加载扩展"这条恢复路径只有模拟测试,没有真实 Chrome 证据。Windows 上需要由操作者在 `chrome://extensions` 里点重新加载来验证。

## 对验收的影响

- "native host connected" 现在只在 host 真正说过话之后出现。W4b 运行诊断前,先让一条命令走完整条链路:`py -3 "$Cand\transport\adapter.py" --skill-root $Cand health --site chatgpt`。
- 需要在 Windows 上重跑:W1、W4、W8(故障注入:断开与恢复)、W9、W10(发布隔离:权限变化)、W11、W12、W14,并做身份核对(扩展版本 1.0.3)。
