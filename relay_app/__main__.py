"""python -m relay_app [--port 8770] [--data-dir relay_data] [--no-browser]"""
import argparse
import os
import sys

from .server import serve

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="python -m relay_app")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--data-dir", default=os.path.join(REPO, "relay_data"))
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--node", default="node")
    a = ap.parse_args()
    sys.exit(serve(os.path.abspath(a.data_dir), a.port, not a.no_browser, a.node))
