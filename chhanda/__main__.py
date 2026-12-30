"""Scan a line of Bangla verse or read one line at a time from stdin."""

import argparse
import json
import sys

from . import scan, to_annotation


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="chhanda", description=__doc__)
    parser.add_argument("line", nargs="?", help="line to scan (default: read stdin)")
    parser.add_argument("--json", action="store_true", help="print one JSON annotation per line")
    args = parser.parse_args(argv)

    for raw in [args.line] if args.line is not None else sys.stdin:
        line = raw.rstrip("\r\n")
        if not line.strip():
            continue
        if args.json:
            print(json.dumps(to_annotation(line), ensure_ascii=False))
        else:
            print(scan(line).summary())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
