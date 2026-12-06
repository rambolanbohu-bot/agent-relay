# Agent Relay RC15 候选测试包 — 傻瓜式操作指南

> ⚠️ **这是候选测试包,不是正式版。** 状态:HOLD(暂缓发布)。只给测试人员在**测试账号**上验证用。
> ✅ 不会覆盖你已有的 RC14 安装和数据。✅ 新增的"执行器"默认关闭。✅ 本包不读取你的聊天内容、密码或登录凭据。

## 先看这三条

1. **只用测试账号**(一次性的 ChatGPT / Muse 账号)。不要用日常账号。
2. **用独立的 Chrome 配置**(下面第 4 步教你建),不要用你平时的 Chrome 配置。
3. 出问题就**停下**,按第 8 节处理。看到 `UNCERTAIN`(状态不明)时**不要重发**。

## 你需要准备

Windows、Google Chrome、Python 3、Node.js(只有做"诊断"时才需要)。在 PowerShell 里检查:

```powershell
py -3 --version
```

## 第 1 步:核对安装包没被改动

拿到 `rc15-candidate-*.zip` 和同名 `.sha256` 文件(发给你的人会同时告诉你正确的 SHA-256)。在 ZIP 所在文件夹打开 PowerShell:

```powershell
(Get-FileHash .\rc15-candidate-*.zip -Algorithm SHA256).Hash
```

得到的 64 位字符必须和 `.sha256` 文件里的**完全一样**。**不一样就停止,不要安装。**

## 第 2 步:解压

把 ZIP 解压到一个**新文件夹**,例如 `C:\Users\你的名字\rc15-candidate-src`。**不要**解压到你的 RC14 文件夹里。

## 第 3 步:安装(和 RC14 并存,不覆盖)

在解压出来的文件夹里打开 PowerShell,**一行一行**运行:

```powershell
$dest = "$env:USERPROFILE\agent-relay-rc15-candidate"
py -3 install.py --dest $dest --host-name com.agentrelay.host.rc15
```

- 屏幕会显示一次性的 **安装 PIN(6 位数字)**。**立刻抄在纸上或密码管理器里。只显示一次。**
- 安装器如果发现目标文件夹已经存在,会**拒绝**并告诉你,不会覆盖任何东西。
- 如果你的 PowerShell 显示乱码,没关系,PIN 仍然会显示(这是 RC15 修好的一个问题)。

然后生成"候选专用扩展"(让它连到候选专用的连接名,不碰 RC14):

```powershell
py -3 windows_e2e_test\make_test_extension.py --source "$dest\transport\extension" --dest "$env:USERPROFILE\agent-relay-rc15-candidate-ext" --host-name com.agentrelay.host.rc15
```

看到 JSON 报告、没有 `error` 就成功。

## 第 4 步:建一个独立的测试用 Chrome 配置,并加载扩展

```powershell
mkdir "$env:USERPROFILE\agent-relay-rc15-profile"
& "C:\Program Files\Google\Chrome\Application\chrome.exe" --user-data-dir="$env:USERPROFILE\agent-relay-rc15-profile"
```

这会打开一个**全新的、干净的** Chrome 窗口(里面没有你平时的任何东西)。在这个窗口里:

1. 地址栏输入 `chrome://extensions`,右上角打开"**开发者模式**"。
2. 点"**加载已解压的扩展程序**",选 `C:\Users\你的名字\agent-relay-rc15-candidate-ext` 这个文件夹。
3. 打开 chatgpt.com 和 muse.ai,**用测试账号登录**。每个网站**只开一个标签页**。

> 为什么要独立配置:RC14 的扩展和候选扩展的 ID 相同,同一个 Chrome 里不能同时加载两个。独立配置还能保证你的日常浏览器不受影响。

## 第 5 步:检查连接(只读,不发任何消息)

```powershell
$root = "$env:USERPROFILE\agent-relay-rc15-candidate"
py -3 "$root\transport\adapter.py" --skill-root "$root" health --site chatgpt
py -3 "$root\transport\adapter.py" --skill-root "$root" health --site muse
```

两个都应该显示 `ok=true`。如果显示 `streaming=true`,说明 AI 还在回答,等它结束再查。

## 第 6 步:日常使用

和 RC14 完全一样,按 `docs\START-HERE-中文.md` 的"讨论流程"操作(创建项目、推进轮次)。常用命令:

```powershell
py -3 "$root\orchestrator\run.py" --skill-root "$root" status      # 看进度
py -3 "$root\orchestrator\run.py" --skill-root "$root" pause --project-id <编号> --reason "先停一下"
py -3 "$root\orchestrator\run.py" --skill-root "$root" resume --project-id <编号>
```

**RC15 新增的"执行器"功能默认关闭,请不要打开**(除非有人专门通知你做 Kiro 测试)。看一眼状态:

```powershell
py -3 "$root\orchestrator\run.py" --skill-root "$root" executors
```

应该显示 `"executors_enabled": false`。

## 第 7 步:升级、回滚、卸载

- **升级到下一个候选包**:重复第 1–3 步,但把 `$dest` 改成**新的文件夹名**(例如 `...candidate-2`)、`--host-name` 改成 `com.agentrelay.host.rc15b`。不要往旧文件夹里覆盖。
- **回滚**:直接**卸载**候选(下面),你的 RC14 一直没动过,继续用即可。
- **卸载候选**:

```powershell
py -3 "$root\uninstall.py" --dest $root
```

它只删除这次安装记录的东西(安装清单里的),并且只在注册表项仍指向本次安装时才删除。想保留讨论记录就加 `--keep-state`。然后关闭测试 Chrome 窗口,删除 `agent-relay-rc15-profile` 和 `agent-relay-rc15-candidate-ext` 两个文件夹。

## 第 8 步:出问题怎么办

| 你看到 | 意思 | 怎么办 |
|---|---|---|
| 目标已存在 | 安装器保护你的旧文件 | 换一个新文件夹名,不要删旧的 |
| `ambiguous_site_tabs_explicit_binding_required` | 同一网站开了多个标签页 | 关掉多余的,每个网站只留一个 |
| `native_host_not_connected` | 扩展没连上 | 确认扩展已启用、刷新网页、确认第 3 步的连接名一致 |
| `UNCERTAIN` | 不知道消息有没有发出去 | **不要重发。** 先暂停,看 ChatGPT/Muse 页面里有没有这条,再告诉负责人 |
| PowerShell 里中文变问号 | 控制台代码页问题 | 不影响使用,PIN 数字一定会显示 |
| 找不到 PIN | PIN 只显示一次 | 卸载后重新安装 |

## 隐私说明

这个包**不会**读取你的聊天内容、账号密码或 Cookie。它只在你自己的电脑上记录消息的编号、哈希值和状态。不要把 PIN、日志、测试证据文件发给不相关的人。
