# P0-C:W1 核心回归失败 — 已定位并修复(候选 2)

修复分支 `kiro/fix-w1-env-isolation`(`e681382` 回归测试 → `b4a1643` CI 复现作业 → `1c47080` 修复),已合入 `kiro/rc15-candidate-2`。

## 输入

Codex 的缺陷任务 `RC15-W1-Kiro-缺陷任务.md`,由用户提供到本会话,原件保存在用户电脑上。它的内容:
- 环境:验收工具提交 `d53bda3`,Windows 10.0.26300.0,Python 3.12.10,Git for Windows 2.55.0。
- 源码运行:366 项,1 失败,2 错误。
- 干净发行目录运行:374 项,1 失败,1 错误,8 跳过。
- 失败的都是 `test_build_dist` 的用例,Git 报 `missing config value GIT_CONFIG_VALUE_0`。

## 分类

| 类别 | 结论 | 依据 |
|---|---|---|
| Windows 本机环境问题 | **否**(环境只是触发条件) | 验收环境带有值为空的 Git 命令行配置(`GIT_CONFIG_COUNT/KEY_0/VALUE_0=""`),这是合法配置,不需要改。没有那个测试时,Git 能正常读到它(Codex 的最小复现:第一次探测退出 0) |
| 验收工具问题 | **否** | `w_harness.py w1` 只是运行套件。旧版丢弃了失败测试名,这一点已在 P0-C 第一步补上取证(`269d2ea`) |
| 发行包构建问题 | **否** | `tests/build_dist.py` 的 `_git` 与 `release_paths` 是正确的,只是收到了被前一个测试破坏的环境 |
| 核心功能缺陷 | **否** | 产品代码没有修改进程环境:`e2e_runner.RealOps.run` 给子进程传的是自己构造的 `env=dict(os.environ, PYTHONIOENCODING="utf-8")` |
| **实际原因** | **包内测试套件的测试隔离缺陷** | 见下 |

## 根因

`tests/test_e2e_runner.py` 的 `test_real_ops_captures_non_ascii_stage_output` 用 `patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"})` 模拟 cp1252 控制台。`patch.dict` 退出时会 `clear()` 整个 `os.environ` 再逐个加回去。在 Windows 上,值为空的变量没有回到进程环境,而 `GIT_CONFIG_COUNT` 和 `GIT_CONFIG_KEY_0` 回去了。于是同一进程里之后的所有 `git` 子进程都报配置不完整。

CI 一直没发现,原因有两个:
- 按批次分开的作业把 `test_e2e_runner`(批次 3)和 `test_build_dist`(批次 4)放在不同进程里运行;
- 单进程运行整个套件的 `dist` 作业,其 runner 环境里没有值为空的 Git 配置。

W1 的情况是"整个套件在一个进程里运行,并且环境里有这种配置",两个条件同时满足。

## 真实 Windows 证据(GitHub Actions `windows-latest`,CPython 3.12.10)

新增 CI 作业 "core single process, empty-valued Git config":`--suite core` 在一个进程里运行,并设置 `GIT_CONFIG_VALUE_0=""`。

| 提交 | 作业结果 | 内容 |
|---|---|---|
| `b4a1643`(未修复,运行 47049197688) | **失败**:370 项,3 失败,2 错误 | 与 Codex 报告相同的 3 个 `test_build_dist` 用例,报错文字一致;另有新增的回归测试失败("git lost the empty-valued command-line config",退出码 128 不等于 0) |
| `1c47080`(已修复,运行 47049216659) | **通过**:378 项,0 失败,0 错误 | 全部 13 个作业成功 |

## 修复(只改测试,不改产品代码)

- 编码测试只设置并恢复 `PYTHONIOENCODING` 这一个键(`_env_key`)。cp1252 父进程环境和非 ASCII 输出断言保持不变;Git 安全配置不动。
- 新增 `tests/test_env_isolation.py`:
  - 在一个带"值为空的 Git 配置"的子进程里运行该测试用例,然后让 git 读取该配置:之前和之后都必须退出 0,`PYTHONIOENCODING` 必须恢复原值;
  - 静态检查:测试代码里不得出现 `patch.dict(os.environ`。
- CI 增加上述 Windows 单进程作业,今后能捕捉同类跨测试污染。
- 测试编号与日志的取证改进(P0-C 第一步)保留。

## 环境侧

不需要恢复操作。Codex 的环境不用改,修复后的套件在这种环境下通过。包内的 `tests/test_e2e_runner.py` 改了,所以修复进入候选 2。
