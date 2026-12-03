# RC15 Candidate 2:统一构建方案与冲突检查结果(待批准,尚未构建)

状态:**只有方案,没有合并,没有打包。** 发布保持 **HOLD**。`main` 未改动。

## 1. 保留不动的东西

- 候选 1:`candidate/rc15/rc15-candidate-b156d5b.zip`,SHA-256 `6a1860bad80c42a54740f3a18d165d51faf02e1f641e823177e80a5587338280`(2026-12-03 复核,与 `.sha256` 文件一致)。连同 `BUILD-INFO.json`、`FILE-LIST.txt` 一起原样保留,不改名、不删除。
- Codex 的有效证据:`$Root\evidence\` 下候选 1 的全部结果(W0 PASS;W3 FAIL 及其证据文件;隐私复扫无命中),原样保留并标记为"候选 1"。候选 2 的结果另写新日期目录,两者不混用。
- 基线 `kiro/rc15-devtools-executor` = `486e0cf`,Codex 的提交(`f65244d`、`d53bda3`)都在其中。2026-12-03 `git fetch` 之后,Codex 没有新的提交。

## 2. 进入候选 2 的独立修复分支

| 分支 | 提交 | 内容 | 是否在包内 |
|---|---|---|---|
| `kiro/fix-devtools-session` | `1d0ae0d`、`269d2ea` | W3:MCP 会话生命周期(有界等待、标题页解析、启动错误分类、持久会话);P0-C:W1 保留失败测试名与日志 | 否(全在 `experimental/`) |
| `kiro/fix-extension-reconnect` | `67b79e9` | P0-A:扩展的 Native Host 重连有上限且需要确认;熔断状态跨 Worker 重启保存;扩展 1.0.3,新增 `storage` 权限 | **是** |
| `kiro/fix-w1-env-isolation` | `e681382`、`b4a1643`、`1c47080` | W1:测试隔离缺陷修复,回归测试,Windows 单进程 CI 作业 | **是**(`tests/`) |
| `kiro/fix-executor-p0` | `96bae59`、`48cd66c` | P0-B:确定未发送的任务记为 FAILED;不明结果保持 UNCERTAIN;经审批的操作员释放路径;第 12 项 PoC 检查(分支保护)与正式提交前的实时复检 | **是** |

## 3. 冲突检查(一次性的分离工作树,检查完即删除,不推送)

- 按 devtools → extension → executor 的顺序把三个分支合并到 `486e0cf`:**三次都没有冲突**。
- 被多个分支修改的文件只有一个:`tests/run_tests.py`(P0-A 改 batch 3,P0-B 改 batch 4,自动合并)。
- 合并后的结果:
  - 核心套件 421 项,0 失败,0 错误,跳过 5 项(真实 Chrome 的选择加入测试)。
  - 实验套件:rc15-devtools 122、windows-handoff 50、kiro-poc 23 全部通过。
  - RC14 遗留模块 2 项通过。
- 试构建(`build_dist --verify --zip`,只做试验,文件放在仓库外):
  - 128 个文件。在构建目录里运行核心套件 421 项,0 失败;跳过 13 项,其中 8 项需要 `.git`,5 项是真实 Chrome 的选择加入测试。
  - `check_package` 通过。
  - 两次构建得到相同的 ZIP SHA-256 `7a66c6dabaaef37496e7c679f01c71c0a1d2a38d0d81528778db35ec5e3098d6`。这只是试验值:正式构建要先改 `tests/check_package.py`(见第 5 节),哈希会变。

语义上的衔接点(不是文本冲突,但统一分支里必须处理):

1. **W4b 步骤**:P0-A 之后,只有 host 真正发过消息,扩展才记录 "native host connected"。所以候选 2 的任务书 W4b,要在 `w4 native_host_connected` 之前先运行一次 `adapter.py --skill-root $Cand health --site chatgpt`。
2. **身份核对**:扩展版本变为 1.0.3,权限多一个 `storage`。`ident` 与 W10(发布隔离)的期望值要更新。
3. **`CandidateIntegrityTests`**(windows-handoff)固定检查候选 1 的 ZIP。为候选 2 增加同样的一组检查,候选 1 那组保留不动。
4. **`make_handoff.py --info`**:生成 `CODEX-HANDOFF-2.md`,绑定 `BUILD-INFO-2.json`;原 `CODEX-HANDOFF.md` 保留给候选 1。

## 4. 候选 2 相对候选 1 的完整包内变更(试构建 ZIP 与候选 1 ZIP 的逐文件对比)

新增(8):`docs/KIRO-WEB-INTEGRATION-SPEC.md`、`executors/protection.py`、`tests/background_reconnect_harness.js`、`tests/background_reconnect_real.mjs`、`tests/test_background_reconnect.py`、`tests/test_background_reconnect_real.py`、`tests/test_branch_protection.py`、`tests/test_executor_recovery.py`。

修改(19):`MANIFEST.json`(构建时生成)、`executors/approval_bridge.py`、`executors/executor_base.py`、`executors/kiro_github.py`、`executors/policy.py`、`orchestrator/executor_dispatch.py`、`orchestrator/file_log.py`、`orchestrator/run.py`、`tests/fake_gh.py`、`tests/run_tests.py`、`tests/test_executor_dispatch.py`、`tests/test_executor_supervision.py`、`tests/test_executors.py`、`tests/test_extension_syntax.py`、`transport/README.md`、`transport/extension/README.md`、`transport/extension/background.js`、`transport/extension/manifest.json`、`windows_e2e_test/make_test_extension.py`。

删除:无。

说明:`kiro_github.py`、`test_executor_supervision.py`、`test_executors.py` 中有一部分是候选 1 之后、本轮之前就已存在的改动(RUNNING 必须有证据;读取 issue 评论),一并进入候选 2。`orchestrator/file_log.py` 只增加了 `send_intent(extra=...)`,RC14 的发送事务规则没有变化。

## 5. 统一候选分支的构建步骤(批准后执行)

1. `git fetch`;确认 Codex 没有新提交,有就先只读检查。
2. 从 `486e0cf` 新建 `kiro/rc15-candidate-2`,依次 `git merge --no-ff` 三个修复分支(普通合并提交,不改写历史,不强推)。
3. 只在候选分支上做第 3 节的衔接改动:
   - TASKBOOK 的 W4b 增加健康检查;
   - `ident` 与 W10 的扩展版本和权限期望;
   - 候选 2 的 `CandidateIntegrityTests`;
   - `check_package.REQUIRED_FILES` 加入 `executors/protection.py` 与第 4 节的新测试;
   - `make_handoff.py --info`。
4. 核心套件与实验套件全绿;推送;Linux 和 Windows CI 12 个作业全部成功。
5. `build_dist --tree <HEAD> --verify --zip candidate/rc15/rc15-candidate-2-<HEAD 前 7 位>.zip`;再构建一次,哈希必须相同;`check_package --dir --zip`。
6. 写 `rc15-candidate-2-<sha7>.zip.sha256`、`FILE-LIST-2.txt`(以及与候选 1 的差异)、`BUILD-INFO-2.json`(`supersedes` 填候选 1 的 SHA-256,`status` 填 "CANDIDATE – HOLD – NOT A RELEASE")、`CODEX-HANDOFF-2.md`。`MANIFEST.json` 由构建从包内容生成。
7. 安装目录与连接名和候选 1 分开(`.rc15b`),两者可以并存;回退就是继续用候选 1。

## 6. Windows 验收:哪些要重跑

**更正(2026-12-03)**:Candidate 1 的真机历史状态是:W0、W2、W3、W10、W13 **PASS**;W1 **FAIL**(根因与修复见 `experimental/P0C-W1-STATUS.md`);其余未完成。本文件前一版写成"只有 W0 通过",那是错误的。

这些历史结果**不能**作为 Candidate 2 的验收结果:包内代码(扩展、执行器、测试)已经变化。可以复用的是环境配置(验收根目录、专用 Chrome 配置、测试账号、固定的 MCP 安装)、测试方法和基线证据。

| 任务 | Candidate 1 | Candidate 2 | 原因 |
|---|---|---|---|
| W0 | PASS | 重跑 | 新提交、新 ZIP |
| W1 | FAIL | 重跑 | 测试隔离缺陷已修复;源码和发行目录都必须零失败 |
| W2 | PASS | 重跑 | 诊断启动参数与有界等待变化;新增受控浏览器冒烟 `browser-smoke` |
| W3 | PASS | 重跑 | 扩展版本 1.0.3;受控浏览器 + 连接模式持久会话 |
| W4 | 未完成 | 执行 | 重连与熔断语义变化;增加 C2-1 至 C2-5 与 `w4-gate` |
| W5–W8 | 未完成 | 执行 | W8 增加 Native Host 断开(h);W8e 改为重启受控浏览器 |
| W9 | 未完成 | 执行 | 方案 A:受控浏览器 + MCP 连接模式;十二步流程,只由 `w9-gate` 判定 |
| W10 | PASS | 重跑 | 权限多了 `storage`,版本 1.0.3 |
| W11、W12、W14 | 未完成 | 执行 | 真实双向接力;两小时诊断;两小时真实自动协作 |
| W13 | PASS | 重跑 | 用的是新的安装包 |

## 7. 仍未完成的发布门

- Windows W0–W14 在候选 2 上全部 PASS(Codex 真机)。
- P0-C:等 Codex 的实际 W1 日志;定位后若修复涉及包内文件,需要再做一次候选构建。
- Kiro 正式 PoC:12 项检查。第 12 项分支保护实测 `BLOCKED`(免费套餐),所以 `poc_verified=false`,正式执行器默认禁用。
- 在 Windows 上用 `chrome://extensions` 重新加载扩展,验证 P0-A 的恢复路径(云端无头环境中无法验证)。
- 后续维护项(产品冻结期间不修,不重建 Candidate 2):`install.py`/`uninstall.py` 的 `--help` 因 `%USERPROFILE%` 格式符崩溃(RC15-STATUS D15)。
- 最终发布决定:**HOLD**。
