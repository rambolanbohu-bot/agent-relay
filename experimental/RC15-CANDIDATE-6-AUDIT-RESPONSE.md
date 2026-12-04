# RC15 Candidate 6 — response to the independent audit (recommendation C)

Candidate 6 (build `5cd8cf5`, ZIP `bdf62283…a46f`) is unchanged; no product file was edited and no new candidate was built. Status HOLD.

## 1. Concurrent `read_latest` consumes one final reply more than once — confirmed

**Cause** (`transport/adapter.py`, `read_latest`): `_reply_refusal()` reads the ledger without a lock to decide whether the final reply of the transaction was already consumed; the consumption record is appended later by `_record_op()` in a separate locked write. Two processes that both read the ledger before either one appends both pass the check. `_record_op()` also swallows write errors, so a failed consumption record still returns the content.

**Reproduction** (`experimental/c6-review/race_read.py`, real processes, synthetic data): 4 processes call `read_latest` for the same project and site at the same instant, each receiving the same final reply.

| Code | Result |
|---|---|
| Candidate 6 as built | 20 of 20 rounds: all 4 processes returned `found:true`, 4 consumption records |
| With `experimental/c6-review/candidate-7-proposal.diff` | 0 of 20 rounds (4 processes); 0 of 10 rounds (8 processes) |

Saved output: `experimental/c6-review/results.txt`.

**Proposed minimal fix** (one hunk in `adapter.py`): hold a dedicated cross-process lock (`discussion.jsonl.consume.lock`, `FileLock`; separate from the ledger's own write lock, so no self-deadlock) from the consumption check through the consumption record; write that record with `file_log.append_record` directly and, if it fails, return `consumption_record_failed` instead of the content. Regression with the fix on a temporary copy of the repository: adapter, host-integrity, `run.py` and E2E tests 85/85.

For the next candidate, `race_read.py` should become a package regression test with a positive control (Candidate 6 must fail it) and a mutation (lock removed).

## 2. `adapter.py` hash differs between the release directory and the acceptance clone — explained, needs one confirmation

`.gitattributes` pins 27 files, including `transport/adapter.py`, to `eol=crlf` in checkouts (an RC15 baseline decision recorded there). The release directory and the ZIP are built from the raw Git blob, which has LF line endings.

| Copy | SHA-256 |
|---|---|
| Git blob at `5cd8cf5`, release directory, ZIP, `MANIFEST-6.json` | `33461d90321c2ea63ef784b5a736e81f86f8257a55e477945145a3e38ce8511a` |
| The same blob as a Windows CRLF checkout | `2d07a2328903157156ed8a7b13ecca6784574f55a8fde1aa8c95321e03694003` |

If the clone's hash is `2d07a232…`, the two copies have identical content. To confirm without the clipboard:

```powershell
$t = [IO.File]::ReadAllText("$Root\repo6\transport\adapter.py") -replace "`r`n", "`n"
$h = [Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($t))
-join ($h | ForEach-Object { $_.ToString("x2") })   # must be 33461d90…511a
```

## 3. W1 release directory: 524 run, 1 error, 35 skipped, exit 1 — not yet diagnosed

The same release directory passed with 0 errors here (Linux) and in CI on Windows (run 47274247628). Re-running the single test does not settle it, as the audit says. To diagnose it I need the name of the erroring test and its traceback: the `^(FAIL|ERROR):` lines and the following block from `w1-dist-output.txt` (or `tests\test-output-rc4.txt` in the release directory). Several candidate-6 tests start real host processes and wait on OS locks (for example B5 waits 10 s), so a Windows timing failure is plausible but not shown.

## 4. "CI skipped the real-Chrome suite" — partly

The core jobs skip it by design (opt-in). The `controlled browser, real Chrome` job runs it with `RC15_REAL_REQUIRED=1`: in run 47274247628, Linux 19/19 passed; Windows 16 passed and 3 were skipped, because the scenarios with a real Native Host register a POSIX host script and run on Linux only. Real-Chrome coverage of the Native Host on Windows therefore does not exist in CI; it depends on W15/W16.

## 5. Not changed in this round

- No product file edited, no candidate built, Candidates 1–6 untouched.
- W15/W16 have not been run; real ChatGPT/Muse and Muse URL identity (UAT-06) remain unverified.
