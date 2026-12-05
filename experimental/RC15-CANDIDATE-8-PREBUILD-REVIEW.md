# RC15 Candidate 8 — pre-build review (project-wide recovery gate)

Status: **HOLD. No ZIP built.** Branch `kiro/rc15-candidate-8` (from `11d182d`). Candidates 1–7 unchanged (Candidate 7 ZIP `c2c73a5b…0690` verified). No change to `main`, no merge, release or deployment, no real customer browser operation.

**Final source commit for review: `d792db57efec7ecc9bc0b8661393edb458db07c6`.** It supersedes `a1de590` (section 10), `8ebee52` (section 9) and `51f6dca` (section 8). Both reviewers should review this commit. Later commits on the branch (this document) change only `experimental/`: `git diff d792db5 HEAD -- executors orchestrator approvals transport install.py uninstall.py install.bat uninstall.bat protocol windows_e2e_test tests docs README.md SKILL.md LICENSE` is empty.

Diffs:
- **Focused, since the last reviewed commit:** `experimental/c8-review/source-diff-a1de590-to-d792db5.patch` (5 files, +186/−22).
- **Earlier focused diff:** `experimental/c8-review/source-diff-8ebee52-to-a1de590.patch` (6 files, +103/−17).
- **Earlier focused diff:** `experimental/c8-review/source-diff-51f6dca-to-8ebee52.patch` (5 files, +511/−85).
- **Complete package diff from the Candidate 7 build commit:** `experimental/c8-review/source-diff-c7-build-to-c8.patch` (`git diff 29e7e78 d792db5 -- <package paths>`).

Sections 1–7 describe the gate as reviewed at `51f6dca`; the numbers in sections 5 and 7 are updated to `8ebee52`. Product code: `orchestrator/file_log.py`, `orchestrator/run.py`, `transport/adapter.py`. Extension: version 1.0.7 → 1.0.8 only (manifest version and README); same ID, same permissions, no code change. Native Host (`native_host.py`, exe) unchanged.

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
| G01–G14, S01, E01, E02, L01, V01–V08 (`tests/test_recovery_gate.py`, 29 tests incl. controls) | all pass |
| Candidate 7 positive control (13 tests: G01–G08, G10a, G10b, G11, S01, E01) | all 13 fail on frozen Candidate 7, each with its defect marker |
| Mutations (12) | each detected by its test with its marker: send guard removed (G01); atomic send check removed (G10a); read guard removed (G03); adapter early checks removed (E01: Muse preflight dispatched); resume guard removed (G04); scope reduced to the latest transaction per site (G07); recovery content check removed (G11); project lock removed (G10b); recovery turn check removed (V01); recovery integrity check removed (V03); rejected records counted as messages (V02); recovery sender check removed (V05) |
| Extra mutations (`experimental/c8-review/extra-mutations.txt`, against the RecoveryGateTests set before E01/E02 were added) | `run.py` entry gate alone removed: G05, G06, G08, G11, G14 fail. Adapter early checks alone removed: no RecoveryGateTests fail, because `run.py` refuses first; E01 now covers this. Both removed: 9 tests fail |
| Existing targeted (source tree) | `test_advance_native` 6, `test_consumption_race` 14, `test_run` 15, `test_e2e` 14, `test_file_log` 18, `test_adapter_nonce` 7, `test_adapter_late_receipt` 11, `test_adapter_collect_dom` 10, `test_health_read_only` 2, `test_locking` 2, `test_approvals` 29, `test_host_integrity` 28, `test_host_replay` 15, `test_authorization_controls` 36 (positive controls and mutations M1–M22): all pass |
| Core batches 1–4, source tree at `8ebee52` | 28 + 56 + 162 + 335 = 581 run, 0 failures, 0 errors, 24 skipped |
| `experimental/windows-handoff/test_w_harness.py` | 145 run, 3 failures, all expected: the Candidate 7 identity pins (package differs from the C7 build commit; W0 `package_unchanged_since_build`; repository extension 1.0.8, not 1.0.7). They are re-pinned only in a Candidate 8 acceptance-tools commit, after approval and build |
| CI at `8ebee52` | 15/15 product jobs after one re-run of a latent `test_local_page` timing bug unrelated to Candidate 8 (section 8.4); `51f6dca`: 15/15 on the first attempt (section 7) |

Changes to existing tests:

- **A04** expected `resume` to succeed before recovery. It now expects `manual_recovery_required`, both on the second read (the gate comes before the PAUSED check) and on `resume`. Its recovery and continuation part is unchanged.
- **A04 mutation** (`recovery_check_removed`) anchored on the Candidate 7 site-specific check, which no longer exists. It is replaced by the gate mutations in `test_recovery_gate.py`.
- **K09 send-path mutation:** its anchor follows the new `send` block (the lock now also covers the gate check). The test still passes K02 and still fails K09 when the lock is removed.
- R01–R14 tests (K01–K11, D tests), Candidate 6 positive controls and all other mutations are unchanged and pass.
- Candidate 7's failure evidence is kept (`experimental/c7-review/advance-boundaries-before-fix.txt` and the Candidate 7 reports).
- No timeout or skip rule of an unrelated test was changed. The W1 campaign was not restarted.

## 6. Remaining limitations

- **Rejected records stay in the ledger.** Rejected recovery records are kept as append-only history (they are never deleted or rewritten), but they are not part of the transcript and do not count for turns or the round limit (section 8).
- **Changed behaviour:**
  - `record-send --outcome sent` without `--content-file`, and an UNCERTAIN send later reconciled as delivered, block the project until the sent message is recorded (`run.py recover --content-file`).
  - A message without any reference fields, appended by hand while nothing is open, still counts, as in older ledgers. The gate is not affected, but such a message is not validated.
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

## 7. CI at the source commit (`51f6dca`)

- **Run 47455202404 at `51f6dca`:** all 15 product jobs passed on the first attempt, with no re-runs.
  - The jobs are core batches 1–4 on Ubuntu and Windows, Windows single process, clean release directory on both systems, real Chrome on both systems, and repeat under load on both systems.
  - Windows batch 4 ran all 21 `test_recovery_gate` tests, including the Candidate 7 control and the mutations: 21 ok, batch total 327 run, 0 failures.
- **Experimental jobs (Ubuntu, Windows):** failed by design, with exactly the 3 Candidate 7 identity pins listed in section 5.
- **Run 47452707088 at `d48d381`** (the same code without E01/E02): the same result, 15/15 product jobs passing on the first attempt.

GitHub Actions results are not customer acceptance.

## 8. Recovery-integrity correction (Plus and Business findings on `51f6dca`; H01–H10)

### 8.1 Reproduction on `51f6dca`

Script: `experimental/c8-review/recovery_integrity_repro.py <package root>`. It runs the real code of that package, makes a real crash after the consumption, and follows the operator procedure: next turn = the current turn from `status` + 1. Output on `51f6dca`: `recovery-integrity-51f6dca.txt`; output on the fix: `recovery-integrity-fixed.txt`.

| Finding | `51f6dca` |
|---|---|
| Correct record with `turn_number` 99 | accepted; `resume` ok; the next send hits the round cap. The follow-up correct record became a "duplicate" and blocked the project for good |
| Wrong content, then correct recovery | both counted: the transcript has `SYNTH-WRONG` as turn 2; the following turns are 4 and 5 |
| Consumed record altered on disk (stale stored hash), recovery matching the altered text | accepted |
| Recovery line whose stored hash does not match its content | accepted |
| Wrong sender, wrong send references or direction (V05, V07), noise records with large turns (V08) | accepted, or counted in `_turn_number` |

### 8.2 Correction

- **One in-order replay** (`file_log.project_view`) produces the effective transcript and the gate. A message is effective only if it closes an open item (a final consumption or a confirmed send) and all of these hold:
  - its own stored hash and length match its content;
  - it names the item: `read_nonce` for a received message; `send_nonce` or `message_id` for a sent one;
  - it has the same `reply_to_nonce` and `origin`;
  - its `sender` is the one derived from the origin (received) or `muse` (sent);
  - its content hash equals the consumed content's or the send's;
  - its `turn_number` is exactly the last effective turn + 1.
- **A consumption that fails its own integrity check** (stored hash or length does not match its content) can never be closed (`consumption_integrity_failed`).
- **Every other message is rejected:** it is kept in the ledger, not effective, and listed content-free as `rejected_recovery_records`. This covers a duplicate for an item already closed and any message written while an item is open that it does not close.
- **`run.py`:** turns, the last message and the already-recorded check use only the effective transcript, so the round limit also counts only effective turns.
- **`run.py recover --project-id P --ledger-seq N [--content-file F]`**, the explicit operator procedure:
  - It derives project, direction, sender, origin, nonces, message id, content (a consumed reply comes from its own ledger record) and the next turn from the ledger.
  - A confirmed send needs the exact sent text, checked against the send's hash.
  - Validation and the write happen under the project lock, and the replay must then accept the written record.
  - A refusal writes a content-free `recovery_rejected` audit event and no message.
  - An item that cannot be recovered unambiguously stops with instructions; no turn is invented. That is either a source record that fails integrity, or an older send without a hash.
  - Nothing is sent or read, and nothing is replayed or resent automatically.
- **No changes to the record format of existing messages, the adapter, the extension or the Native Host.** No database. Records are never deleted or rewritten.

### 8.3 H01–H10 evidence (reusing existing tests where equivalent)

| Req | Test(s) | `51f6dca` (positive control) |
|---|---|---|
| H01 wrong or excessive turn | V01 (turns 99, 1, 0, 3 rejected; turn 2 accepted; continuation turns 3, 4) | fails: turn 99 accepted |
| H02 wrong sender | V05 (`muse`, missing) | fails: accepted |
| H03 wrong content, then correct | V02, S01 | fails: wrong record counted |
| H04 wrong metadata, then correct | V05 (transaction, origin), G11 (8 variants), then `recover` | fails: accepted (V05) |
| H05 corrupted consumption or metadata | V03 (altered consumption, bad stored hash, `recover` refused with audit event), G14 | fails: accepted |
| H06 two concurrent recoveries | V06 (two `recover` processes on a barrier: one `recovered`, one `recovery_refused` + audit event, one message); V04 (two hand-written records: the second is not counted) | fails (no `recover`; V04: no view) |
| H07 send recovery, wrong references or direction | V07 (wrong `send_nonce`, received direction, wrong sender, wrong text; `recover` without or with wrong text refused; correct text accepted; never resent), S01 | fails: the wrong-nonce record counted as turn 1 |
| H08 several items in sequence | V08 (Muse item, then ChatGPT item: turns 3, 4), G08 | fails: noise counted (turn 99) |
| H09 rejected records do not affect transcript, turns or round limit | V08 (turns 1–6 exactly, `round_cap_reached` at 7 despite records with turns 50 and 99), V01, V02 | fails |
| H10 correct recovery, then normal continuation once | G12, V01/V02/V04/V05 (resume, send turn 3, reply turn 4, transcript exactly 4 messages), V07 | — |

All earlier tests are unchanged and still pass: G01–G14, S01, E01, E02, L01, R01–R14 (K01–K11, D tests), the Candidate 6 and Candidate 7 controls and the earlier 8 mutations. Results: `experimental/c8-review/recovery-integrity-tests.txt`, `controls-and-mutations.txt`.

### 8.4 CI at `8ebee52`

- **Run 47461971222, first attempt:** 14 of 15 product jobs passed. Windows batch 4 ran all 29 `test_recovery_gate` tests (V06's two concurrent `recover` processes included): 29 ok, batch 335 run, 0 failures.
- **The failed job, Ubuntu core batch 2:** `test_local_page.TestLocalPage.test_full_flow_approve_then_gate_allows`, `UnboundLocalError: cannot access local variable 'time'`.
  - Cause: a latent bug in that test's `setUp`, a file unchanged since `fac72d8` and not touched by Candidate 8. `import time` sits inside the wait loop, so `time` is local to the function. When the approval server is already bound at the first check, the import never runs and the later `time.sleep(0.05)` fails. It depends on timing.
  - The job was re-run once (attempt 2) and passed: 15/15.
  - Not fixed here (outside the approved scope). The one-line fix, moving `import time` to the top of `setUp` or of the module, is left to the reviewers.
- **Run 47459340728 at `f7da22f`:** all 15 product jobs passed on the first attempt.
- **Experimental jobs:** fail by design, with only the 3 Candidate 7 identity pins.

GitHub Actions results are not customer acceptance.

## 9. H07/H08 boundaries (review of `8ebee52`)

### 9.1 Reproduction on `8ebee52`

Output: `experimental/c8-review/h07-h08-8ebee52.txt`.

- **V09:** a hand-written sent record with arbitrary text closed a confirmed send that has no recorded content hash (`resume` succeeded). `run.py recover` refused the same item, so the two paths disagreed.
- **V10:** a sent record with send A's `send_nonce` and send B's `message_id` became an effective message and closed A.

### 9.2 Correction (inside `file_log.project_view`)

- A confirmed send without a recorded content hash opens an item that can never be closed (`unverifiable_confirmed_send`). `recover` refuses it by the same kind, so its separate hash check is removed and there is one path.
- A sent record whose `message_id` belongs to a different send than its `send_nonce` is rejected (`conflicting_references`). It closes neither send.
- Normal records are unaffected: `run.py` writes the send's own `message_id` and `send_nonce`, `recover` uses the send's `message_id` or a non-send `m-recovered-…` id, and `record-send` has no `send_nonce`.

### 9.3 Ordering of several unresolved items (superseded by section 10)

There is no new restriction, because any order is safe:
- every item is closed exactly once;
- each recovered message takes the next turn, so turns stay consecutive;
- the round limit counts only effective turns.

The transcript shows recovered messages in recovery order. `manual_recovery_required` lists the items in the order they arose, and recovering in that order keeps the transcript chronological. This is now documented in `docs/KNOWN-LIMITATIONS.md` and `docs/AUTHORIZATION-MODEL.md`. Verified by G08 (ledger order), V08 (reverse order: Muse item first; turns 3, 4, then 5, 6 and the round cap at 7) and V10 (ledger order after the rejected records).

### 9.4 Also in this commit

The approved test-only fix: `tests/test_local_page.py` imports `time` before the wait loop. No product change, no timeout change.

### 9.5 Results at `a1de590`

| Set | Result |
|---|---|
| `test_recovery_gate.py` | 31 tests (+V09, V10), all pass |
| Mutations | 14, each detected; new: unverifiable send closable (V09), conflicting reference check removed (V10) |
| Candidate 7 controls | 13, unchanged, each fails on Candidate 7 with its marker |
| V09/V10 on `8ebee52` | both fail (`h07-h08-8ebee52.txt`) |
| Targeted suites | `test_advance_native`, `test_consumption_race`, `test_run`, `test_e2e`, `test_file_log`, `test_local_page`: pass |
| Core batches 1–4, source tree | 28 + 56 + 162 + 337 = 583 run, 0 failures, 24 skipped |

### 9.6 CI at `a1de590`

- **Run 47465583628, first attempt:** 14 of 15 product jobs passed. Windows batch 4 ran all 31 `test_recovery_gate` tests: 31 ok.
- **The failed job, Windows single process:** `test_authorization_controls.Candidate6MutationTests.test_m17_host_process_lock_removed`.
  - Candidate 6 mutation M17 removes the Native Host process lock. B1 detected it, but B2 (`test_B2_two_live_hosts_offset_and_journal_stay_consistent`) passed with the lock removed in this run.
  - The mutation, `native_host.py` and `test_host_integrity.py` are untouched by Candidate 8, and the batch-4 jobs, which run the same mutation, passed on both systems.
  - This is an intermittent two-host timing sensitivity of B2 in its mutation role, the same class as the earlier B1/B2 readiness issue. Product behaviour was not affected.
  - The job was re-run once (attempt 2) and passed: 15/15. Not changed here (outside the approved scope).
- **Experimental jobs:** fail by design, with only the 3 Candidate 7 identity pins.

GitHub Actions results are not customer acceptance.

## 10. Recovery in authoritative event order (Plus review of `a1de590`; supersedes 9.3)

Section 9.3's any-order recovery did not meet the requirement: consecutive turns and exactly-once recovery do not make the transcript chronological. It is replaced here; V09, V10 and the `test_local_page.py` fix (sections 9.1–9.4) are unchanged.

### 10.1 Reproduction on `a1de590`

Output: `experimental/c8-review/recovery-order-a1de590.txt`. All five fail on `a1de590`:

- **V08, V11a, V11b:** a correct record for the later item was accepted while an earlier item was open.
- **V11c:** `recover` followed the order of the send intents instead of the confirmation order.
- **V12:** a ledger whose order could not be established did not stop recovery.

### 10.2 Correction

- **Order.** Items are ordered by the ledger `seq` of the event that opened them: the final consumption for a reply; `send_success` or `send_reconciled` for a send. Neither the operator's order nor the `send_intent` order counts. Blockers are listed in that order and carry `event_seq`.
- **One rule, two paths.**
  - Replay (`project_view`, which also validates hand-written `file_log append` records): a message may close only the earliest open item; otherwise it is rejected as `out_of_order`.
  - `run.py recover` checks the same rule through the view's `next_recoverable`. It refuses a later item with a content-free `recovery_rejected` audit event and names the item to recover first.
  - Rejected attempts change neither the transcript, the turn count, the round limit nor the recovery state.
- **Stop safely.** If any ledger record has a missing or not strictly increasing `seq`, the order cannot be established. Nothing can then be closed; the gate adds `recovery_order_unknown` and `recover` refuses with instructions.
- **G07 rebuilt.** It now has a complete newer transaction followed by the older transaction's unresolved consumption. Its earlier construction wrote the newer "sent" message while the older consumption was still open; that message is now correctly rejected as out of order, which left G07 unable to detect the scope mutation. G07 still fails on Candidate 7 and under that mutation.

### 10.3 Evidence

| Requirement | Test | `a1de590` |
|---|---|---|
| Reverse order refused, then chronological recovery exactly once (two replies) | V08: Y first refused by raw append and by `recover`; recovery state and turn unchanged; X (turn 3), then Y (turn 4); a second `recover` of Y refused; continuation 5, 6; round cap at 7 | fails |
| Confirmed send, then consumed reply; both paths | V11a | fails |
| Consumed reply, then confirmed send; both paths | V11b | fails |
| Confirmation order, not `send_intent` order | V11c | fails |
| Order cannot be established | V12 (repeated `seq`): gate `recovery_order_unknown`, `recover` refused, raw record not counted, nothing dispatched | fails |
| Mutation: ordering guard removed (replay and `recover`) | detected by V08 | — |
| Mutation: only `recover`'s ordering guard removed | detected by V11b (`written_record_not_accepted`) | — |

### 10.4 Results at `d792db5`

| Set | Result |
|---|---|
| `test_recovery_gate.py` | 35 tests, all pass |
| Mutations | 16, each detected for its stated reason |
| Candidate 7 controls | 13, each fails on Candidate 7 with its marker (G07 included) |
| Targeted suites | `test_advance_native`, `test_consumption_race`, `test_run`, `test_e2e`, `test_file_log`, `test_local_page`: pass |
| Core batches 1–4, source tree | 28 + 56 + 162 + 341 = 587 run, 0 failures, 24 skipped |
| CI run 47471309061 | 15/15 product jobs on the first attempt; Windows batch 4: 35/35 `test_recovery_gate` ok; experimental jobs: only the 3 Candidate 7 identity pins |

### 10.5 Remaining limitation

A ledger whose sequence numbers are damaged cannot be recovered with these tools; the project stays paused (by design).
