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
