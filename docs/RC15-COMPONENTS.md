# RC15 候选包:组件分类

| 类别 | 内容 | 在候选安装包里? | 默认状态 |
|---|---|---|---|
| **核心(RC14 v6,保留全部功能)** | `transport/`(扩展、Native Host、适配器)、`orchestrator/`(协调器、状态机、账本)、`approvals/`(人工审批门)、`protocol/`、`install.py`/`uninstall.py` 及 BAT、`docs/` 中的 RC14 文档 | 是 | 启用 |
| **核心加固(RC15)** | Windows 控制台代码页修复(安装器、卸载器、审批页);`.gitattributes` 换行固定 | 是 | 启用 |
| **可选:通用执行器** | `executors/`、`orchestrator/executor_dispatch.py` 及 `run.py` 的 `executor*` 命令;Kiro Web + GitHub 后端 | 是 | **禁用**(无配置文件即禁用;未通过真实 PoC 前只允许一次性私有仓库,正式仓库被拒绝) |
| **可选实验:Chrome DevTools MCP 诊断** | `experimental/rc15-devtools/`(只读诊断,证据 `authority:none`) | **否**(仅在源码仓库) | 不随包分发;需要时从仓库运行 |
| **实验:验收工具** | `experimental/windows-handoff/`(W1–W13 任务书与脚本)、`experimental/kiro-poc/`(PoC 记录器与指南) | **否** | 仅验收人员使用 |
| **测试工具** | `tests/`(含 `build_dist.py`、`check_package.py`、`release_gate.py`、各 harness)、`windows_e2e_test/` | 是 | 不影响运行;验收时使用 |

为什么实验组件不在包里:发布检查会把 `experimental/` 当作错误拒绝(`check_package` 的卫生检查),这是有意的,防止开发工具进入发行物。
验收人员需要同时有:候选 ZIP(用来安装)和源码仓库的指定提交(用来运行诊断与验收脚本)。
