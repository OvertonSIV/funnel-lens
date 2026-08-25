"""Formatters. Every table printed here is rendered from SQL output, not
recomputed in Python — the analysis lives in the queries."""

from __future__ import annotations

import sqlite3

from .db import fetch, run_query
from .generate import CAUSAL_INFLUENCE, POSITION_BIAS

BOLD, DIM, RESET = "\033[1m", "\033[2m", "\033[0m"


def _rule(title: str) -> None:
    print(f"\n{BOLD}{title}{RESET}")
    print("─" * 74)


def funnel(conn: sqlite3.Connection) -> None:
    _rule("FUNNEL — where users are lost")
    rows = run_query(conn, "funnel")
    print(f"  {'step':<16}{'users':>10}{'step rate':>12}{'overall':>10}{'lost here':>12}")
    print("  " + "─" * 60)
    worst, worst_rate = None, 101.0
    for r in rows:
        step_rate = f"{r['step_rate_pct']:.1f}%" if r["step_rate_pct"] is not None else "—"
        print(f"  {r['step']:<16}{r['users_reached']:>10,}{step_rate:>12}"
              f"{r['overall_rate_pct']:>9.1f}%{r['users_lost']:>12,}")
        if r["step_rate_pct"] is not None and r["step_rate_pct"] < worst_rate:
            worst, worst_rate = r["step"], r["step_rate_pct"]
    print(f"\n  {DIM}Worst step-over-step conversion: {worst} at {worst_rate:.1f}%.")
    print(f"  That is the leak worth engineering time, regardless of what the")
    print(f"  overall-rate column says about it.{RESET}")


def cohorts(conn: sqlite3.Connection) -> None:
    _rule("COHORT RETENTION — by signup week")
    rows = run_query(conn, "cohorts")

    grid: dict[int, dict[int, float | None]] = {}
    sizes: dict[int, int] = {}
    for r in rows:
        grid.setdefault(r["cohort_week"], {})[r["week_offset"]] = r["retention_pct"]
        sizes[r["cohort_week"]] = r["cohort_size"]

    offsets = sorted({o for c in grid.values() for o in c})
    header = "".join(f"{'W' + str(o):>7}" for o in offsets)
    print(f"  {'cohort':<9}{'size':>7}  {header}")
    print("  " + "─" * (18 + 7 * len(offsets)))

    for week in sorted(grid)[:12]:
        cells = ""
        for o in offsets:
            v = grid[week].get(o)
            cells += f"{'':>7}" if v is None else f"{v:>6.1f}%"
        print(f"  week {week:<4}{sizes[week]:>7,}  {cells}")

    print(f"\n  {DIM}Blank cells are structurally impossible, not zero — those cohorts")
    print(f"  have not existed long enough to reach that week offset. Rendering")
    print(f"  them as 0% is the most common way a cohort table lies.{RESET}")


def attribution(conn: sqlite3.Connection) -> None:
    _rule("ATTRIBUTION — four models, scored against ground truth")
    rows = run_query(conn, "score_attribution")

    print(f"  {'channel':<17}{'TRUTH':>8}{'first':>8}{'last':>8}{'linear':>8}{'U-shape':>9}")
    print("  " + "─" * 64)
    for r in rows:
        print(f"  {r['channel']:<17}{r['true_pct']:>7.1f}%{r['first_touch_pct']:>7.1f}%"
              f"{r['last_touch_pct']:>7.1f}%{r['linear_pct']:>7.1f}%{r['position_pct']:>8.1f}%")

    print(f"\n  {BOLD}signed error, percentage points (+ means the model over-credits){RESET}")
    print(f"  {'channel':<17}{'first':>10}{'last':>10}{'linear':>10}{'U-shape':>10}")
    print("  " + "─" * 60)
    for r in rows:
        print(f"  {r['channel']:<17}{r['first_touch_err']:>+9.1f}{r['last_touch_err']:>+9.1f}"
              f"{r['linear_err']:>+9.1f}{r['position_err']:>+9.1f}")

    # Mean absolute error per model — the headline scoreboard.
    mae = {m: sum(abs(r[f"{k}_err"]) for r in rows) / len(rows)
           for m, k in [("first-touch", "first_touch"), ("last-touch", "last_touch"),
                        ("linear", "linear"), ("position-based", "position")]}
    ranked = sorted(mae.items(), key=lambda kv: kv[1])

    print(f"\n  {BOLD}mean absolute error — lower is closer to the truth{RESET}")
    print("  " + "─" * 46)
    for i, (model, err) in enumerate(ranked):
        marker = "  <- best" if i == 0 else ("  <- industry default" if model == "last-touch" else "")
        print(f"  {model:<20}{err:>8.2f} pp{marker}")

    best, best_err = ranked[0]
    last_err = mae["last-touch"]
    print(f"\n  {DIM}Last-touch is {last_err / best_err:.1f}x further from the truth than {best}.")
    print(f"  It is also what most marketing dashboards report by default.{RESET}")


def ground_truth_note(conn: sqlite3.Connection) -> None:
    _rule("WHY THE MODELS FAIL — position bias vs. causal influence")
    print(f"  {'channel':<17}{'causes sales':>14}{'mean position':>16}")
    print("  " + "─" * 50)
    for ch in sorted(CAUSAL_INFLUENCE, key=lambda c: -CAUSAL_INFLUENCE[c]):
        pos = POSITION_BIAS[ch]
        where = "early" if pos < 0.4 else ("late" if pos > 0.7 else "middle")
        print(f"  {ch:<17}{CAUSAL_INFLUENCE[ch]:>13.0%}{pos:>12.2f} ({where})")
    print(f"\n  {DIM}Channels that appear late get over-credited by last-touch; channels")
    print(f"  that appear early get over-credited by first-touch. Neither has")
    print(f"  anything to do with whether the channel caused the sale.{RESET}")


def summary(conn: sqlite3.Connection, counts: dict) -> None:
    print(f"\n{BOLD}funnel-lens{RESET}  ·  SQL marketing analytics on a known ground truth")
    print("─" * 74)
    print(f"  {counts['users']:,} users · {counts['sessions']:,} sessions · "
          f"{counts['events']:,} events · {counts['conversions']:,} conversions")
    rate = fetch(conn, "SELECT ROUND(100.0 * (SELECT COUNT(*) FROM ground_truth) "
                       "/ (SELECT COUNT(*) FROM users), 2) AS r")[0]["r"]
    print(f"  overall conversion rate: {rate}%")
