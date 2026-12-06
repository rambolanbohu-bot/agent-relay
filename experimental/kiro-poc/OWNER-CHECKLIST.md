# Kiro Web PoC:账户所有者一页清单(第五阶段,已授权范围内)

## 当前状态(收尾更新)

| 步骤 | 状态 |
|---|---|
| 创建私有仓库 `agent-relay-kiro-poc` | ✅ 已完成(所有者) |
| 安装 Kiro Agent 应用到该仓库 | ✅ 已完成(标签触发已被真实观察到) |
| 分支保护 | ⛔ **BLOCKED,不再尝试**:GitHub 免费套餐不支持私有仓库分支保护;不购买、不改公开 |
| 人工加标签测试(issue #5) | ⏳ 等所有者:在 issue #5 页面手工加 `kiro` 标签,再告诉执行者读状态 |
| Credits 读数 | ⏳ 等所有者(触发前的数字没有记录,只能从现在起记录前后) |
| 经审批链的适配器 PoC(阶段 2) | ⏳ 等所有者在本机输入 PIN;任务书 `PHASE2-APPROVAL-POC.md` |

以下是最初的清单(第 1–4 步已完成,保留作记录):

**授权范围(你已给出)**:一个独立、私有、一次性、非敏感的测试仓库 `agent-relay-kiro-poc`;其中的测试 Issue、`kiro` 标签、`/kiro` 评论、测试分支与 PR;查询状态与结果。**不扩大**:不碰正式 `agent-relay` 仓库、不购买或升级、不自动合并/发布/部署、不装 Kiro CLI。

## 为什么需要你亲自动手(已实测,不是推测)

执行者(Agent 会话)用的 GitHub 凭据是 `rambolanbohu-bot`。我实际尝试过:

```
POST /user/repos  {name: agent-relay-kiro-poc, private: true}   →  HTTP 403 "Github returned a client error."
```

这个会话**没有创建仓库的权限**,我没有尝试绕过。同样,Kiro Agent GitHub 应用的安装与授权只能由账户所有者完成。其余全部由执行者用命令完成。

## 你要做的事(共 7 步,约 10 分钟)

| # | 你做 | 备注 |
|---|---|---|
| 1 | 用 `rambolanbohu-bot` 账号(或你愿意放这个测试仓库的账号)在 GitHub 新建**私有**仓库 `agent-relay-kiro-poc`,勾选"Add a README",内容用 `poc-repo-template/README.md` | 不放任何真实内容 |
| 2 | 如果仓库不在 `rambolanbohu-bot` 名下:把 `rambolanbohu-bot` 加为 Collaborator(Write) | 执行者需要创建 Issue/评论、读 PR |
| 3 | Settings → Branches:给默认分支加保护(要求 Pull Request) | 验证 Kiro 不能直推 |
| 4 | 打开 app.kiro.dev → Settings → Integrations → Connect GitHub → 授权 Kiro Agent 应用 → **只勾选这一个仓库** | 若提示需要付费升级,**停止**并告诉我 |
| 5 | **关键:让发评论的账号被 Kiro 认识。** 文档说 `/kiro` 只对已在 Kiro 注册的 GitHub 用户有效。执行者发评论用的是 `rambolanbohu-bot`:如果你的 Kiro 订阅登记的是**另一个**GitHub 账号,`/kiro` 评论很可能无效 | 这本身就是 PoC 要验证的事;请告诉我 Kiro 里登记的是哪个 GitHub 账号 |
| 6 | 在 app.kiro.dev 记下当前 credits 数字,每个任务前后各读一次(截图也可以,但不要含账号信息) | P7 |
| 7 | 回复"仓库已建好 + Kiro 登记账号是 X + 当前 credits = N" | 我随后跑只读预检 |

## 我随后做的事(无需你再动手,除两处审批)

1. 只读预检:`py -3 experimental\kiro-poc\poc_preflight.py <owner>/agent-relay-kiro-poc`(只做 GET;仓库非私有、非 PoC 命名、已有 issue、无保护分支都会失败)。
2. 按 `POC-RUNBOOK.md` 逐项运行 P1–P7。每个任务提交**需要你在本地审批页输入安装 PIN 批准**(这是 Human Approval Gate,不能由我代替);如果你不在本机,该步骤我会写成待办,不会伪造审批。
3. 所有结果如实记录;任何一项失败就不生成 PoC 证据,Kiro 自动执行保持关闭。

## 不会发生的事

不在正式仓库触发任何任务;不使用真实数据;不读取或输出任何密钥;不合并 PR;不发布;不部署;不购买或升级。
