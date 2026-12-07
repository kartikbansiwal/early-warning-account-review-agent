"""Command line.

    python -m agent review --account ACC209437 [--trace trace.json]
    python -m agent batch --file ids.txt --out results.jsonl
"""
import argparse
import json
import sys
from pathlib import Path

from .loop import review


def main():
    p = argparse.ArgumentParser(prog="agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("review"); r.add_argument("--account", required=True); r.add_argument("--trace")
    b = sub.add_parser("batch"); b.add_argument("--file", required=True); b.add_argument("--out", required=True)
    a = p.parse_args()

    if a.cmd == "review":
        trace = []
        result = review(a.account, trace)
        if a.trace:
            Path(a.trace).write_text(json.dumps(trace, indent=2, default=str))
        print(json.dumps(result, indent=2))
    else:
        ids = [l.strip() for l in Path(a.file).read_text().splitlines() if l.strip()]
        with open(a.out, "w") as fh:
            for i, acct in enumerate(ids, 1):
                try:
                    res = review(acct)
                except Exception as e:  # noqa: BLE001
                    res = {"account_id": acct, "error": f"{type(e).__name__}: {e}"}
                fh.write(json.dumps(res) + "\n"); fh.flush()
                print(f"{i}/{len(ids)} {acct} -> {res.get('action', res.get('error'))}", file=sys.stderr)


if __name__ == "__main__":
    main()
