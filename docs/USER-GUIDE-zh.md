# Agent Relay 使用指南(普通用户,RC15 Candidate 4)

Agent Relay 让 Muse 和 ChatGPT 在**你自己的 Chrome** 里互相传递消息。你照常使用浏览器、照常登录;只有你明确授权的那两个聊天会被 Agent Relay 读取或发送。

你**不需要**:创建单独的"干净 Chrome"、安装 MCP、知道标签页 ID、端口、Native Host 或调试协议,也不需要把密码、Cookie 或聊天链接告诉任何人。

## 1. 安装

1. 取得安装包和它的 `.sha256` 校验值,先核对:

   ```powershell
   (Get-FileHash ".\安装包.zip" -Algorithm SHA256).Hash
   ```
   和发布说明里的值不一致就停止。
2. 解压,双击 `install.bat`,按提示完成。默认安装在 `%USERPROFILE%\agent-relay-skill`。安装器会显示一次性审批 PIN,请自己保存,不要发给任何 AI。
3. 在 Chrome 打开 `chrome://extensions`,打开"开发者模式",点"加载已解压的扩展程序",选择安装目录里的 `transport\extension` 文件夹。确认 **Agent Relay Browser Adapter 1.0.4** 已启用。
4. 把扩展图标固定到工具栏(拼图图标 → 图钉),方便下一步使用。

## 2. 自己登录

用你平常的方式打开并登录 ChatGPT 和 Muse。Agent Relay 不会替你登录,也不会读取登录信息。

## 3. 指定参加协作的聊天并授权

1. 在 ChatGPT 打开**要参加协作的那个聊天**(最好是一个已有的聊天,地址里有聊天编号)。
2. 点击工具栏上的 Agent Relay 图标,弹窗里会显示"当前标签页:ChatGPT 聊天,可授权"。
3. 点"**授权当前聊天**"。弹窗显示"已授权。授权不会自动发送任何消息。"
4. 在 Muse 打开要参加协作的聊天,同样点图标 → "授权当前聊天"。

弹窗里能看到 ChatGPT、Muse 各自是否已授权,以及协作状态。其他的 ChatGPT 或 Muse 聊天、其他网站,Agent Relay 都不会读取。

## 4. 开始协作

授权只是允许,不会自己发送。开始协作仍用原来的入口:让有本机工具权限的 Muse 会话(或操作员)启动 Agent Relay 讨论,例如:

```powershell
$root = Join-Path $env:USERPROFILE 'agent-relay-skill'
py -3 "$root\orchestrator\run.py" --skill-root "$root" create --topic "讨论主题" --mode discussion
```

之后按协调器给出的下一步指令推进。Agent Relay 只会转交它自己发出的消息所得到的新回复;聊天里原有的历史不会被转交。

**协作期间请不要在已授权的聊天里自己手工发消息**,否则可能分不清回复是回答谁的。

## 5. 暂停、停止、撤销

在弹窗里:

- **暂停协作**:之后不再发送、不再读取,直到你点"继续协作"。
- **撤销当前聊天授权**:在已授权的聊天页面点击,该聊天立即停止被读取和发送。
- **停止协作(撤销全部授权)**:ChatGPT 和 Muse 的授权全部撤销。

协调器自己的暂停仍可用:`run.py pause --project-id <项目ID>`。

下面这些情况授权会自动结束,需要你重新授权:切换到别的聊天、关闭标签页、刷新页面、离开 ChatGPT/Muse 网站、重启浏览器、重新加载扩展、超过 12 小时。授权结束后 Agent Relay 不会自己换到别的聊天。

## 6. 遇到真人验证(例如 Cloudflare)

页面要求你证明自己是真人时,**请你自己在页面上完成**。Agent Relay 不会、也不允许自动点击验证码或绕过验证。完成之前,协作会停在原地;如果页面因此刷新了,请重新授权该聊天。

## 7. 出现 UNCERTAIN 怎么办

"UNCERTAIN"表示无法确认一条消息是否真的发出去了(例如你在发送的一瞬间撤销了授权)。Agent Relay 会停下,**绝不自动重发**。请看一下聊天里是否已经有这条消息,再按协调器提示对账:`run.py reconcile --project-id <项目ID>`。

## 8. 退出、卸载、回退

- **退出**:在弹窗点"停止协作(撤销全部授权)",或直接关闭浏览器。
- **卸载**:运行安装目录里的 `uninstall.bat`(可选择保留讨论记录),然后在 `chrome://extensions` 移除扩展。
- **回退到旧版本**:先卸载本版本,再按旧版本的说明安装。旧版本没有授权弹窗,会自动选择唯一的聊天标签页,不建议在日常浏览器里使用。

## 9. 隐私说明

- 未授权的页面里,Agent Relay 不观察、不读取、不计算哈希、不缓存、不转发任何聊天内容。
- 授权信息只保存在浏览器内存中,浏览器关闭即消失;聊天地址不写日志、不上传。
- 扩展只申请 `nativeMessaging`、`tabs`、`storage` 三个权限,只作用于 chatgpt.com 和 muse.ai。

高级诊断(MCP、受控测试浏览器等)见 `experimental/` 下的开发者文档,普通使用不需要。
