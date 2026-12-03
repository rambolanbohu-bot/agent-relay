# Kiro Web PoC:账户所有者一页清单

**在你完成并回复下面第 0 步之前,不会创建任何仓库、不会安装任何 GitHub App、不会提交任何远程任务。**

## 0. 授权(回复这段话即可)

> 我授权:创建一个一次性私有仓库 `<owner>/agent-relay-poc-<日期>`,只在该仓库安装 Kiro Agent GitHub 应用,并在其中运行 Kiro Web 任务(只创建 `HELLO-KIRO.md`)。不购买、不升级套餐。完成后删除该仓库。

## 1. 最少人工步骤(约 10 分钟)

| # | 你做 | 说明 |
|---|---|---|
| 1 | GitHub 新建**私有**仓库 `agent-relay-poc-<日期>`,上传 `experimental/kiro-poc/poc-repo-template/README.md` | 不放任何真实内容 |
| 2 | Settings → Branches:给默认分支加保护(要求 Pull Request) | 验证 Kiro 不能直推 |
| 3 | 打开 app.kiro.dev → Settings → Integrations → Connect GitHub → 授权 Kiro Agent 应用 → **只勾选这一个仓库** | 若提示需要付费升级,**停止**并告诉我,不要购买 |
| 4 | 在 app.kiro.dev 记下当前 credits 数字 | 只记数字 |
| 5 | 告诉我仓库名 | 其余由命令完成 |
| 6 | 任务 1(manual)创建后,到该 issue 页面手工加标签 `kiro` | 检查 1 |
| 7 | 每个任务结束后读一次 credits,告诉我差值 | 检查 11 |
| 8 | 结束:删除该仓库,在 Kiro Integrations 里移除授权 | 清理 |

## 2. 我(执行者)做的事

按 `POC-RUNBOOK.md` 第 B、C 节运行 11 项检查,所有提交都走本地审批页(你输入安装 PIN 批准,每个任务一次)。
**如果任何一步失败,PoC 证据不会生成,Kiro 自动执行保持关闭。** 我会如实报告,不会反复重试到通过。

## 3. 不会发生的事

不在 `rambolanbohu-bot/agent-relay` 上测试;不创建公开仓库;不合并、不发布、不部署;不读取你的其他仓库(应用只授权给 PoC 仓库)。
