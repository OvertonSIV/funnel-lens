"""Synthetic e-commerce event generator with a KNOWN ground truth.

## Why synthetic data is the method here, not a shortcut

Every marketing attribution model — first-touch, last-touch, linear — assigns
credit for a conversion to the channels a user touched on the way to it. They
routinely disagree, sometimes by a factor of two on the same data. The usual
argument about which is right is unresolvable, because on real data **nobody
knows which channel actually caused the purchase.** The ground truth is not
merely unmeasured; it is unmeasurable.

So this generator inverts the problem. Each conversion is assigned a true
causal channel drawn from a distribution I control. The touchpoint journey is
then built around it with realistic positional bias — discovery channels land
early, brand and retargeting channels land late. The attribution models are
run against the observable journey, and their output is compared to the truth
they cannot see.

That turns "which model is right" from an opinion into a measurement.

## The two distributions

`CAUSAL_INFLUENCE` is the truth: how often each channel is the real reason a
purchase happened.

`POSITION_BIAS` is what makes the models fail: where in a journey each channel
tends to appear. `direct` and `paid_search` cluster at the end — a user
searches the brand name or clicks a retargeting ad immediately before buying —
which is exactly the bias last-touch attribution cannot see past.

The gap between those two tables is the entire finding.
"""

from __future__ import annotations

import random
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta

__all__ = ["generate", "CAUSAL_INFLUENCE", "POSITION_BIAS", "CHANNELS"]

CHANNELS = ["organic_search", "paid_search", "email", "social", "direct", "referral"]

# Ground truth: probability this channel is the real cause of a conversion.
CAUSAL_INFLUENCE = {
    "organic_search": 0.28,
    "email":          0.22,
    "paid_search":    0.18,
    "direct":         0.14,
    "social":         0.12,
    "referral":       0.06,
}

# Positional tendency: mean position in the journey, 0.0 = always first,
# 1.0 = always last. This is the distortion the models trip over.
POSITION_BIAS = {
    "social":         0.15,   # discovery — people find you here
    "organic_search": 0.35,
    "referral":       0.40,
    "email":          0.55,   # nurture — sits in the middle
    "paid_search":    0.80,   # retargeting — fires late
    "direct":         0.92,   # brand-name lookup, almost always last
}

# How often each channel shows up at all, independent of cause.
TOUCH_FREQUENCY = {
    "organic_search": 0.22,
    "paid_search":    0.20,
    "direct":         0.20,
    "email":          0.16,
    "social":         0.15,
    "referral":       0.07,
}

# Funnel step-through rates, applied per session.
STEP_RATES = {
    "product_view": 0.62,
    "add_to_cart":  0.34,
    "checkout":     0.55,
    "purchase":     0.71,
}

# Per-channel multiplier on purchase propensity — traffic quality differs.
CHANNEL_QUALITY = {
    "email":          1.35,
    "organic_search": 1.10,
    "referral":       1.05,
    "direct":         1.00,
    "paid_search":    0.82,
    "social":         0.70,
}

START_DATE = date(2026, 1, 5)   # a Monday
N_WEEKS = 26


@dataclass
class Config:
    n_users: int = 12_000
    seed: int = 20260825


def _weighted(rng: random.Random, weights: dict[str, float]) -> str:
    return rng.choices(list(weights), weights=list(weights.values()), k=1)[0]


def _build_journey(rng: random.Random, causal_channel: str) -> list[str]:
    """Build a touchpoint sequence containing `causal_channel`, ordered by bias."""
    n_touches = rng.choices([1, 2, 3, 4, 5, 6], weights=[18, 27, 24, 16, 9, 6], k=1)[0]

    touches = [causal_channel]
    while len(touches) < n_touches:
        touches.append(_weighted(rng, TOUCH_FREQUENCY))

    # Sort by positional bias with jitter, so ordering is tendency not rule.
    return sorted(touches, key=lambda c: POSITION_BIAS[c] + rng.gauss(0, 0.22))


def generate(conn: sqlite3.Connection, config: Config | None = None) -> dict[str, int]:
    """Populate `conn` with users, sessions, events, and ground-truth labels."""
    cfg = config or Config()
    rng = random.Random(cfg.seed)

    users, sessions, events, truth = [], [], [], []
    session_id = 0
    event_id = 0

    for user_id in range(1, cfg.n_users + 1):
        signup_offset = rng.randrange(0, N_WEEKS * 7)
        signup = START_DATE + timedelta(days=signup_offset)
        cohort_week = (signup - START_DATE).days // 7

        converts = rng.random() < 0.19
        causal = _weighted(rng, CAUSAL_INFLUENCE) if converts else None
        journey = _build_journey(rng, causal) if converts else [
            _weighted(rng, TOUCH_FREQUENCY)
            for _ in range(rng.choices([1, 2, 3], weights=[60, 28, 12], k=1)[0])
        ]

        users.append((user_id, signup.isoformat(), cohort_week))

        # Touchpoints are spread across weeks, not days — a considered purchase
        # journey is a multi-week object and a cohort table built on anything
        # tighter has nothing to show.
        offset_days = 0
        for position, channel in enumerate(journey):
            session_id += 1
            offset_days += rng.randrange(1, 16) if position else 0
            day = signup + timedelta(days=offset_days)
            is_final = position == len(journey) - 1
            sessions.append((session_id, user_id, day.isoformat(), channel, position,
                             1 if is_final else 0))

            event_id += 1
            events.append((event_id, session_id, user_id, day.isoformat(), "session_start"))

            quality = CHANNEL_QUALITY[channel]
            for step in ("product_view", "add_to_cart", "checkout", "purchase"):
                # Purchase is reachable ONLY on a converting user's final session.
                # Without this guard, non-converters emit purchase events, the
                # attribution denominator drifts away from the ground-truth
                # count, and every model's credit sums past 100%.
                if step == "purchase":
                    if converts and is_final:
                        event_id += 1
                        events.append((event_id, session_id, user_id, day.isoformat(), step))
                        truth.append((user_id, causal, len(journey)))
                    break

                threshold = STEP_RATES[step] * (quality if step != "product_view" else 1.0)
                if (converts and is_final) or rng.random() < threshold:
                    event_id += 1
                    events.append((event_id, session_id, user_id, day.isoformat(), step))
                else:
                    break

        # Return visits, decaying geometrically. These carry no funnel events —
        # they exist so retention is a real measurement rather than an artifact
        # of how tightly the purchase journey was packed.
        return_day = offset_days
        p_return = 0.55
        while rng.random() < p_return:
            return_day += rng.randrange(4, 22)
            if return_day > N_WEEKS * 7:
                break
            session_id += 1
            day = signup + timedelta(days=return_day)
            sessions.append((session_id, user_id, day.isoformat(),
                             _weighted(rng, TOUCH_FREQUENCY), -1, 0))
            event_id += 1
            events.append((event_id, session_id, user_id, day.isoformat(), "session_start"))
            p_return *= 0.62

    conn.executemany("INSERT INTO users VALUES (?,?,?)", users)
    conn.executemany("INSERT INTO sessions VALUES (?,?,?,?,?,?)", sessions)
    conn.executemany("INSERT INTO events VALUES (?,?,?,?,?)", events)
    conn.executemany("INSERT INTO ground_truth VALUES (?,?,?)", truth)
    conn.commit()

    return {
        "users": len(users),
        "sessions": len(sessions),
        "events": len(events),
        "conversions": len(truth),
    }
