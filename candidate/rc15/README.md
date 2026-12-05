# RC15 candidate artifacts (HOLD, not a release)

- `rc15-candidate-b156d5b.zip`: candidate install package for Windows acceptance testing. Core components only; the executors ship **disabled**.
- `rc15-candidate-b156d5b.zip.sha256`: SHA-256 of the ZIP.
- `FILE-LIST.txt`: every file in the package with SHA-256 and size.
- `BUILD-INFO.json`: source commit, tree, counts, test results, CI reference.
- Not a published release. Not accepted on a user machine. The frozen RC14 v6 ZIP (`81f3505b...`) is not reproduced here.
- Install guide (Chinese): `docs/RC15-CANDIDATE-GUIDE-zh.md` inside the package. Acceptance task book: `experimental/windows-handoff/CODEX-HANDOFF.md` in the repository.

## Candidate 2 (supersedes candidate 1 for acceptance; candidate 1 is kept unchanged)

- `rc15-candidate-2-b032ad3.zip`: built twice from the fixed commit `b032ad3b6e17150f56525dfa425f2f830e2f4501` (branch `kiro/rc15-candidate-2`); both builds were byte-identical.
- `rc15-candidate-2-b032ad3.zip.sha256`: `3ff3a4525a56ef0ec70585059fa7329d28a7d756391f38f596248c85bbfadb83`.
- `FILE-LIST-2.txt`: every file with SHA-256 and size, from the MANIFEST.json inside the ZIP.
- `DIFF-1-TO-2.txt`: file-by-file difference to candidate 1 (10 added, 0 removed, 20 changed).
- `BUILD-INFO-2.json`: build commit and tree, merged fix branches, test and CI results, extension identity (1.0.3, `nativeMessaging`/`storage`/`tabs`), software versions.
- Still HOLD: not a release, not Windows-accepted. Executors disabled, `poc_verified=false`. Acceptance task book: `experimental/windows-handoff/CODEX-HANDOFF-2.md`.

## Candidate 3 (supersedes candidate 2 for acceptance; candidates 1 and 2 are kept unchanged)

- `rc15-candidate-3-2ae459d.zip`: built twice from the fixed commit `2ae459dd64e0eb122ca5931075e8de10877a7522` (branch `kiro/rc15-candidate-3`); both builds were byte-identical.
- `rc15-candidate-3-2ae459d.zip.sha256`: `3784b11b84f05dc7443caf371ed3c754357ad05c4ab1947bff5064eca511b915`.
- `MANIFEST-3.json`: byte-for-byte copy of the MANIFEST.json inside the ZIP. `FILE-LIST-3.txt`: every file with SHA-256 and size.
- `DIFF-2-TO-3.txt`: 5 changed files, nothing added or removed: `install.py`, `uninstall.py` (help text only), `tests/test_console_encoding.py`, `tests/test_health_read_only.py`, `tests/test_executor_supervision.py`. Extension 1.0.3 and the Native Host are byte-identical to candidate 2.
- `BUILD-INFO-3.json`: build commit and tree, fixes, test and CI results, extension identity, connection name `com.agentrelay.host.rc15c`.
- Still HOLD: not a release, not Windows-accepted. Executors disabled, `poc_verified=false`. Acceptance task book: `experimental/windows-handoff/CODEX-HANDOFF-3.md`.

## Candidate 4 (supersedes candidate 3 for acceptance; candidates 1-3 are kept unchanged)

- `rc15-candidate-4-88ae202.zip`: built twice from the fixed commit `88ae202393c086bd68c10ce5e54ada18ad609e95` (branch `kiro/rc15-candidate-4`); both builds were byte-identical.
- `rc15-candidate-4-88ae202.zip.sha256`: `88b2fe9e62f4135c6191ece2f1889d39ccdd67aaed1cb86b5cccb51d4e51b1c0`.
- `MANIFEST-4.json` (copy of the ZIP's), `FILE-LIST-4.txt`, `DIFF-3-TO-4.txt` (8 added, 24 changed, 0 removed), `BUILD-INFO-4.json`.
- P0-A and P0-B fixed: explicit user authorization from the extension popup, dormant content script, chat-level grants, verified data boundaries. Extension 1.0.4, same id, no new permission; Native Host exe unchanged. Connection name `com.agentrelay.host.rc15d`.
- Still HOLD: not a release, not Windows-accepted. Executors disabled, `poc_verified=false`. Acceptance task book: `experimental/windows-handoff/CODEX-HANDOFF-4.md`.

## Candidate 5 (supersedes candidate 4 for acceptance; candidates 1-4 are kept unchanged)

- `rc15-candidate-5-bf0f63d.zip`: built twice from the fixed commit `bf0f63d7f7bf2c721f5cd01f79a7be6e6e2acc79` (branch `kiro/rc15-candidate-5`); both builds were byte-identical.
- `rc15-candidate-5-bf0f63d.zip.sha256`: `2bc51a1e10b488509f2736e5dd5925e9bc3ec2415d9a31be8e53363ff9b2b53e`.
- `MANIFEST-5.json` (copy of the ZIP's), `FILE-LIST-5.txt`, `DIFF-4-TO-5.txt` (2 added, 26 changed, 0 removed), `BUILD-INFO-5.json`.
- Fixes the three P0 defects of the candidate-4 Windows safety pre-check: late grant after stop/revoke (grant request lifecycle, two-phase activate/commit), reads racing an SPA chat switch (live chat identity in the content script and the background), native host replay (per-process request table, consumption per protocol slot, durable dispatch before forwarding, command expiry). Extension 1.0.5, same id, no new permission; Native Host exe unchanged. Connection name `com.agentrelay.host.rc15e`.
- The first candidate-5 build `bfdb822` (ZIP `686e1973…b429`) failed the real-Chrome CI job (CRLF test anchors), was never committed here and never handed over.
- Still HOLD: not a release, not Windows-accepted. Executors disabled, `poc_verified=false`. Acceptance task book: `experimental/windows-handoff/CODEX-HANDOFF-5.md`.

## Candidate 6 (supersedes candidate 5 for acceptance; candidates 1-5 are kept unchanged)

- `rc15-candidate-6-5cd8cf5.zip`: built twice from the fixed commit `5cd8cf54d96aef7ac9a61f2ae4628fd54d082488` (branch `kiro/rc15-candidate-6`); both builds were byte-identical.
- `rc15-candidate-6-5cd8cf5.zip.sha256`: `bdf622835be450123b0d1b3cf8c2fe8751190ab8192a032fc0b6aac6597fa46f`.
- `MANIFEST-6.json` (copy of the ZIP's), `FILE-LIST-6.txt`, `DIFF-5-TO-6.txt` (4 added, 23 changed, 0 removed), `BUILD-INFO-6.json`.
- Fixes the five release blockers of the candidate-5 review: first async grant boundary, Native Host process exclusivity, dispatch-history quarantine, current-transaction binding of page data, pause epochs. Extension 1.0.6, same id, no new permission; Native Host exe unchanged. Connection name `com.agentrelay.host.rc15f`.
- The first candidate-6 build `b9a9aa2` (ZIP `4ebe2786…6d6f`) failed one Windows CI job (test timing in C09), was never committed here and never handed over.
- Still HOLD: not a release, not Windows-accepted. Executors disabled, `poc_verified=false`. Acceptance task book: `experimental/windows-handoff/CODEX-HANDOFF-6.md`.

## Candidate 7 (supersedes candidate 6 for acceptance; candidates 1-6 are kept unchanged)

- `rc15-candidate-7-29e7e78.zip`: built twice from the fixed commit `29e7e78ffdd38fb163f8df69062c1269491c4707` (branch `kiro/rc15-candidate-7`); both builds were byte-identical.
- `rc15-candidate-7-29e7e78.zip.sha256`: `c2c73a5b6ff5932e157e79303d62abed32508aa432e14c8d95c6f59a51380690`.
- `MANIFEST-7.json` (copy of the ZIP's), `FILE-LIST-7.txt`, `DIFF-6-TO-7.txt` (2 added, 17 changed, 0 removed), `BUILD-INFO-7.json`.
- Fixes the candidate-6 audit finding (a final reply consumed twice by concurrent reads: one transaction lock for the check and the durable consumption record, also taken by sends) and `run.py advance` in native-host mode (duplicate nonce on both sides since RC14 v6; streaming replies, identical reply text, crash after consumption). Extension 1.0.7, same id, no new permission; Native Host exe and `native_host.py` unchanged. Connection name `com.agentrelay.host.rc15g`.
- Candidate 6's Windows W1 failure stays recorded (root cause unknown, not reproduced on GitHub Windows runners).
- Still HOLD: not a release, not Windows-accepted. Executors disabled, `poc_verified=false`. Acceptance task book: `experimental/windows-handoff/CODEX-HANDOFF-7.md`.

## Candidate 8 (supersedes candidate 7 for acceptance; candidates 1-7 are kept unchanged)

- `rc15-candidate-8-d792db5.zip`: built twice from the approved source commit `d792db57efec7ecc9bc0b8661393edb458db07c6` (branch `kiro/rc15-candidate-8`; approved by ChatGPT Plus and ChatGPT Business); both builds were byte-identical. No packaging metadata change: build commit = approved source commit.
- `rc15-candidate-8-d792db5.zip.sha256`: `0a24f8cf457ef11faed34efa0cbdefc91ce280e8a7de8b047b32dc8b183d90f0`. `SHA256SUMS-8.txt` covers the ZIP and the four files below.
- `MANIFEST-8.json` (copy of the ZIP's), `FILE-LIST-8.txt`, `DIFF-7-TO-8.txt` (1 added, 17 changed, 0 removed), `BUILD-INFO-8.json`.
- Fixes the candidate-7 recovery bypasses: a project-wide recovery gate enforced at every advance, send, read and resume entry point; validated, ordered, operator-controlled recovery (`run.py recover`). Extension 1.0.8, same id, no new permission; Native Host exe and `native_host.py` unchanged. Connection name `com.agentrelay.host.rc15h`.
- Status: built, ready for independent Windows acceptance. HOLD: not a release, not Windows-accepted. Executors disabled, `poc_verified=false`. Acceptance kit: `experimental/windows-handoff/CODEX-HANDOFF-8.md`; build report: `experimental/RC15-CANDIDATE-8-BUILD-REPORT.md`.
