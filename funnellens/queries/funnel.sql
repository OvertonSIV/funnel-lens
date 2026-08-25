-- Funnel step-through analysis.
--
-- Two conversion rates matter and they answer different questions:
--   step_rate    -- of users who reached the PREVIOUS step, how many advanced?
--                   This is the one that tells you where to spend engineering time.
--   overall_rate -- of ALL users who entered, how many reached this step?
--                   This is the one executives want on a slide.
--
-- Reporting only the second hides the leak. A step with a 91% overall rate and
-- a 34% step rate is the worst part of the product, and the headline number
-- makes it look like the best.

WITH funnel_steps AS (
    SELECT 'session_start' AS step, 0 AS ordinal
    UNION ALL SELECT 'product_view', 1
    UNION ALL SELECT 'add_to_cart',  2
    UNION ALL SELECT 'checkout',     3
    UNION ALL SELECT 'purchase',     4
),

-- One row per user per step they ever reached.
user_steps AS (
    SELECT DISTINCT e.user_id, e.event_type AS step
    FROM events e
),

step_counts AS (
    SELECT
        fs.step,
        fs.ordinal,
        COUNT(us.user_id) AS users_reached
    FROM funnel_steps fs
    LEFT JOIN user_steps us ON us.step = fs.step
    GROUP BY fs.step, fs.ordinal
)

SELECT
    ordinal + 1                                   AS step_number,
    step,
    users_reached,

    -- Previous step's count, via a window function over the ordered funnel.
    LAG(users_reached) OVER (ORDER BY ordinal)    AS prev_step_users,

    -- Step-over-step conversion: the diagnostic number.
    ROUND(
        100.0 * users_reached
        / NULLIF(LAG(users_reached) OVER (ORDER BY ordinal), 0)
    , 2)                                          AS step_rate_pct,

    -- Cumulative conversion from the top of the funnel.
    ROUND(
        100.0 * users_reached
        / NULLIF(FIRST_VALUE(users_reached) OVER (ORDER BY ordinal), 0)
    , 2)                                          AS overall_rate_pct,

    -- Absolute users lost at this step.
    COALESCE(LAG(users_reached) OVER (ORDER BY ordinal) - users_reached, 0)
                                                  AS users_lost

FROM step_counts
ORDER BY ordinal;
