# funnel-lens

**Marketing funnel, cohort, and attribution analysis in SQL — scored against a ground truth the models can't see.**

Pure Python standard library. The database is `sqlite3`; there is nothing to install.

```bash
python3 -m funnellens all
python3 -m funnellens attribution
python3 -m funnellens sql "SELECT channel, COUNT(*) FROM sessions GROUP BY 1"
```

---

## The question

Every marketing team runs some version of this argument. Paid search says it drove the quarter. Organic says paid is just intercepting demand it already created. Email says nobody would have come back without the nurture sequence. Each has a dashboard that agrees with them, and each dashboard is running a different **attribution model** over the same clickstream.

The argument never resolves, and the reason is not that people are stubborn. It is that **on real data, nobody knows which channel actually caused the purchase.** The ground truth isn't merely unmeasured — it's unmeasurable. You cannot re-run a customer's life without the email.

## The approach

So I inverted it. This project generates a synthetic clickstream where I *set* the truth: each conversion gets a real causal channel, drawn from a distribution I control. The touchpoint journey is then built around it with realistic positional bias — discovery channels land early, brand and retargeting channels land late.

The four attribution models are then run over the observable journey, in SQL, with **no access to the ground-truth table**. Their output is compared to the truth afterwards.

That converts "which model is right" from an opinion into a measurement.

The synthetic data isn't a shortcut standing in for real data I couldn't get. It's the only way the question can be asked at all.

## The finding

```
  channel             TRUTH   first    last  linear  U-shape
  ────────────────────────────────────────────────────────────────
  organic_search      26.5%   31.4%   13.7%   23.8%    23.1%
  email               22.4%   16.9%   17.4%   18.5%    17.7%
  paid_search         17.5%    9.8%   27.6%   19.3%    19.0%
  direct              13.8%    5.4%   33.0%   17.5%    18.5%
  social              12.7%   28.4%    4.3%   14.3%    15.5%
  referral             7.1%    8.0%    4.0%    6.6%     6.2%

  mean absolute error — lower is closer to the truth
  ──────────────────────────────────────────────
  linear                  2.35 pp  <- best
  position-based          2.99 pp
  first-touch             7.18 pp
  last-touch              9.75 pp  <- industry default
```

**Last-touch attribution — the default in most marketing dashboards — was the worst of the four, 4.1× further from the truth than simple linear splitting.**

The specific failure is worth stating precisely, because it's the one that costs money:

- **`direct` causes 13.8% of sales and receives 33.0% of the credit** under last-touch. A +19.2 point error. `direct` is what a user does when they already decided — they type the brand name. Last-touch reads that decision as the cause of itself.
- **`organic_search` causes 26.5% and receives 13.7%.** It does the work early and gets none of the credit.
- **First-touch fails in the mirror image**, handing `social` 28.4% of credit for 12.7% of the sales, because social is where people discover things.

A team optimizing budget on last-touch numbers would shift spend toward direct and paid search — toward the channels that show up when the customer has *already* been convinced — and cut the organic and email work that did the convincing. The model doesn't just mismeasure; it points the budget the wrong way.

**Neither error has anything to do with whether the channel caused the sale.** Both models are measuring *position in the journey* and reporting it as *influence*.

Reproduce it:

```bash
python3 -m funnellens attribution     # ~1 second, seeded, deterministic
```

## What's in it

```
funnellens/
  schema.sql              clickstream warehouse — long thin events, sessions, users
  generate.py             event generator with the ground truth encoded in it
  queries/
    funnel.sql            step-through conversion, window functions
    cohorts.sql           weekly retention matrix with maturity handling
    attribution.sql       four models, credit distribution
    score_attribution.sql the four models vs. the truth
  report.py               formatters
  cli.py                  all · funnel · cohorts · attribution · truth · sql
tests/                    21 tests, including regressions for both bugs below
```

Every analysis lives in a `.sql` file. `report.py` formats rows; it does not recompute anything. If a number is wrong, it's wrong in SQL, which is where you can see it.

## Two SQL problems worth pointing at

### Step rate vs. overall rate

```
  step                 users   step rate   overall   lost here
  session_start       12,000           —    100.0%           0
  product_view         9,389       78.2%     78.2%       2,611
  add_to_cart          5,216       55.5%     43.5%       4,173   <- the leak
  checkout             4,108       78.8%     34.2%       1,108
  purchase             2,406       58.6%     20.1%       1,702
```

`add_to_cart` has the worst step-over-step conversion in the funnel and it is not the worst-looking row. A report showing only cumulative rates makes the top of the funnel look like the problem, because cumulative rates always decline. The step rate — computed with `LAG(...) OVER (ORDER BY ordinal)` — is what identifies where the product is actually failing.

### Cohort cells that are empty vs. cells that are zero

A cohort that signed up two weeks ago cannot have a week-6 retention number. That cell is not 0% — it is *not yet defined*. Rendering it as zero drags every average down and makes healthy retention look like a collapse.

```sql
CASE
    WHEN cs.cohort_week + r.week_offset > mw.latest THEN NULL
    ELSE ROUND(100.0 * r.retained_users / cs.cohort_size, 1)
END AS retention_pct
```

`test_immature_cells_are_null_not_zero` pins it.

## Two bugs this found, and the tests that now hold them down

Both were silent. Neither raised an error; both produced numbers that looked plausible.

**1. Purchase events leaked to non-converting users.** The funnel step-through was probabilistic for every session, so users who were never meant to convert could roll a purchase anyway. The attribution denominator (`ground_truth`) and numerator (users with a purchase event) drifted apart, and every model's credit summed to about **156%** instead of 100%.

> `test_purchase_count_equals_ground_truth_count` — asserts the two counts are identical.
> `test_every_model_sums_to_one_hundred` — asserts the invariant that was violated.

**2. Retention died at week 2.** Touchpoints were spread across *days*, so nobody had a session past day 30 and the cohort table showed a cliff. That looked like catastrophic churn and was entirely an artifact of the generator. Fixed by spreading journeys across weeks and adding geometrically-decaying return visits.

> `test_retention_reaches_beyond_week_two` — asserts the table reaches at least W5.

The second one is the more instructive failure. A cohort chart falling off a cliff is exactly what a real retention problem looks like, and I spent a while looking at the SQL before realizing the query was correct and the data was wrong.

## Run it

Python 3.9+. No dependencies.

```bash
git clone https://github.com/OvertonStewartIV/funnel-lens
cd funnel-lens

python3 -m funnellens all                     # full report
python3 -m funnellens attribution             # just the finding
python3 -m funnellens all --users 50000       # bigger sample
python3 -m funnellens all --db warehouse.db   # persist, then open in any SQL client

python3 -m venv .venv && ./.venv/bin/pip install pytest
./.venv/bin/python -m pytest tests/ -q        # 21 passed
```

Ad-hoc SQL against the generated warehouse:

```bash
python3 -m funnellens sql "
  SELECT channel,
         COUNT(*) AS touches,
         ROUND(AVG(touch_position), 2) AS mean_position
  FROM sessions WHERE touch_position >= 0
  GROUP BY channel ORDER BY mean_position"
```

## What I'd do next

- **Markov / Shapley attribution.** Both estimate a channel's *removal effect* rather than its position, which is the conceptually right answer. Both are also materially harder, and this repo needed a clean baseline before it earned one.
- **Load real data.** The schema deliberately matches the shape of a real clickstream warehouse, so a loader for GA4 BigQuery exports or the UCI Online Retail set would drop in. The ground-truth scoring would simply not be available — which is the whole point.
- **Confidence intervals on the credit shares.** The credit percentages are point estimates from one simulation. They should carry error bars, and I already wrote the machinery for that in [ab-test-toolkit](https://github.com/OvertonStewartIV/ab-test-toolkit).

## Honest scope

The data is synthetic and clearly labelled as such throughout. The generative model is a simplification: it assumes one causal channel per conversion, when real influence is distributed and interactive. What the project demonstrates is not "linear attribution is correct in general" — it's that **positional bias in a journey is sufficient on its own to make last-touch attribution badly wrong**, and that the size of that error is measurable rather than arguable.

---

**Overton Stewart IV** · Software Engineering & Spanish Studies, Morehouse College · [github.com/OvertonStewartIV](https://github.com/OvertonStewartIV)

MIT licensed.
