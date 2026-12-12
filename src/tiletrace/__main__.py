"""Run the TileTrace CLI or HTTP station."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

from tiletrace.api import serve
from tiletrace.replay.courses import demo
from tiletrace.replay.measure import bench, fuzz
from tiletrace.wire import canonical
from tiletrace.workbench import Workbench


def payload(text):
    if text == "-":
        return json.load(sys.stdin)
    if text.startswith("@"):
        return json.loads(Path(text[1:]).read_text(encoding="utf-8"))
    return json.loads(text)


def arguments(argv):
    parser = argparse.ArgumentParser(prog="tiletrace")
    parser.add_argument("--db", default=os.environ.get("TILETRACE_DB", "tiletrace.sqlite"))
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("demo")
    server = subs.add_parser("serve")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=25020)
    run = subs.add_parser("op")
    run.add_argument("action")
    run.add_argument("body")
    measurement = subs.add_parser("bench")
    measurement.add_argument("--frames", type=int, default=160)
    measurement.add_argument("--repeats", type=int, default=7)
    measurement.add_argument("--seed", type=int, default=4223)
    random = subs.add_parser("fuzz")
    random.add_argument("--frames", type=int, default=31)
    random.add_argument("--rounds", type=int, default=12)
    random.add_argument("--seed", type=int, default=903)
    return parser.parse_args(argv)


def main(argv=None):
    args = arguments(argv)
    try:
        if args.command == "demo":
            result = demo()
        elif args.command == "bench":
            result = bench(args.frames, args.repeats, args.seed)
        elif args.command == "fuzz":
            result = fuzz(args.frames, args.rounds, args.seed)
        elif args.command == "op":
            result = Workbench(args.db).execute(args.action, payload(args.body))
        else:
            if not 1 <= args.port <= 65535:
                raise ValueError("port must be 1..65535")
            serve(Workbench(args.db), args.host, args.port)
            return 0
        print(canonical(result))
        return 0
    except (ValueError, OSError, sqlite3.Error) as error:
        print(canonical({"error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
