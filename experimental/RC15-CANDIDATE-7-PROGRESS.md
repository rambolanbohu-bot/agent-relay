# RC15 Candidate 7 — progress report (not frozen, no ZIP built)

Branch `kiro/rc15-candidate-7`, head `bb050be`. Candidates 1–6 unchanged. Status HOLD.

## 1. Atomic reply consumption (audit finding on Candidate 6)

Commit `d7a59e6`.

- `adapter.read_latest`: the consumption check and the durable consumption record are one step under the ledger transaction lock (`<ledger>.tx.lock`, `FileLock`, separate from the ledger's own write lock).
- `adapter.send`: the new `send_intent` is written under the same lock (item 4 of the approval).
- Persistence failure (`consumption_record_failed`) or lock timeout (`transaction_lock_timeout`) returns no content. A send that cannot get the lock records nothing and returns `not_sent`.
- `file_log.verify_log` reports `duplicate_final_consumption`.

`tests/test_consumption_race.py`: real spawned processes. Synchronisation uses `multiprocessing` barriers and events placed right after the consumption check; there is no clock polling. Every barrier wait, join and queue read is bounded (30 s).

| Test | Requirement | Candidate 7 | Candidate 6 (positive control) | Lock removed (mutation) |
|---|---|---|---|---|
| K01 4 concurrent readers of one final reply | 1, 3 | pass: exactly 1 gets it | **fail**: 4 of 4 | **fail**: 4 of 4 |
| K02 consumption racing a newer `send_intent` | 4 | pass | **fail**: consumed after the newer transaction began | **fail** |
| K03 consumption record cannot be written | 5 | pass: no content | fail: content returned | pass |
| K04 lock held elsewhere: read and send | 5 | pass: no content; send records nothing | fail | **fail** |
| K05 crash after consumption, before the next send | 6 | pass: restart reads `reply_already_consumed`; no new `send_intent`, no message, verify ok | pass | pass |
| K06 duplicate final consumption | 7 | pass: `duplicate_final_consumption` | pass (verify is not adapter code) | pass |
| K07 streaming, project/site isolation, ChatGPT ↔ Muse alternation | 8 | pass | pass | pass |

The positive control and the mutation are in the same file and are required to fail K01 and K02. Three consecutive runs of the file all passed (9/9). CI run 47340730677 on `bb050be`: all 15 non-experimental jobs passed on Linux and Windows, including the Windows release directory (533 tests). The 2 experimental failures are the expected Candidate 6 identity pins (the package changed since Candidate 6's build commit).

## 2. W1: `test_run.TestTwoModes.test_execute_allowed_with_approval_writes_file`

The Business W1 FAIL record (524 run, 0 failures, 1 error, 35 skipped, exit 1) stands. Nothing here changes or replaces it.

**What the available evidence shows.** The second `execute` passed the test's `expect=1` exit-code check, but its stdout was not a JSON object (KeyError `status`). An uncaught Python exception also exits with code 1, printing a traceback to stderr and nothing to stdout. The old helper returned `{"_raw", "_stderr"}` silently, so the test could not tell a crash from a refusal. On that path, `approvals.check_execution()` rewrites the approval store even when it refuses (`_locked` always saves via `os.replace`), so file I/O does run on the refused path. That is a lead, not a finding.

**Diagnostic change (commit `9c5ec53`, `TestTwoModes` only).**
- Every failure now names the command and includes the full stdout, stderr and exit code.
- An expected result that is not one JSON object fails at once with that detail.
- The one-shot test additionally asserts that the refused second call left `summary.md` unchanged (mtime, size, content) and that the approval store holds exactly one execution.
- No assertion was removed or weakened. The other two `_run` helpers in the file are untouched.

**Reproduction attempts** (`experimental/c7-w1-diag/repro_w1.py` inside a freshly built release directory; Windows runs on GitHub-hosted `windows-latest` via the diagnostic branches `diag/rc15-c7-w1` and `diag/rc15-c7-w1-2`, never merged):

| Environment | Isolated runs | Runs under load (4 parallel copies + host, replay, consumption-race and executor-security suites in loops, ≥ 15 min) | Full core suites in the release directory |
|---|---|---|---|
| Linux sandbox | 20, 0 failures | 2,269, 0 failures | (CI) |
| Windows, run 47332543656 (3 jobs) | 300, 0 failures | 3,923, 0 failures | 6, this test passed in all 6 |
| Windows, run 47340747211 (3 jobs) | 300, 0 failures | 4,167, 0 failures | 6, all passed |

**Conclusion: not reproduced; root cause not determined.** I am not attributing it to timing. Untested differences between these runners and the Business machine:
- Defender real-time protection was **off** on the runners (`Get-MpComputerStatus`). A scanner holding `approvals.json` open could make `os.replace` fail on Windows, but that is not shown.
- Whatever else ran on that machine at the time.
- The original traceback.

The next occurrence will carry the complete subprocess output in the failure message (W1 saves it in `w1-dist-output.txt`). Re-running `repro_w1.py` on the Business machine is the most direct next step:

```powershell
py -3 experimental\c7-w1-diag\repro_w1.py --root <release dir> --out "$Root\c7\w1-diag" --isolated 100 --loaded 200 --parallel 4 --loaded-seconds 900
```

**One-shot property.** With the diagnostic assertions, every one of these runs also confirmed that the refused second execution did not touch the file and that the approval was executed once.

## 3. Two further intermittent failures found on Windows, with evidence (test-only fixes)

| Where | Evidence | Cause (from the log and the code) | Fix |
|---|---|---|---|
| background harness T09/T11 (`c013ec0`) | CI run 47332486839, Windows release directory: a normal grant ended `authorization_cancelled`/`no_longer_valid` | The harness shortens the grant deadline to 400 ms; Candidate 6 shares one deadline across all grant stages; nothing else in T09 can cancel. The product deadline is 10 s. | Test copy uses 2 s (below the harness's 4 s reply timeout, so A05 still tests the deadline); controls 36/36 |
| mutation M17 not detected (`bb050be`) | diagnostic run 47332543656, 1 of 6 full suites: B1 passed with the host lock removed | B1 slept 1 s before appending the send; a late-starting second host loaded state that already held the send | B1/B2 wait until each host has forwarded a readiness ping or exited; the lock-removed mutation is caught 5/5, and the fixed host passes |

`tests/grant_pause_harness.js` uses the same 400 ms shortened deadline for ordinary grants. It has not failed, so it is unchanged and listed here as an exposure.

## 4. Open

- **R01–R14:** not in the repository, the reports or this branch's history. I need the list to implement and report against it.
- W1 root cause (section 2).
- Candidate identity bookkeeping (harness pin, task book, handoff, extension version) is left for packaging. The extension and Native Host are unchanged so far.
- No ZIP built.
