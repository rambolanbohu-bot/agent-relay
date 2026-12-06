# RC15 Candidate 8 — build, lineage and post-build verification

**Status: CANDIDATE 8 BUILT — READY FOR INDEPENDENT WINDOWS ACCEPTANCE. PRODUCTION RELEASE: HOLD.** Not a release, not Windows-accepted. Nothing merged to `main`, no GitHub Release, no deployment, no public distribution, no real customer browser operation.

## 1. Identity and lineage

| Item | Value |
|---|---|
| Approved source commit (Plus + Business APPROVE PREBUILD) | `d792db57efec7ecc9bc0b8661393edb458db07c6` |
| Build commit | `d792db57efec7ecc9bc0b8661393edb458db07c6` (the same: no packaging metadata change was needed, because the approved tree already carries extension 1.0.8 / `RC15-candidate-8`) |
| Source tree | `git rev-parse d792db5^{tree}` (recorded in `BUILD-INFO-8.json`) |
| Evidence-only commits between source and tools | `133de1c` (pre-build report; changes only `experimental/`) |
| Acceptance-tools commit | the commit that adds this report (see the hand-over); it changes only `candidate/` and `experimental/` |
| Branch | `kiro/rc15-candidate-8` |
| ZIP | `candidate/rc15/rc15-candidate-8-d792db5.zip`, 788,706 bytes, 148 entries |
| ZIP SHA-256 | `0a24f8cf457ef11faed34efa0cbdefc91ce280e8a7de8b047b32dc8b183d90f0` |
| Supersedes (kept unchanged) | `rc15-candidate-7-29e7e78.zip`, `c2c73a5b…0690` |

Lineage: `29e7e78` (Candidate 7 build) → `11d182d` (C7 tools) → `d48d381`, `51f6dca` (gate) → `f7da22f`, `8ebee52` (recovery integrity) → `a1de590` (H07/H08) → **`d792db5`** (event order; approved; **built**) → `133de1c` (report) → tools commit. For every commit after `d792db5`, `git diff d792db5 <commit> -- <package paths>` is empty. The Candidate 7 integrity test `test_candidate_8_build_differs_exactly_by_diff_7_to_8` checks that the files changed between the two build commits are exactly the 18 entries of `DIFF-7-TO-8.txt`.

## 2. Build procedure and environment

```
git clone --no-hardlinks <repository> <isolated dir>/src && cd <isolated dir>/src
git checkout --detach d792db57efec7ecc9bc0b8661393edb458db07c6    # clean: 0 changes
PYTHONDONTWRITEBYTECODE=1 python3 tests/build_dist.py --tree d792db57efec7ecc9bc0b8661393edb458db07c6 --out <dir1> --zip <z1>
PYTHONDONTWRITEBYTECODE=1 python3 tests/build_dist.py --tree d792db57efec7ecc9bc0b8661393edb458db07c6 --out <dir2> --zip <z2>
cmp <z1> <z2>; diff -r <dir1> <dir2>                                # identical
python3 tests/check_package.py --dir <dir1> --zip <z1>               # PASS
```

`build_dist` reads the Git blobs of the given tree, not the working directory, and generates `MANIFEST.json` from the built content. The build ran on Linux 6.1 x86_64 (Kiro sandbox) with Python 3.11.15 and Git 2.50.1.

## 3. Deliverables (`candidate/rc15/` on branch `kiro/rc15-candidate-8`)

| File | Content |
|---|---|
| `rc15-candidate-8-d792db5.zip` | the candidate package |
| `rc15-candidate-8-d792db5.zip.sha256` | `<sha256>  <zip name>` |
| `SHA256SUMS-8.txt` | SHA-256 of the ZIP, `MANIFEST-8.json`, `FILE-LIST-8.txt`, `DIFF-7-TO-8.txt`, `BUILD-INFO-8.json`. It is named `-8` because `candidate/rc15/` already holds the per-candidate files of Candidates 1–7 |
| `MANIFEST-8.json` | byte copy of the `MANIFEST.json` inside the ZIP (147 files, 2,472,615 bytes) |
| `FILE-LIST-8.txt` | path, SHA-256 and size of every packaged file |
| `DIFF-7-TO-8.txt` | 1 added (`tests/test_recovery_gate.py`), 17 changed, 0 removed, against the Candidate 7 ZIP |
| `BUILD-INFO-8.json` | identity, environment, CI, tests in the built directory, extension, approvals, limitations |
| `experimental/windows-handoff/CODEX-HANDOFF-8.md` | the complete Windows acceptance kit (generated from `HANDOFF-HEADER-8.md.tmpl` + `TASKBOOK.md`) |

## 4. Post-build verification

| Check | Result |
|---|---|
| Deterministic rebuild | two builds from the same tree: ZIPs byte-identical, directories identical |
| `check_package` (directory and ZIP) | PASS: required files present (including `tests/test_recovery_gate.py`), EXE hash matches, `MANIFEST.json` matches the package |
| ZIP integrity | `zipfile.testzip()` no error; a clean extraction is byte-identical to the build directory (148 files) |
| Exclusions | no `.git`, `.github`, `.kiro`, `experimental`, `candidate`, `state`, `__pycache__`, `node_modules`, `*.pyc`, `*.jsonl` ledgers, lock files, keys or browser profiles in the ZIP |
| Credential and personal-data scan of every packaged file | 1 hit, a false positive: `tests/test_executors.py` passes the literal string `-----BEGIN RSA PRIVATE KEY-----` to assert that the executor **refuses** credential-like text. It holds no key material and is unchanged from Candidate 7. No user paths, cookies, tokens or session data |
| Extension | version `1.0.8`, `version_name` `RC15-candidate-8`, ID `jeelmedmciafjnfdpnjgbgipplcddhka` (`key` identical to Candidate 7), permissions `nativeMessaging`, `storage`, `tabs`, host permissions `chatgpt.com`, `muse.ai`: no new permission |
| Native Host | exe SHA-256 `0e6a9748…36de` and `native_host.py` identical to Candidate 7; acceptance connection name `com.agentrelay.host.rc15h` |
| Package-to-source consistency | the manifest is generated from the Git tree of `d792db5`; the 7→8 file set equals the Git release-path diff `29e7e78..d792db5` (harness test) |
| Core suite inside the extracted release directory | **579 run, 0 failures, 0 errors, 38 skipped, 0 tracebacks** (batches 28 / 56 / 162 / 333). Skips: 8 need a Git checkout; 21 opt-in real-Chrome tests; 9 positive controls need earlier candidate ZIPs, which are not in a release directory |
| Recovery-gate regression in the release directory | 34 of 35 `test_recovery_gate` tests ok (G01–G14, S01, E01, E02, L01, V01–V12, all 16 mutations); the Candidate 7 positive control is skipped there (no Candidate 7 ZIP) and runs in the source tree and in CI |
| V09/V10, H08 ordering (V08, V11a–c, V12), G07 scope | pass (source tree, release directory, CI) |
| Historical positive controls (source tree) | Candidate 7 control: 13 tests fail on frozen Candidate 7 with their defect markers; Candidate 6 controls (K, A) and Candidate 3–5 controls unchanged |
| Acceptance tools | `test_w_harness.py` 156/156 OK; `run_rc15_tests.py`: rc15-devtools 164 run / 21 skipped PASS, windows-handoff 180 PASS, kiro-poc 23 PASS; real upstream MCP + Linux Chrome: SKIPPED (not configured here); Windows real Chrome: NOT RUN |
| W0 identity (simulated, harness tests) | `candidate8_zip_sha256_ok` and `candidate7_zip_unchanged` … `candidate1_zip_unchanged` all true; `build_commit_in_history`, `package_unchanged_since_build` true; batch `c8-…` |
| Evidence-leak checks | `leakscan` regression tests pass; no evidence directories are committed |
| Handoffs | `CODEX-HANDOFF-8.md` regenerates identically; `CODEX-HANDOFF-1` … `-7` regenerate byte-identically from their frozen task books (`TASKBOOK-7.md` frozen in this commit) |

## 5. The three Candidate 7 identity pins

They are handled by the established candidate-specific procedure, as for every earlier candidate. No assertion was deleted, skipped or weakened.

- **`Candidate7IntegrityTests.test_package_unchanged_since_the_build_commit`** becomes `test_candidate_8_build_differs_exactly_by_diff_7_to_8`. Candidate 7's own pins (ZIP SHA-256, file list, manifest copy, extension 1.0.7, `REQUIRED_FILES_CANDIDATE_7`) stay and still pass independently of Candidate 8. The new `Candidate8IntegrityTests` adds `test_package_unchanged_since_the_build_commit` for Candidate 8, plus manifest copy, identity, permissions and the `SHA256SUMS-8.txt` digests.
- **`test_w0_checks_the_current_candidate_and_every_earlier_one_separately`** now checks `candidate8_zip_sha256_ok` and still requires `candidate7_zip_unchanged`.
- **`test_repository_extension_is_the_current_candidate_extension`** now expects 1.0.8, the current candidate.

## 6. Historical candidate integrity

The SHA-256 of all 40 files in `candidate/rc15/` that existed before this build (the Candidate 1–7 ZIPs, `.sha256` files, manifests, file lists, diffs and build infos, plus the README) was recorded before writing Candidate 8 and checked afterwards: identical. The ZIP hashes pinned in the harness for Candidates 1–7 are verified by W0 and `test_w_harness`. The artifact script refuses to overwrite an existing candidate package. `candidate/rc15/README.md` is the only historical file extended, with a Candidate 8 section appended.

## 7. Test reporting at the approved source commit

These are separate counts, not an all-green claim.

- **CI run 47471309061 at `d792db5`:**
  - 15 product jobs passed on the first attempt.
  - **2 experimental jobs failed** on the 3 Candidate 7 identity pins (documented P2).
  - Windows batch 4: 35/35 `test_recovery_gate` ok.
- **Core tests (source tree):** 587 run, 0 failures, 0 errors, 24 skipped.
- **Controls:** 16 mutations detected; 13 Candidate 7 controls.
- **Not run anywhere so far:** real Windows acceptance (W0–W16), real ChatGPT/Muse, the real-browser recovery gate, and the real-Chrome Native Host scenarios on Windows.

The acceptance-tools commit is expected to make the experimental jobs pass. Its CI result is reported with the hand-over.

## 8. Windows acceptance kit

`experimental/windows-handoff/CODEX-HANDOFF-8.md`, self-contained in Chinese, as for earlier candidates. It covers:

- identity checks: ZIP SHA-256, build commit, the hashes of Candidates 1–7;
- the Candidate 7 → 8 differences;
- the cloud evidence, labelled as not acceptance;
- the previously failed or unexecuted items (section 0.4);
- environment isolation, installation (`$Root\cand8-install`, `com.agentrelay.host.rc15h`, `$Root\cand8-ext`, extension 1.0.8), clean start, rollback and uninstall;
- the execution order and the full W0–W16 matrix, with real Chrome, extension, service-worker and Native Host steps (W3, W4, W8, W9);
- customer-mode W15 U1–U28 (U27–U28: the recovery gate on the real machine) and W16 UAT-00 to UAT-09;
- evidence rules and the report template.

**Previously failed or unexecuted, to be executed from `NOT_RUN` in a new `c8-…` batch:**

| Item | History |
|---|---|
| W1 | last FAIL (Candidate 6, `TestTwoModes`, root cause unknown) |
| W3 | PASS only on Candidate 1; none from Candidate 4 on |
| W4 | never PASS by `w4-gate` |
| W11 | never completed |
| W14 | never completed |

No real-machine item may be marked PASS from simulated harness results or GitHub Actions; the harness refuses `windows_real_chrome` results off Windows.

## 9. Known limitations

- **Not verified with a real browser:** the recovery gate (the tests use a synthetic Native Host); the real-Chrome Native Host scenarios run on Linux only; real ChatGPT/Muse pages, the Muse chat identity (UAT-06) and extension reload in real Chrome (UAT-08) are also unverified.
- **Damaged ledger order:** a ledger whose sequence numbers are damaged cannot be recovered; the project stays paused, by design.
- **Unverifiable sends:** older sends without a content hash cannot be recovered (`unverifiable_confirmed_send`).
- **`record-send`:** `record-send --outcome sent` without `--content-file` blocks the project until the message is recovered.
- **Hand-written legacy messages:** a message without reference fields, written by hand while nothing is open, still counts (legacy).
- **Intermittent test sensitivities, outside the Candidate 8 scope** (both passed on re-run):
  - Candidate 6 mutation M17/B2, seen once in Windows single-process CI at `a1de590`;
  - `test_executor_security` lock contention under the repeat-load job.
- **Candidate 6 W1:** still unresolved; root cause unknown.
- **One Chrome profile:** a single Chrome profile per installation.
- **Executors:** disabled; `poc_verified=false`.
