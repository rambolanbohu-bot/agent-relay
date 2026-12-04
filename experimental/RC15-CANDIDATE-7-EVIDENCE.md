# RC15 Candidate 7 — build and evidence

Branch `kiro/rc15-candidate-7`. Build commit `29e7e78ffdd38fb163f8df69062c1269491c4707`. HOLD: not a release, not Windows-accepted, no real ChatGPT/Muse acceptance. Candidates 1–6 unchanged.

## 1. Package

| Item | Value |
|---|---|
| ZIP | `candidate/rc15/rc15-candidate-7-29e7e78.zip`, 766,405 bytes, 147 entries |
| SHA-256 | `c2c73a5b6ff5932e157e79303d62abed32508aa432e14c8d95c6f59a51380690` |
| Rebuild | built twice from the same tree into different directories; `cmp` identical |
| `check_package` | PASS (directory and ZIP) |
| Diff from Candidate 6 | `DIFF-6-TO-7.txt`: 2 added, 17 changed, 0 removed |
| Extension | 1.0.7, id `jeelmedmciafjnfdpnjgbgipplcddhka` (key unchanged), permissions `nativeMessaging`, `storage`, `tabs` (no new permission); only `manifest.json` (version) and the extension README changed |
| Native Host | exe SHA-256 `0e6a9748…36de` unchanged; `native_host.py` unchanged; connection name for acceptance `com.agentrelay.host.rc15g` |
| Changed product code | `transport/adapter.py`, `orchestrator/file_log.py`, `orchestrator/run.py` |

## 2. What changed and how it is tested

| Change | Tests | Controls |
|---|---|---|
| One consumption of a final reply under concurrency: transaction lock `<ledger>.tx.lock` around the check and the durable consumption record; `Adapter.send` writes `send_intent` under the same lock | K01–K07, K09 (`tests/test_consumption_race.py`, spawned processes, bounded barriers and events) | Candidate 6 adapter fails K01 and K02; lock-removed mutation fails K01 and K02; send-path-only mutation fails K09 while K02 passes |
| Hash mismatch, persistence failure, torn record | K03, K08, K10 | — |
| Crash after consumption | K05 (adapter), K11 (`run.py`), A04 | — |
| `run.py advance` nonce fix (`send_nonce` / `read_nonce`) | A01: three rounds ChatGPT → Muse → ChatGPT through `advance` | Candidate 6 (`run.py`, adapter, ledger from its ZIP) fails A01 with `duplicate nonce`; send-side and read-side reverts each fail A01 with `duplicate nonce` |
| Streaming reply does not advance | A02 | guard removed: A02 fails (partial reply recorded) |
| Dedup by transaction, not content hash | A03 | hash-only dedup: A03 fails ("latest reply already recorded") |
| Consumed but unrecorded → `manual_recovery_required` | A04, K11 | check removed: A04 fails (silent `waiting_for_reply`) |

A tests: `tests/test_advance_native.py`. The real `Runner`, `Adapter`, ledger and locks run on a temporary skill root; a synthetic host answers each command (send receipt; read result linked to the project's latest send on that site). The three `run.py` risks were reproduced on the tree with only the nonce fix applied, before `run.py` was changed: `experimental/c7-review/advance-boundaries-before-fix.txt` (A02 recorded `SYNTH-PART` as turn 2; A03 reported "latest reply already recorded"; A04 returned `waiting_for_reply`). R01–R14 mapping: `RC15-CANDIDATE-7-TRACEABILITY.md`.

K11 changed expectation: after the crash, resume + advance now returns `manual_recovery_required` (exit 1) instead of `waiting_for_reply`. Its R11 assertions (no new `send_intent`, no received message, one consumption record, verify ok) are unchanged. All other R01–R14 tests, positive controls and mutations are unchanged and pass.

## 3. Runs

| Run | Result |
|---|---|
| Source tree, batches 1–4 before the commit | 28, 56, 162, 298 run; the only errors (3) were `build_dist` refusing to build `HEAD` because `tests/test_advance_native.py` was not committed yet; after the commit `test_check_package` (18) and `test_build_dist` (10) pass |
| Built directory, core batches 1–4 | 544 run, 0 failures, 0 errors, 37 skipped (Git-checkout tests, opt-in real-Chrome tests, positive controls that need earlier ZIPs), 0 tracebacks |
| `experimental/run_rc15_tests.py` (with the tools of this commit) | rc15-devtools 164 run / 21 skipped PASS; windows-handoff harness 169 PASS; kiro-poc 23 PASS |
| CI at the build commit, run 47360449650 | first attempt 13/15 non-experimental jobs; see below. Experimental jobs fail by design at the build commit (identity pins) |
| CI at the acceptance-tools commit | reported with the hand-over (a commit cannot contain its own CI result) |

The two failed jobs at the build commit:

- **Windows core batch 4:** stopped by the 900 s hang watchdog at 15:18 while still progressing (started 15:03; `test_authorization_controls` alone ran 10 minutes; the dump shows bounded waits). The same happened at `b50ec9a` (run 47352018338, stopped in D2). Not a hang. The acceptance-tools commit raises `AGENT_RELAY_TEST_HANG_SECONDS` for the core batch jobs to 1500 s, the value the single-process and release-directory jobs already use. CI configuration only; `.github` is not in the package.
- **Windows repeat under load:** one `FileLock` timeout on `approvals.json.lock` in `test_executor_security` (3 parallel processes × 30 rounds), giving `ledger_busy`/`submit_busy` next to `open_task_limit`. Executors and approvals are unchanged since Candidate 4; the same lock-fairness class was fixed in the test in `88ae202`. The job re-run (attempt 2) passed. Not fixed in Candidate 7 (outside the approved scope); recorded here.

## 4. Not verified

- Real ChatGPT and Muse pages; customer acceptance (W15, W16 with U25–U26, UAT-00 to UAT-09) is pending.
- The real-Chrome Native Host scenarios (second host, two-way relay) run on Linux only; on Windows the real-Chrome job runs without them.
- The `run.py advance` tests use synthetic host receipts, not a real browser.
- Candidate 6's Windows W1 failure: root cause unknown; not reproduced on GitHub Windows runners (Defender real-time protection off there; recorded as a difference, not as a cause). The `TestTwoModes` assertions now print the full subprocess status and output if it recurs.
- Two orchestrator processes advancing the same project at the same moment can make one stop with `manual_recovery_required`; this follows from the code and is not tested (`docs/KNOWN-LIMITATIONS.md`).
