# RC15 Candidate 7 — R01–R14 traceability, targeted checks, and a pre-existing orchestrator defect

Branch `kiro/rc15-candidate-7`. No ZIP built. Candidates 1–6 unchanged. HOLD.

## 1. R01–R14 traceability

K tests are in `tests/test_consumption_race.py` (real spawned processes; barriers and events; every wait bounded). D tests are in `tests/test_host_integrity.py`. "Real Chrome" is `tests/test_authorization_real.py` with synthetic pages.

| Req | Requirement | Covered by | Evidence |
|---|---|---|---|
| R01 | Two readers concurrently check the same unconsumed final reply | K01 | 4 readers past the check at the same barrier; 1 consumes. Candidate 6: 4 of 4 |
| R02 | Two real Adapter processes compete | K01 (4 spawned processes, real `Adapter`) | same |
| R03 | Multiple concurrent readers, exactly one consumes | K01 | exactly 1 `found:true`, 1 consumption record, verify ok |
| R04 | Concurrent reads use different read nonces | K01 (each process draws its own `secrets.token_hex` nonce; four distinct consumption-attempt nonces, otherwise ledger dedup would reject them) | the 4 Candidate 6 records in the positive control carry 4 distinct nonces |
| R05 | After restart, a consumed reply does not advance again | K05, K11 | restart reads `reply_already_consumed`; no message record |
| R06 | Projects isolated | K07 (P-OTHER), D7 | another project's transaction unaffected |
| R07 | Sites alternate without interference | K07, D6, D7 | ChatGPT/Muse alternate; a reply for the other site is refused |
| R08 | Streaming does not consume | K07, D6 | two streaming reads, then the final read is consumed |
| R09 | Invalid hash consumes nothing | **K08 (new)** | `hash_mismatch`, no content, no consumption record; the valid reply afterwards is consumed once |
| R10 | Persistence failure: no content, no progression | K03 (write raises), **K10 (new)**: torn record from a crash mid-write | K10: `ledger_integrity_unknown`, no content; verify reports `unreadable_record`; no record can be appended after the tear |
| R11 | Crash between consumption and next send: no duplicate progression, no resend | K05 (adapter), **K11 (new)**: real `run.py` `Runner.advance` | crash right after the consumption record; two resumes return `waiting_for_reply`; no new `send_intent`, no received message, one consumption record, verify ok |
| R12 | Current transaction changes during check/consume | K02 (test sender takes the lock), **K09 (new)**: the real `Adapter.send()` | the consumption always precedes the newer `send_intent` |
| R13 | verify detects duplicate final consumption | K06 | `duplicate_final_consumption` |
| R14 | ChatGPT → Muse → ChatGPT does not regress | D6, K07, real Chrome `test_c6_second_host_and_two_way_relay` (Linux; CI run 47340730677 at `bb050be`, and re-run locally on the current code) | three correct replies; re-read returns `reply_already_consumed`; no `(type, nonce)` accepted twice. **The relay drives `adapter.py`, not `run.py advance`**; see section 3. No real ChatGPT/Muse acceptance |

Controls in the same file: Candidate 6's adapter must fail K01 and K02; the lock-removed mutation must fail K01 and K02; a **send-path-only** lock removal must fail K09 while K02 still passes (proof that the production caller, not only the test helper, takes the lock). All 14 tests pass (3 consecutive runs).

## 2. Changes for the targeted checks (since `376cc69`)

- `adapter._reply_refusal`: an unreadable ledger returns `ledger_integrity_unknown` (was a misleading `reply_not_linked_to_transaction`; already no content).
- `file_log.verify_log`: an unreadable record is reported (`unreadable_record`, `ok:false`) instead of raising.
- Tests K08–K11 and the send-path mutation; `TestTwoModes` diagnostics (from `9c5ec53`) unchanged.

## 3. Pre-existing defect found while testing R11/R14: `run.py advance` cannot complete a round in native-host mode

`file_log` requires every ledger `nonce` to be unique. `run.py advance` writes the round's message records with a nonce the adapter has already written:

- send side (`--reply-file`): the "sent" message carries the send nonce, already in the `send_intent`;
- read side: the "received" message carries the read nonce, already in the adapter's `read_latest` record.

`advance` therefore raises `ValueError: duplicate nonce` after a confirmed send, and again after a consumed read. The round's message is never written; after the read-side failure the reply is consumed, so the project waits indefinitely. Nothing is resent: the failure is closed, but collaboration stops.

| Package | Send side | Read side |
|---|---|---|
| Candidate 1 (`b156d5b`) | raises | raises |
| Candidate 4 (`88ae202`) | raises | (not run) |
| Candidate 6 (`5cd8cf5`) | raises | raises |
| Candidate 7 working tree | raises | raises |

The code dates from the RC14 v6 baseline (`23c6f06`); Candidate 7 did not introduce it. Reproduction: `experimental/c7-review/advance_send_defect.py`, `advance_read_defect.py` (`<package root>` argument). Not caught before because the tests and the real-Chrome relay drive `adapter.py` directly, and `run.py` tests use `browser_task` mode. Impact: W11 and W14 (relay through `advance`) would fail on the customer machine.

**Proposed fix (not applied; outside the authorized scope):** `experimental/c7-review/run-advance-nonce-proposal.diff`, 2 lines in `orchestrator/run.py`: the message records keep the nonce as `send_nonce` / `read_nonce`. No reader of message-record nonces exists (checked). On a temporary copy, both paths then complete a round. `test_run`, `test_e2e`, `test_file_log`, `test_consumption_race`, `test_executors` and `test_executor_recovery` still pass.

## 4. W1 (closed for remote reproduction, per decision)

The Candidate 6 W1 failure (`test_execute_allowed_with_approval_writes_file`, KeyError `status`, 524/0/1/35, exit 1) stays recorded with root cause unknown. It was not reproduced on GitHub-hosted Windows: 600 isolated runs, 8,090 loaded, 12 full suites. Defender real-time protection was off on those runners; this is noted as a difference, not as a cause. The improved assertions will capture the full subprocess failure if it recurs. Final acceptance runs on the customer machine under its normal security configuration.

Diagnostic branches, kept (not deleted):

| Branch | Commit | Run | Summaries |
|---|---|---|---|
| `diag/rc15-c7-w1` | `ec7d6a32a28b190aa7da030613e626e15665b2a8` | 47332543656 | `experimental/c7-w1-diag/results/w1art-*` |
| `diag/rc15-c7-w1-2` | `8dd7a51adffae1ea7a8482fcd38539e7c914b242` | 47340747211 | `experimental/c7-w1-diag/results/w1art2-*` |

Reproduce: push either branch (workflow `.github/workflows/w1-diag.yml` on that branch), or run `experimental/c7-w1-diag/repro_w1.py --root <release dir> --out <dir>` locally.

## 5. Build status

Not built. The targeted checks pass and the matrix is complete, but section 3 means a Candidate 7 built now would fail W11/W14 on the customer machine. The decision on including the 2-line fix is the user's.
