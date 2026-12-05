#!/usr/bin/env python3
"""Agent Relay Skill v1.0.0-rc4 — automated test suite runner (run_tests.py).

Runs every test module in this directory (file_log, watchdog, locking,
approvals, relay client vs the local stub, native host round trip,
extension syntax, run.py smoke + two-mode split, local approval page
live server, installer/uninstaller with a fake registry, pre-delivery
package check) plus a py_compile check over all Python files in the
package. Prints the raw results and writes them to
tests/test-output-rc4.txt (full run) or
tests/test-output-rc4-batch-N.txt (one batch). The raw output is also
embedded in tests/TEST-RECORDS-v4.md (the human-readable test record).

RC4: the suite is split into batches (ChatGPT's independent re-run of
the 88-test RC3 suite timed out). Each batch finishes in a short time
and writes its own raw output. The full run still works with no
--batch flag.

Usage:
    python3 tests/run_tests.py [--output tests/test-output-rc4.txt]
    python3 tests/run_tests.py --batch 1   # batch 1 only
    python3 tests/run_tests.py --batch 2   # batch 2 only
    python3 tests/run_tests.py --batch 3   # batch 3 only
    python3 tests/run_tests.py --list-batches
    python3 tests/run_tests.py --suite core          # batches 1-4 (default scope)
    python3 tests/run_tests.py --suite experimental  # experimental/ (Git source only)

Suites: "core" = shipped code, runs anywhere (Git checkout or release dir).
"experimental" = RC15 DevTools/diagnostic work under experimental/, never
shipped. Real-environment tests (real Chrome, Windows, live Kiro) are not
part of either suite: see experimental/WINDOWS-ACCEPTANCE-TASKS.md.

Exit code: 0 only when every test in the selected scope passes.
"""

import argparse
import compileall
import faulthandler
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)

# Batches are balanced by runtime so each one finishes quickly on its
# own (an independent re-run of the whole suite timed out in RC3).
BATCHES = {
    "1": ["test_file_log", "test_watchdog", "test_locking",
          "test_relay_client"],
    "2": ["test_approvals", "test_local_page", "test_run"],
    "3": ["test_native_host", "test_extension_syntax", "test_install",
          "test_check_package", "test_adapter_nonce", "test_content_js",
          "test_background_js", "test_background_reconnect", "test_background_reconnect_real", "test_health_read_only", "test_verify_manifest",
          "test_author_boundary",
          "test_e2e", "test_release_gate",
          # HOTFIX 5 (P1/P2): BAT CMD-parse safety + adapter
          # late-receipt reconciliation.
          "test_bat_cmd_safety", "test_adapter_late_receipt",
          # HOTFIX 6 (P1/B2/B3/B4): the Python E2E stage machine +
          # adapter collect_dom / diagnostics passthrough.
          "test_e2e_runner", "test_adapter_collect_dom",
          # RC15 candidate 2 (W1): one test damaged the env later tests inherit.
          "test_env_isolation"],
    # RC15 (core): modules that existed but were in no batch, the harness
    # wrappers, the executor stack (disabled by default) and release tooling.
    "4": ["test_rc14_rich_editor", "test_adapter_cli_encoding", "test_rc14_harnesses",
          "test_executors", "test_executor_dispatch", "test_executor_registry",
          "test_executor_supervision", "test_executor_security", "test_executor_recovery", "test_branch_protection", "test_build_dist", "test_console_encoding", "test_hang_watchdog",
          # RC15 candidate 4: authorization positive control + mutations, real Chrome (opt-in).
          "test_authorization_controls", "test_authorization_real",
          # RC15 candidate 5: transaction replay (real host processes), live chat identity.
          "test_host_replay", "test_live_identity",
          # RC15 candidate 6: grant lifecycle/pause epochs, host exclusivity and history integrity.
          "test_grant_pause", "test_host_integrity",
          # RC15 candidate 7: one consumption of a final reply under concurrency;
          # run.py advance end to end in native-host mode.
          "test_consumption_race", "test_advance_native",
          # RC15 candidate 8: the project-wide recovery gate.
          "test_recovery_gate"],
}
TEST_MODULES = [name for batch in BATCHES.values() for name in batch]


def arm_hang_watchdog(default_seconds=1800):
    """Abort the whole run with every thread's stack if it exceeds the limit.
    A hung test then ends the job fast and shows exactly where it is stuck
    (no test is skipped or weakened). AGENT_RELAY_TEST_HANG_SECONDS overrides;
    0 disables."""
    try:
        seconds = int(os.environ.get("AGENT_RELAY_TEST_HANG_SECONDS", default_seconds))
    except ValueError:
        seconds = default_seconds
    if seconds > 0:
        faulthandler.dump_traceback_later(seconds, exit=True)
    return seconds


def compile_check():
    """py_compile every .py file in the package (excluding test outputs)."""
    ok = compileall.compile_dir(PKG, quiet=1, force=True)
    return bool(ok)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Agent Relay RC4 test suite")
    parser.add_argument("--output", default=None,
                        help="raw output file (default: "
                             "test-output-rc4.txt, or "
                             "test-output-rc4-batch-N.txt with --batch)")
    parser.add_argument("--batch", default=None, choices=list(BATCHES),
                        help="run one batch only (1, 2 or 3)")
    parser.add_argument("--suite", default=None, choices=["core", "experimental"],
                        help="core = batches 1-4; experimental = experimental/ suites")
    parser.add_argument("--list-batches", action="store_true",
                        help="list the batches and exit")
    args = parser.parse_args(argv)

    if args.list_batches:
        for key in sorted(BATCHES):
            print(f"batch {key}: {', '.join(BATCHES[key])}")
        return 0

    arm_hang_watchdog()
    if args.suite == "experimental":
        runner = os.path.join(PKG, "experimental", "run_rc15_tests.py")
        if not os.path.isfile(runner):
            print("experimental suite not present (release directories do not ship it)")
            return 0
        import subprocess
        return subprocess.run([sys.executable, runner]).returncode
    if args.batch:
        modules = BATCHES[args.batch]
        scope = f"batch {args.batch} ({', '.join(modules)})"
        default_output = os.path.join(
            HERE, f"test-output-rc4-batch-{args.batch}.txt")
    else:
        modules = TEST_MODULES
        scope = "full suite"
        default_output = os.path.join(HERE, "test-output-rc4.txt")
    output = args.output or default_output

    buf = io.StringIO()
    buf.write("Agent Relay Skill v1.0.0-rc4 — automated test suite\n")
    buf.write("=" * 60 + "\n")
    buf.write(f"Scope: {scope}\n\n")

    buf.write("[1/2] py_compile all Python files in the package\n")
    compiled = compile_check()
    buf.write(f"py_compile: {'PASS' if compiled else 'FAIL'}\n\n")
    if not compiled:
        buf.write("ABORTED: Python files do not compile.\n")
        _finish(buf, output, ok=False)
        return 1

    buf.write("[2/2] unittest suite\n")
    sys.path.insert(0, HERE)
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for name in modules:
        suite.addTests(loader.loadTestsFromName(name))
    # AGENT_RELAY_TEST_LIVE=1 streams each test name to stderr as it starts, so a
    # hang in CI shows which test it is (the default buffers until the end).
    live = os.environ.get("AGENT_RELAY_TEST_LIVE") == "1"
    stream = sys.stderr if live else io.StringIO()
    runner = unittest.TextTestRunner(stream=stream, verbosity=2)
    result = runner.run(suite)
    buf.write("(live output streamed to stderr)\n" if live else stream.getvalue())
    buf.write("\n")
    buf.write(f"Tests run: {result.testsRun}, "
              f"failures: {len(result.failures)}, "
              f"errors: {len(result.errors)}, "
              f"skipped: {len(result.skipped)}\n")
    ok = result.wasSuccessful()
    buf.write(f"SUITE: {'PASS' if ok else 'FAIL'}\n")
    _finish(buf, output, ok=ok)
    return 0 if ok else 1


def _finish(buf, output_path, ok):
    text = buf.getvalue()
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(text)
    print(text, end="")
    print(f"\nRaw output written to: {output_path}")


if __name__ == "__main__":
    sys.exit(main())
