"""Test suite for funnel-lens.

The interesting tests here are not "does the SQL run" — they are invariants
that would have caught the two bugs found while building this:

  * purchase events leaking to non-converting users, which silently pushed
    every attribution model's credit past 100%
  * touchpoints packed too tightly in time, which made the cohort table die
    at week 2 and look like a retention collapse

Both now have a regression test below.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from funnellens import CAUSAL_INFLUENCE, POSITION_BIAS, Config, build, fetch, run_query


@pytest.fixture(scope="module")
def db():
    conn, counts = build(":memory:", Config(n_users=6_000, seed=1234))
    return conn, counts


# ------------------------------------------------------------------ schema
class TestSchema:
    def test_all_tables_populated(self, db):
        conn, counts = db
        for table in ("users", "sessions", "events", "ground_truth"):
            n = fetch(conn, f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]
            assert n > 0, f"{table} is empty"

    def test_referential_integrity(self, db):
        conn, _ = db
        orphans = fetch(conn, """
            SELECT COUNT(*) AS n FROM sessions s
            LEFT JOIN users u ON u.user_id = s.user_id WHERE u.user_id IS NULL
        """)[0]["n"]
        assert orphans == 0

    def test_deterministic_under_seed(self):
        a, ca = build(":memory:", Config(n_users=1_000, seed=99))
        b, cb = build(":memory:", Config(n_users=1_000, seed=99))
        assert ca == cb
        qa = fetch(a, "SELECT channel, COUNT(*) c FROM sessions GROUP BY 1 ORDER BY 1")
        qb = fetch(b, "SELECT channel, COUNT(*) c FROM sessions GROUP BY 1 ORDER BY 1")
        assert [tuple(r) for r in qa] == [tuple(r) for r in qb]


# ------------------------------------------------- REGRESSION: purchase leak
class TestPurchaseIntegrity:
    def test_purchase_count_equals_ground_truth_count(self, db):
        """The bug this catches: non-converters emitting purchase events.

        When that happened, the attribution denominator (ground_truth) and the
        numerator (users with a purchase event) diverged, and every model's
        credit summed to roughly 156% instead of 100%. Nothing raised an error
        — the numbers were simply wrong.
        """
        conn, _ = db
        purchasers = fetch(conn, """
            SELECT COUNT(DISTINCT user_id) AS n FROM events WHERE event_type = 'purchase'
        """)[0]["n"]
        truth = fetch(conn, "SELECT COUNT(*) AS n FROM ground_truth")[0]["n"]
        assert purchasers == truth

    def test_every_purchaser_has_a_causal_channel(self, db):
        conn, _ = db
        missing = fetch(conn, """
            SELECT COUNT(DISTINCT e.user_id) AS n
            FROM events e
            LEFT JOIN ground_truth g ON g.user_id = e.user_id
            WHERE e.event_type = 'purchase' AND g.user_id IS NULL
        """)[0]["n"]
        assert missing == 0

    def test_purchase_only_on_last_touch_session(self, db):
        conn, _ = db
        bad = fetch(conn, """
            SELECT COUNT(*) AS n FROM events e
            JOIN sessions s ON s.session_id = e.session_id
            WHERE e.event_type = 'purchase' AND s.is_last_touch = 0
        """)[0]["n"]
        assert bad == 0


# ------------------------------------------------------------------ funnel
class TestFunnel:
    def test_monotonically_narrowing(self, db):
        conn, _ = db
        rows = run_query(conn, "funnel")
        counts = [r["users_reached"] for r in rows]
        assert counts == sorted(counts, reverse=True), "funnel widened at some step"

    def test_first_step_is_hundred_percent(self, db):
        conn, _ = db
        assert run_query(conn, "funnel")[0]["overall_rate_pct"] == pytest.approx(100.0)

    def test_rates_are_valid_percentages(self, db):
        conn, _ = db
        for r in run_query(conn, "funnel"):
            if r["step_rate_pct"] is not None:
                assert 0.0 <= r["step_rate_pct"] <= 100.0
            assert 0.0 <= r["overall_rate_pct"] <= 100.0

    def test_users_lost_reconciles(self, db):
        conn, _ = db
        rows = run_query(conn, "funnel")
        for prev, cur in zip(rows, rows[1:]):
            assert cur["users_lost"] == prev["users_reached"] - cur["users_reached"]


# --------------------------------------------- REGRESSION: cohort maturity
class TestCohorts:
    def test_week_zero_is_always_full(self, db):
        conn, _ = db
        for r in run_query(conn, "cohorts"):
            if r["week_offset"] == 0 and r["retention_pct"] is not None:
                assert r["retention_pct"] == pytest.approx(100.0)

    def test_retention_reaches_beyond_week_two(self, db):
        """The bug this catches: touchpoints packed into days rather than weeks.

        Retention died at W2 — not because users churned, but because the
        generator never gave anyone a session later than that. A cohort table
        that stops at W2 looks like a catastrophe and is actually an artifact.
        """
        conn, _ = db
        max_offset = max(r["week_offset"] for r in run_query(conn, "cohorts"))
        assert max_offset >= 5, f"retention only reaches W{max_offset}"

    def test_retention_decays(self, db):
        conn, _ = db
        by_offset: dict[int, list[float]] = {}
        for r in run_query(conn, "cohorts"):
            if r["retention_pct"] is not None:
                by_offset.setdefault(r["week_offset"], []).append(r["retention_pct"])
        means = [sum(v) / len(v) for _, v in sorted(by_offset.items())]
        assert means == sorted(means, reverse=True), "retention increased over time"

    def test_immature_cells_are_null_not_zero(self, db):
        """A cohort that has not aged into a week must be NULL, never 0.0."""
        conn, _ = db
        rows = run_query(conn, "cohorts")
        latest = max(r["cohort_week"] for r in rows)
        for r in rows:
            if r["cohort_week"] + r["week_offset"] > latest:
                assert r["retention_pct"] is None


# ------------------------------------------------------------- attribution
class TestAttribution:
    MODELS = ["first_touch", "last_touch", "linear", "position"]

    def test_every_model_sums_to_one_hundred(self, db):
        conn, _ = db
        rows = run_query(conn, "score_attribution")
        for model in self.MODELS:
            total = sum(r[f"{model}_pct"] for r in rows)
            assert total == pytest.approx(100.0, abs=0.5), f"{model} sums to {total}"

    def test_truth_sums_to_one_hundred(self, db):
        conn, _ = db
        total = sum(r["true_pct"] for r in run_query(conn, "score_attribution"))
        assert total == pytest.approx(100.0, abs=0.5)

    def test_all_channels_present(self, db):
        conn, _ = db
        found = {r["channel"] for r in run_query(conn, "score_attribution")}
        assert found == set(CAUSAL_INFLUENCE)

    def test_ground_truth_recovers_the_configured_distribution(self, db):
        """The generator must actually produce the causal split it claims to."""
        conn, _ = db
        for r in run_query(conn, "score_attribution"):
            expected = CAUSAL_INFLUENCE[r["channel"]] * 100
            assert r["true_pct"] == pytest.approx(expected, abs=2.5)

    def test_last_touch_overcredits_late_channels(self, db):
        """The core finding, asserted rather than asserted-in-prose.

        `direct` has a mean journey position of 0.92 — it is nearly always the
        final touch. Last-touch attribution should therefore over-credit it,
        and by a wide margin.
        """
        conn, _ = db
        rows = {r["channel"]: r for r in run_query(conn, "score_attribution")}
        assert POSITION_BIAS["direct"] > 0.8
        assert rows["direct"]["last_touch_err"] > 10.0

    def test_first_touch_overcredits_early_channels(self, db):
        conn, _ = db
        rows = {r["channel"]: r for r in run_query(conn, "score_attribution")}
        assert POSITION_BIAS["social"] < 0.3
        assert rows["social"]["first_touch_err"] > 10.0

    def test_linear_beats_last_touch(self, db):
        """Linear should be closer to the truth than the industry default."""
        conn, _ = db
        rows = run_query(conn, "score_attribution")
        mae = lambda k: sum(abs(r[f"{k}_err"]) for r in rows) / len(rows)
        assert mae("linear") < mae("last_touch")
        assert mae("position") < mae("last_touch")
