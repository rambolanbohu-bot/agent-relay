# 统一候选安装包(candidate 2)构建方案 — 只是方案,现在不打包

**现状**:`candidate/rc15/rc15-candidate-b156d5b.zip`(SHA-256 `6a1860ba…8280`)保持原样、可追溯,Codex 正在用它验收。候选 2 **不会**覆盖它。冻结期内不重新打包。

## 为什么需要候选 2

自 `b156d5b` 以来分支顶端有这些与包内容相关的变化:
1. `executors/kiro_github.py`:无证据不报 `RUNNING`;新增读 issue 评论的白名单请求(含 4 项新测试)。
2. `tests/fake_gh.py`、`tests/test_executors.py`、`tests/test_executor_supervision.py`:随上一条的测试,以及一个 `expectedFailure` 已知缺陷测试。
3. `docs/KIRO-WEB-INTEGRATION-SPEC.md`:新规范。
4. Codex 提交里**包内**的变化(`experimental/` 不在包里,所以 `w_harness`、任务书的修改不影响 ZIP)——需要在构建前逐个确认它们是否碰到 `tests/` 或其他包内路径。
5. 之后 Codex 的真机缺陷报告引出的修复。

## 触发条件(全部满足才构建)

| 条件 | 说明 |
|---|---|
| A. Codex 的 W1–W14 报告回来 | 真实缺陷已分类:阻断 / 可延后 / 非缺陷 |
| B. 所有阻断缺陷已修且有回归测试 | 每个修复提交带测试;核心套件在 Linux 与 Windows CI 全绿 |
| C. 所有者决定是否修"预检失败变 UNCERTAIN"缺陷(规范 5.1) | 修或明确接受,二选一并写进说明 |
| D. 决定候选 2 是否包含执行器验收 | 如果 Kiro 阶段 2 PoC 要用包,则必须是候选 2 |
| E. 版本与分支状态确认 | 不与 Codex 并行改同一文件;先 `git fetch`、只读检查,再动手 |

## 构建步骤(照做即可,工具已就绪)

```powershell
git fetch origin; git checkout kiro/rc15-devtools-executor; git pull --ff-only           # 不覆盖 Codex 的提交
git rev-parse HEAD                                                                         # 记为 NEW_SRC
git diff --stat 1d84bba2c0e34b10881313630ee4bcf9fecf4386 NEW_SRC -- executors orchestrator approvals transport install.py uninstall.py install.bat uninstall.bat protocol windows_e2e_test
# ↑ 与候选 1 不同:这里允许有输出,但每一行都必须能对应到 A/B/C 里批准的修复,逐项写进 BUILD-INFO 的 changes_since_candidate_1
py -3 tests\build_dist.py --tree NEW_SRC --out build\cand2-dist --verify --zip candidate\rc15\rc15-candidate-2-<NEW_SRC前7位>.zip
py -3 tests\check_package.py --dir build\cand2-dist --zip candidate\rc15\rc15-candidate-2-<...>.zip
# 再构建一次同样的 zip 到临时位置,哈希必须相同(确定性)
```
然后写 `candidate/rc15/BUILD-INFO-2.json`、`FILE-LIST-2.txt`、`.sha256`(格式同候选 1;`status` 仍是"CANDIDATE – HOLD – NOT A RELEASE"),运行 `make_handoff.py` 的变体(见下)。

## 可追溯与回退

- **保留候选 1 全部文件**,名字带提交号,不删除、不重命名。`BUILD-INFO-2.json` 里写 `supersedes: <候选 1 的 zip_sha256>` 与一份与候选 1 的逐文件差异(`FILE-LIST` 对比)。
- 任务书(`CODEX-HANDOFF.md`)目前绑定候选 1。候选 2 要么生成 `CODEX-HANDOFF-2.md`,要么给 `make_handoff.py` 加 `--info` 参数(**构建时才做,现在不改**)。W1–W14 的结果是对候选 1 的结论,**不能**自动继承到候选 2;候选 2 至少重跑受修复影响的任务(W1、W10,以及修复所涉及的任务)并写明范围。
- 回退:候选 2 有问题就继续使用候选 1;两者安装目录与连接名不同(`.rc15`、`.rc15b`),可并存。

## 不做的事

不在冻结期构建;不改 `main`;不合并、不发布、不部署;不重新生成或伪造 RC14 历史发行证据;不把候选 2 描述为发布版。

## 待决定:扩展重连上限不生效(W3 排查中发现,未修改)

`transport/extension/background.js` 的 `connectHost()` 在 `connectNative()` 同步返回后就把 `reconnects` 置 0,断开却是异步的,所以 `MAX_RECONNECTS=5` 不会生效。Native Host 不可用时,扩展每约 1 秒重连一次,不会停止(云端实测 124 次,见 `rc15-devtools/results/w3-lifecycle-cloud-20261203.json`)。这属于包内组件,需要单独批准后才能修改;修改后候选 2 必须重跑 W4、W8、W12。W3 诊断修复(`rc15-devtools/*`、`windows-handoff/*`)不在包内,不需要重新打包。
