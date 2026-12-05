# RC15 Candidate 8 — pre-build review (project-wide recovery gate)

Status: **HOLD. No ZIP built.** Branch `kiro/rc15-candidate-8` (from `11d182d`). Candidates 1–7 unchanged (Candidate 7 ZIP `c2c73a5b…0690` verified). No change to `main`, no merge, release or deployment, no real customer browser operation.

**Source commit for review: `51f6dca53aeab6b7e37acd2659a4439f2c9647f4`.** Both reviewers should review this commit. Later commits on the branch (this document) change only `experimental/`; `git diff 51f6dca HEAD -- executors orchestrator approvals transport install.py uninstall.py install.bat uninstall.bat protocol windows_e2e_test tests docs README.md SKILL.md LICENSE` is empty.

Complete package diff from the Candidate 7 build commit: `experimental/c8-review/source-diff-c7-build-to-c8.patch` (`git diff 29e7e78 51f6dca -- <package paths>`; 17 files, +960/−71). Product code: `orchestrator/file_log.py`, `orchestrator/run.py`, `transport/adapter.py`. Extension: version 1.0.7 → 1.0.8 only (manifest version and README); same ID, same permissions, no code change. Native Host (`native_host.py`, exe) unchanged.

## 1. Dynamic reproduction against frozen Candidate 7

`tests/test_recovery_gate.py` run with `RUN_SOURCE=<Candidate 7 ZIP extracted>` (the ZIP's own `run.py`, `adapter.py`, `file_log.py`; real Runner, Adapter, ledger and locks; synthetic host receipts; real process crashes with `os._exit` right after the durable record). Full output: `experimental/c8-review/c7-frozen-g-tests.txt`. Per test (from `experimental/c8-review/controls-and-mutations.txt`):

| Test | Candidate 7 result after a crash between consumption and message record |
|---|---|
| G01 | `advance --reply-file` on the same site: `sent` (bypass) |
| G02 | `advance --reply-file` on Muse: `sent` (bypass) |
| G03 | `advance` read on Muse: `next_round_needed`, a second consumption recorded (bypass) |
| G04, G05, G06 | `resume`: `resumed`; then sends go out (bypass) |
| G07 | a newer ChatGPT transaction exists: read returns `next_round_needed` (the older consumption is hidden) |
| G08 | two unresolved consumptions: `resume` succeeds |
| G10a | a reader consumes between `run.py`'s check and the next send: `sent` (no atomic check) |
| G11 | a recovery record with the right nonces but the wrong content clears the check: `resumed` |
| E01 | `Adapter.send` directly on the blocked project: `message_sent` |

Two further defects found while auditing, both reproduced on Candidate 7:

- **G10b, spurious permanent pause.** While one orchestrator is between the consumption record and the message record (normal, not crashed), a second `advance` of the same project sees the consumption as unrecorded, pauses the project and returns `manual_recovery_required`; the project stays PAUSED after the first one records the reply successfully.
- **S01, confirmed-send-before-message crash window (silent loss).** `advance --reply-file` crashes after `send_success` and before the "sent" message: the next `advance` reads and records the reply as turn 1. The delivered message is missing from the transcript and nothing reports it.

G09 and G14 also fail on Candidate 7, but only in their final step, which attempts a send or resume on the blocked project. G12, G13, L01 and E02 pass on Candidate 7.

## 2. The invariant and the gate

**Invariant:** a collaboration project (one with a `kind: project` record, made by `run.py create`) with an unresolved record does not send, read, advance or resume until the operator has recorded the missing message correctly. Unresolved records:

1. **final consumption without its received message:** an `adapter_op` `read_latest` record with `status: ok` and `detail: final:<send nonce>` of the project, on any site and for any transaction (not only the latest), without exactly one later received message with the same `project_id`, `read_nonce` = the consumption's nonce, `reply_to_nonce` = the send nonce, the same `origin`, and content whose SHA-256, recomputed from the stored text, equals that of the consumed content;
2. **confirmed send without its sent message (S01):** a `send_success` or `send_reconciled`/`sent` for a send of the project, without exactly one later sent message with the send's `message_id` or `send_nonce` and content whose recomputed hash equals the send's `content_sha256`.

**One authoritative function:** `file_log.recovery_blockers(records, project_id)` (wrapper `project_recovery_blockers(log_path, project_id)`, which reports an unreadable ledger as `ledger_integrity_unknown`). It returns content-free references (`kind`, `site`, `read_nonce`, `reply_to_nonce`, `message_id`, `send_nonce`, `ledger_seq`) and never modifies a record. A second matching record is reported as `duplicate_recovery_record`. Records of other projects never count. State comes only from the ledger, so it survives restarts (G06).

**Where it is enforced:**

| Point | Lock held | Effect when blocked |
|---|---|---|
| `run.py advance`, at the start, before reconcile, send, read and any status change | project lock | project set to PAUSED (once), `manual_recovery_required` printed, exit 1 |
| `run.py resume`, after reconcile (which may confirm a pending send) | project lock | same; resume refused |
| `Adapter.send`, before the Muse preflight and before anything is written | none | `error: manual_recovery_required`, `delivery: not_sent`, nothing dispatched |
| `Adapter.send`, inside the transaction lock, immediately before `send_intent` | tx lock | same; no `send_intent` |
| `Adapter.read_latest`, before the command is written | none | `manual_recovery_required`, no content, nothing dispatched |
| `Adapter.read_latest`, inside the transaction lock, before the consumption record | tx lock | same; nothing consumed |

`run.py` turns an adapter refusal into the same pause and output. The adapter leaves an unreadable ledger to its existing fail-closed handling (read: `ledger_integrity_unknown`, no content; send: the `send_intent` cannot be written, nothing dispatched), so K10/R10 keep their exact results; `run.py` refuses an unreadable ledger before doing anything.

Recovery is explicit and manual: the operator appends one correct message per reference with `file_log.py append`, then runs `resume`. No reply is replayed, nothing is resent, and the consumed `adapter_op` record (which holds the content) is left as it is.

## 3. Entry-point inventory

| Entry point | Can send, consume or advance? | Candidate 8 |
|---|---|---|
| `run.py advance --reply-file` (any site) | sends | gate at start (G01, G02, G05, G06) + adapter atomic check (G10a) |
| `run.py advance` (read, any site) | consumes, advances | gate at start (G03, G06, G07) + adapter atomic check |
| `run.py resume` | re-enables advance | gate after reconcile (G04, G05, G08, G11, G12) |
| `Adapter.send` / `adapter.py send --project-id` on a collaboration project | sends | early + atomic check (E01, G10a) |
| `Adapter.read_latest` / `adapter.py read_latest --project-id` on a collaboration project | consumes | early + atomic check (E01) |
| `Adapter.send` / `read_latest` without a project record (standalone diagnostics, e.g. W15 `P-W15`, executors' own ledgers, K tests) | yes | not gated, behaviour unchanged (E02, K01–K11) |
| `run.py record-send` (browser-task handoff completion) | records the outcome of a send already made; no dispatch | not gated (refusing would lose the outcome). Without `--content-file`, the confirmed send has no message and the gate then blocks the project |
| `run.py reconcile`, `Adapter.reconcile_send`, `verify` | confirm or fail existing sends; no dispatch | not gated; a send confirmed this way without its message then blocks |
| `run.py pause`, `complete`, `status`, `set-mode` | no send, no consumption | not gated |
| `run.py execute`, `executor-*` | executor operations (own ledgers), disabled by default; not chat collaboration | not gated, unchanged |
| `health`, `collect_dom` | read-only page checks | not gated |
| Automatic drivers for W11, W14, W15, W16 | the repository has none; the task book has Codex drive `run.py advance` / `adapter.py` | covered by the rows above; `w_harness.py` only runs `health` (W6) |

## 4. Locking and concurrency

- **Order:** project lock `discussion.jsonl.project-<sha256(project_id)[:16]>.lock` (`run.py`, held for a whole `advance`/`resume`) → transaction lock `discussion.jsonl.tx.lock` (adapter: consumption check + record; gate check + `send_intent`) → ledger write lock `discussion.jsonl.lock` (`file_log.append_record`). A lock is never taken while a lower-ranked one is held, and no lock is taken twice. All are `FileLock` (flock / `msvcrt.locking`; non-reentrant; released by the OS when the process dies). **L01** instruments `FileLock` during three full rounds and the blocked paths and asserts both rules.
- **No new check-then-act race:** the decisive checks for sending and consuming run inside the same transaction lock as the write they guard, and every consumption is written under that lock. A reply consumed by any process before a `send_intent` is therefore always visible to that send's check (G10a: the reader consumes after `run.py`'s check and after the adapter's early check; the atomic check refuses the send).
- **No spurious pause:** two `advance`/`resume` calls of one project run one after the other, so a reader that is still recording its message is never taken for a crashed one (G10b: the second orchestrator waits, then returns `waiting_for_reply`; the project stays DISCUSSING). A wait longer than 10 s returns `project_busy` and does nothing.
- **Crash:** a crash releases every lock. Inside the project lock, an unresolved record left behind is a real crash or an external consumer, and the gate then blocks until recovery.

## 5. Results at the source commit

| Set | Result |
|---|---|
| G01–G14, S01, E01, E02, L01 (`tests/test_recovery_gate.py`, 21 tests incl. controls) | all pass |
| Candidate 7 positive control (13 tests: G01–G08, G10a, G10b, G11, S01, E01) | all 13 fail on frozen Candidate 7, each with its defect marker |
| Mutations (8) | each detected by its test with its marker: send guard removed (G01); atomic send check removed (G10a); read guard removed (G03); adapter early checks removed (E01: Muse preflight dispatched); resume guard removed (G04); scope reduced to the latest transaction per site (G07); recovery content check removed (G11); project lock removed (G10b) |
| Extra mutations (`experimental/c8-review/extra-mutations.txt`, against the RecoveryGateTests set before E01/E02 were added) | `run.py` entry gate alone removed: G05, G06, G08, G11, G14 fail. Adapter early checks alone removed: no RecoveryGateTests fail, because `run.py` refuses first; E01 now covers this. Both removed: 9 tests fail |
| Existing targeted (source tree) | `test_advance_native` 6, `test_consumption_race` 14, `test_run` 15, `test_e2e` 14, `test_file_log` 18, `test_adapter_nonce` 7, `test_adapter_late_receipt` 11, `test_adapter_collect_dom` 10, `test_health_read_only` 2, `test_locking` 2, `test_approvals` 29, `test_host_integrity` 28, `test_host_replay` 15, `test_authorization_controls` 36 (positive controls and mutations M1–M22): all pass |
| Core batches 1–4, source tree (at `d48d381`; `51f6dca` adds only E01/E02 to `test_recovery_gate.py`) | 28 + 56 + 162 + 325 = 571 run, 0 failures, 0 errors, 24 skipped |
| `experimental/windows-handoff/test_w_harness.py` | 145 run, 3 failures, all expected: the Candidate 7 identity pins (package differs from the C7 build commit; W0 `package_unchanged_since_build`; repository extension 1.0.8, not 1.0.7). They are re-pinned only in a Candidate 8 acceptance-tools commit, after approval and build |
| CI at `51f6dca` | 15/15 product jobs passed on the first attempt (section 7) |

Changes to existing tests:

- **A04** expected `resume` to succeed before recovery. It now expects `manual_recovery_required`, both on the second read (the gate comes before the PAUSED check) and on `resume`. Its recovery and continuation part is unchanged.
- **A04 mutation** (`recovery_check_removed`) anchored on the Candidate 7 site-specific check, which no longer exists. It is replaced by the gate mutations in `test_recovery_gate.py`.
- **K09 send-path mutation:** its anchor follows the new `send` block (the lock now also covers the gate check). The test still passes K02 and still fails K09 when the lock is removed.
- R01–R14 tests (K01–K11, D tests), Candidate 6 positive controls and all other mutations are unchanged and pass.
- Candidate 7's failure evidence is kept (`experimental/c7-review/advance-boundaries-before-fix.txt` and the Candidate 7 reports).
- No timeout or skip rule of an unrelated test was changed. The W1 campaign was not restarted.

## 6. Remaining limitations

- **Records stay in the ledger.** A wrong recovery record does not clear the gate, but the append-only ledger keeps it as a message, so it appears in the transcript and in `_turn_number`. The operator then appends a correct record with a new `message_id`. The turn number of a recovery record is not validated.
- **Changed behaviour:**
  - `record-send --outcome sent` without `--content-file`, and an UNCERTAIN send later reconciled as delivered, block the project until the sent message is recorded.
  - Ledgers from Candidate 6 or earlier in native-host mode can hold unrecorded consumptions and will block after an upgrade. This follows from the code; it is not tested.
- **Transient adapter refusals.** Direct `adapter.py send`/`read_latest` on a collaboration project does not take the project lock. During another orchestrator's normal step between its durable record and its message (milliseconds), such a call is refused with `manual_recovery_required`. The adapter does not pause the project, and nothing is sent or consumed.
- **`project_busy`.** A send can wait for the host longer than the 10 s project-lock timeout, so a concurrent `advance` of the same project returns `project_busy`.
- **Test coverage limits:**
  - The tests use a synthetic host, not a real browser.
  - The real-Chrome Native Host scenarios run on Linux only.
  - Windows coverage of the new tests comes only from CI.
  - No real ChatGPT/Muse or customer acceptance was done.
- **Candidate 6 W1** (`test_run.TestTwoModes`, `KeyError: 'status'`) stays unresolved. Its root cause is unknown.
- **Not built.** The Candidate 8 Native Host name, task book, harness pins and handoff are not prepared. They follow approval: build commit = the reviewed source commit, then a tools commit.

## 7. CI at the source commit

- **Run 47455202404 at `51f6dca`:** all 15 product jobs passed on the first attempt, with no re-runs.
  - The jobs are core batches 1–4 on Ubuntu and Windows, Windows single process, clean release directory on both systems, real Chrome on both systems, and repeat under load on both systems.
  - Windows batch 4 ran all 21 `test_recovery_gate` tests, including the Candidate 7 control and the mutations: 21 ok, batch total 327 run, 0 failures.
- **Experimental jobs (Ubuntu, Windows):** failed by design, with exactly the 3 Candidate 7 identity pins listed in section 5.
- **Run 47452707088 at `d48d381`** (the same code without E01/E02): the same result, 15/15 product jobs passing on the first attempt.

GitHub Actions results are not customer acceptance.
