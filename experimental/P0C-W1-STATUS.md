# P0-C:W1 核心回归失败 — 状态

结论:**根因未定位,等待实际日志**。本次不猜测,不改测试,不扩大跳过范围。

## 已核实

- 仓库、Issue、Codex 提交里都没有 W1 失败的日志、测试名或退出码。Codex 提交 `f65244d` 只记录了首轮验收在基线 `6fb9e7b` 因 `evidence_leak` 于 W0 中止。
- 同一命令在云端 Linux 的 `486e0cf` 上复跑:`w_harness.py w1 --dist` 结果 PASS(源码 376 项与发行目录 376 项均零失败;发行目录跳过 8 项)。CI 的 Windows 作业(core 批次 1–4、干净发行目录)在 `1d0ae0d` 也全部通过。所以失败只出现在 Codex 的机器上,原因可能在环境(Python 版本、代码页、路径、权限、并存安装),目前没有证据。
- 旧版 `cmd_w1` 只把退出码和计数写进 `result.json`,失败的测试名和输出都丢了。这就是为什么现在拿不到日志。

## 本次改动(分支 `kiro/fix-devtools-session`,只改验收工具)

- `w_harness.py w1`:失败测试编号写进 `result.json`(`core_failing_tests`、`dist_failing_tests`,只有编号,没有断言文字);完整输出另存为 `w1-core-output.txt`、`w1-dist-output.txt`。
- 新增测试 `W1EvidenceTests`。
- 任务书 W1 增加取证与单项复现命令(见 TASKBOOK "W1")。

## 需要 Codex 提供

1. 旧 W1 的 `result.json`,以及 `$Root\repo\tests\test-output-rc4.txt` 与 `$Root\dist-<日期>\tests\test-output-rc4.txt`(`run_tests.py` 自己写的原始日志,如果还在)。
2. 或在新检出上重跑 `w_harness.py --root $Root w1 --dist`,交回 `W1\result.json`、`w1-core-output.txt`、`w1-dist-output.txt`。
3. 对每个失败测试分别在源码目录和发行目录运行 `py -3 -m unittest -v <编号>` 的输出,再附上 W0 的 `result.json`(Python 版本、代码页)。

拿到日志后才定位与修复;修复属于候选 2 的包内内容时并入统一构建。
