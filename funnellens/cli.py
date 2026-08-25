"""funnel-lens CLI.

    python3 -m funnellens all
    python3 -m funnellens funnel
    python3 -m funnellens cohorts
    python3 -m funnellens attribution
    python3 -m funnellens sql "SELECT channel, COUNT(*) FROM sessions GROUP BY 1"
"""

from __future__ import annotations

import argparse

from .db import build, fetch
from .generate import Config
from . import report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="funnellens", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command",
                   choices=["all", "funnel", "cohorts", "attribution", "truth", "sql"])
    p.add_argument("query", nargs="?", help="raw SQL, for the `sql` command")
    p.add_argument("--users", type=int, default=12_000)
    p.add_argument("--seed", type=int, default=20260825)
    p.add_argument("--db", default=":memory:", help="persist to a file instead of memory")
    args = p.parse_args(argv)

    conn, counts = build(args.db, Config(n_users=args.users, seed=args.seed))

    if args.command == "sql":
        if not args.query:
            p.error("the `sql` command needs a query")
        rows = fetch(conn, args.query)
        if rows:
            print(" | ".join(rows[0].keys()))
            print("-" * 60)
            for r in rows:
                print(" | ".join(str(v) for v in tuple(r)))
        else:
            print("(no rows)")
        return 0

    report.summary(conn, counts)
    if args.command in ("all", "funnel"):
        report.funnel(conn)
    if args.command in ("all", "cohorts"):
        report.cohorts(conn)
    if args.command in ("all", "truth"):
        report.ground_truth_note(conn)
    if args.command in ("all", "attribution"):
        report.attribution(conn)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
