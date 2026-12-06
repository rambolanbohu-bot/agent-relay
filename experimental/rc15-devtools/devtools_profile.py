r"""Create a disposable Chrome test profile directory for RC15 diagnostics.

    python devtools_profile.py "C:\Users\<you>\agent-relay-test-profile-1"

The directory must not exist or be empty, and must not be inside a real
browser profile location. Sign in only with a TEST account, only to the
chat sites under test. Delete the directory when finished.
"""
import sys

from devtools_session import DevToolsUnavailable, create_dedicated_profile


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        print(create_dedicated_profile(argv[0]))
    except DevToolsUnavailable as error:
        print("refused: " + error.reason)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
