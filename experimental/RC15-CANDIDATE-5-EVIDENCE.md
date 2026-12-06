# RC15 Candidate 5 — reproduction, fix and control evidence (cloud, synthetic data)

All results below were measured in the Linux sandbox and in GitHub Actions with synthetic pages and synthetic text. None of it is a Windows real-machine acceptance or a real-site test; those are W15 and W16 in `windows-handoff/CODEX-HANDOFF-5.md`.

Build commit `bf0f63d7f7bf2c721f5cd01f79a7be6e6e2acc79`, ZIP `candidate/rc15/rc15-candidate-5-bf0f63d.zip`, SHA-256 `2bc51a1e10b488509f2736e5dd5925e9bc3ec2415d9a31be8e53363ff9b2b53e` (built twice, byte-identical). Positive controls take Candidate 4's code from `candidate/rc15/rc15-candidate-4-88ae202.zip`.

## 1. Offset crash replay (the extra risk): reproduced on Candidate 4, closed in Candidate 5

Method (`tests/test_host_replay.py`, C09): one inbox append holds two sends: a small one (`s-c09a`) and a 300 KB one (`s-c09b`). The test reads `s-c09a` completely from the host's stdout, then reads only the 4-byte header of `s-c09b`, so the host blocks inside that write. The host is killed (`SIGKILL` / `TerminateProcess`) and restarted on the same state directory, and every message it forwards in the next 3 s is recorded.

| Host | Forwarded again after restart | Result |
|---|---|---|
| Candidate 4 `native_host.py` | `s-c09a`, `s-c09b` | **reproduced**: the already-forwarded send and the interrupted one were both dispatched again (offset saved only after the whole batch) |
| Candidate 5 `native_host.py` | nothing | fixed: the offset is fsynced (and each send journalled in `dispatch.jsonl`) before the command leaves the host |

With the offset write removed again but the journal kept, C09 still passes (the journal refuses the duplicate send nonce); the mutation test M15 therefore removes both guards.

## 2. Positive control: Candidate 4 against the Candidate 5 tests

| Matrix | Candidate 4 result | Candidate 5 result |
|---|---|---|
| C01–C15 (real host processes) | 14 of 15 fail; C05 (result type must match the command) passes because Candidate 4 already had it | 15/15 pass |
| A01–A10 × ChatGPT, Muse (background harness) | all 20 fail; A02: after stop, the late `activate` answer armed the page with the grant | 20/20 pass |
| L2 result after an unannounced SPA switch (both sites) | fail: the read result was relayed with the other chat's text | pass (`chat_identity_changed`, no content) |
| B01–B12 × ChatGPT, Muse (content harness) | all 24 fail; B00 control passes | 24/24 + B00 pass |
| AP1–AP4 × both sites (page side of the lifecycle) | all fail | pass |
| Real Chrome, synthetic pages (`AUTH_ONLY=c5_lifecycle` with Candidate 4's background.js/content.js) | the late activate answer still armed the page after stop | candidate 5: cancelled, nothing armed, read `not_authorized` |

## 3. Mutations (each re-introduces one defect into a copy of Candidate 5; the named checks must fail)

| Mutation | Caught by |
|---|---|
| M8 cancel check removed (`requestLive` always true) | A06, A09 on both sites. A02/A03 stay closed even then: the page disarms on `deactivate` and refuses the commit (defense in depth) |
| M9 late grant writing restored | A02 ChatGPT, A03 Muse, A05 ChatGPT |
| M10 live identity check removed (content) | B01, B03, B07, B09 on both sites |
| M11 navigation events alone (no live re-check before relaying) | L2 on both sites |
| M12 consumption check removed | C03, C04, C08 |
| M13 acceptance from the historical inbox restored | C01, C02 |
| M14 stale-command check removed | C11 |
| M15 dispatch persistence guard removed (offset after batch + no journal check) | C09 |

Candidate 4's mutations M1–M7 still run against Candidate 5 (three anchors updated for the new code).

## 4. Real Chrome with synthetic pages (Linux sandbox and GitHub Actions, both OSes)

| Scenario | Result |
|---|---|
| Delayed `activate` answer, user stops meanwhile (ChatGPT, Muse) | popup gets `authorization_cancelled`; status not authorized, not pending; page not armed; read `not_authorized`; nothing typed; reads and hashes 0 |
| `activate` message delivered 1.5 s late (ChatGPT) | refused by the page as a dead grant (`dead_grant_refused` = 1, activations 0) |
| SPA switch racing an in-flight read, background navigation listener disabled in the test copy (ChatGPT, Muse) | control read on the same chat works; the raced read returns `chat_identity_changed` without content; no `SYNTH-` text in any envelope; activation ended, `identity_mismatch` counted |
| Native host killed while a send waits for confirmation (Linux) | extension restarted the host (new pid); the late `send_result` reached the new process and was refused (`no_forwarded_command`); adapter result UNCERTAIN; the message appears once on the page and is never resent; no `(type, nonce)` accepted twice; journal nonces unique |
| Real service-worker stop (`ServiceWorker.stopAllWorkers` from the popup page, no debugger on the worker) | host process restarted with the worker; the grant was restored only after re-verification; the next send succeeded |
| Extension reload | **not verifiable here**: after `chrome.runtime.reload()` the pipe-installed test extension's pages are blocked (`ERR_BLOCKED_BY_CLIENT`) and the host is not restarted. Observed: the next send was never dispatched and nothing was typed. Covered in simulation; real verification is UAT-08 |
| Browser restart (Candidate 4 test T21) | no authorization survives |

## 5. Not verified anywhere yet (needs the user and Codex on the real sites)

- Real ChatGPT and Muse pages (W15 U1–U18, W16 UAT-00 to UAT-09).
- Whether Muse can show another chat under the same URL (UAT-06). If it can, Muse stays disabled.
- Extension reload in real Chrome (UAT-08).
