# RC15 Candidate 6 — fixes, supplementary checks and evidence (cloud, synthetic data)

Build commit `5cd8cf54d96aef7ac9a61f2ae4628fd54d082488`, ZIP `candidate/rc15/rc15-candidate-6-5cd8cf5.zip`, SHA-256 `bdf622835be450123b0d1b3cf8c2fe8751190ab8192a032fc0b6aac6597fa46f` (built twice, byte-identical). Extension 1.0.6, same id, no new permission; Native Host exe unchanged. Nothing here is a Windows real-machine acceptance or a real-site test (W15 U1–U24 and W16 UAT-00..09 in `windows-handoff/CODEX-HANDOFF-6.md`).

## 1. Tests (all synthetic, real processes where a host is involved)

| Set | Content | Candidate 6 | Candidate 5 (positive control) |
|---|---|---|---|
| `tests/grant_pause_harness.js` (background, both sites) | A19-01..08, E1..E9: 18 promoted review checks + 18 supplementary | 36/36 | 8/36 |
| `tests/pause_content_harness.js` (content, ChatGPT and Muse) | P1..P8 + P4b: 3 promoted + 6 supplementary per site | 9/9 + 9/9 | 3/9 + 3/9 |
| `tests/test_host_integrity.py` (real `native_host.py` processes, adapter) | B1..B6, C1..C12, D1..D9, E5: 15 promoted + 13 supplementary | 28/28 | 8/28 |
| existing: background harness, content harness (110), identity mode (20 × 2), C01–C15, native host, adapter tests | unchanged checks | all pass | — |

The reviewed proposal (`experimental/c5-review/candidate-6-proposal.diff`) alone, measured against the supplementary checks: background 24/36 (fails A19-05 missing target, A19-07 one deadline, E5/E6 quick resume, E8 page confirmation, E9 re-grant while paused), content 5/9 (fails P4, P4b, P5, P8), so the supplementary fixes were needed.

## 2. Supplementary checks requested in the approval

| Requirement | Evidence |
|---|---|
| A target chat required; popup re-checks at the click | A19-05 (`target_chat_missing`), A19-06 (`chat_changed`); `popup.js` re-queries the active tab before sending `expected_url` |
| A one deadline for every stage | A19-07: slow first `tabs.get` + slow activate together exceed the 10 s (harness: 400 ms) deadline -> cancelled |
| A switch away and back | A19-08 cancelled (any navigation of the tab ends a pending request) |
| B two real hosts at once | B1 (one dispatch), B2 (8 sends -> 8 dispatches, 8 journal intents) |
| B old host killed / waiting / timeout / reconnect overlap | B4 (kill -9, new host takes over), B5 (holder alive: second exits 3 after the wait, `host_busy`, holder keeps working), B3 (exiting holder + new host: one dispatch) |
| B lock file never removed | B6 (same inode before/after; `FileLock` never unlinks; stale path only reopens and retries the OS lock) |
| B Linux flock / Windows msvcrt.locking | CI core jobs on ubuntu-latest and windows-latest run `test_host_integrity` |
| C repeated restarts after corruption | C7: three restarts with rollback, nothing re-dispatched, quarantine kept |
| C journal lost, recreated, restarted | C8: still untrusted after the new journal |
| C rollback + corruption together | C9 |
| C valid JSON with missing fields | C10 |
| C historical nonce on a new line | C11 (`duplicate_send_nonce`, no nonce field, reconcile -> `sent`), C6 (old line) |
| C crash during repair / quarantine write | C12: leftover `.tmp` and an unreadable quarantine both fail closed |
| D normal ChatGPT <-> Muse alternation | D6 (streaming reads do not consume), real Chrome c6_host relay ChatGPT -> Muse -> ChatGPT |
| D other site / older transaction / consumed / origin | D7, D8 (`reply_already_consumed`), D9 (`reply_site_mismatch`), D1/D3 (`session_id`) |
| E pause then immediate resume | E5 (waiting read), E6 (page answering), P4 (pending send never clicks) |
| E pause notice delayed / resume before stale pause | E8 (`pages_confirmed:false` when the page does not answer), P5 (stale lower epoch ignored) |
| E pause while hashing / waiting for readiness / waiting for the button | P6, E1/E5, P1/P4 |
| E send clicked, receipt pending | P7: outcome reported (`message_sent`/`uncertain`), one click, never resent |
| E re-grant while paused | E9 (`activate` carries `paused:true` and the epoch; commands refused) |
| E command from an older epoch | P8 |

## 3. Positive controls and mutations (`tests/test_authorization_controls.py`, 36 tests, all pass)

- Candidate 3, 4 and 5 code from their ZIPs fail the checks written for their successors (Candidate 5: background A19-01/02/03/04a, E1/E2/E3/E5 on both sites; content P1/P2/P4/P6/P8 on both sites; host and adapter B1, B2, C1, C3, C6, D1, D3, D7).
- New mutations, each caught: M16 first-async cancel check removed (A19-01/02), M17 host lock removed (B1, B2), M18 corrupt journal accepted silently (C10), M19 expiry before history (C5, C6), M20 strict `session_id` removed (D1, D3), M21 stale reply transaction accepted (D7, D5), M22a pre-pause task revived in the background (E5, E6), M22b in the page (P4, P8).
- Defense in depth observed while writing the mutations: removing only `requestLive` (M8) leaves A06/A09 closed by the registration-order check and the page side; A19-07 (shared deadline) still catches it. Removing only the corrupt-record check (M18) leaves C1/C7/C9 closed by the offset-behind-journal cross-check. Removing offset-first and the journal check (M15) leaves the crash replay closed by that same cross-check, so M15 removes all three.

## 4. Real Chrome with synthetic pages (Linux sandbox; CI on Linux and Windows)

`tests/test_authorization_real.py`: 19 tests, all pass.

| Scenario | Result |
|---|---|
| First `tabs.get` of a grant delayed 1.5 s (test copy), user stops meanwhile (ChatGPT, Muse) | `authorization_cancelled`, not authorized, page never armed, reads/hashes 0, read `not_authorized` |
| Same delay, user switches chat (SPA) meanwhile | cancelled (`chat_changed`), the other chat not authorized, nothing typed |
| Send waiting for a late button; pause and resume within ~0.1 s (ChatGPT, Muse) | pause answered with `pages_confirmed:true`; the old send `not_sent` / `paused_by_user`, never typed; a new send afterwards works once |
| Second real `native_host.py` while Chrome's host is connected (Linux) | exit code 3, `host_busy`, nothing dispatched |
| ChatGPT -> Muse -> ChatGPT relay through the real host and adapter (Linux) | three correct replies; reading the same reply again returns `reply_already_consumed`; no `(type, nonce)` accepted twice |
| Candidate 5 code in the same scenario (positive control) | granted after stop; the paused send was typed |
| Candidate 4/5 scenarios kept (host killed mid-send, worker stop, SPA races, delayed receipts) | pass |

## 5. Not verified anywhere yet

- Real ChatGPT and Muse pages (W15 U1–U24, W16 UAT-00..09), by the user in the user's own Chrome.
- Whether Muse can show another chat under the same URL (UAT-06). If it can, Muse stays disabled and Gate A cannot pass.
- Extension reload in real Chrome (UAT-08).
