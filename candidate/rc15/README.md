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

- `rc15-candidate-4-99a5e10.zip`: built twice from the fixed commit `99a5e10a6d8a26950b06b4cd63ec331f3d883c06` (branch `kiro/rc15-candidate-4`); both builds were byte-identical.
- `rc15-candidate-4-99a5e10.zip.sha256`: `63c4445586f9ad961e831df28b2c643dc6079e30f1c55567c4ec000ee3c5dbfb`.
- `MANIFEST-4.json` (copy of the ZIP's), `FILE-LIST-4.txt`, `DIFF-3-TO-4.txt` (8 added, 24 changed, 0 removed), `BUILD-INFO-4.json`.
- P0-A and P0-B fixed: explicit user authorization from the extension popup, dormant content script, chat-level grants, verified data boundaries. Extension 1.0.4, same id, no new permission; Native Host exe unchanged. Connection name `com.agentrelay.host.rc15d`.
- Still HOLD: not a release, not Windows-accepted. Executors disabled, `poc_verified=false`. Acceptance task book: `experimental/windows-handoff/CODEX-HANDOFF-4.md`.
