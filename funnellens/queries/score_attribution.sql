-- Score each attribution model against the channel that actually caused the sale.
--
-- This is the query the whole project exists for. On real clickstream data it
-- is impossible to write, because `ground_truth` does not exist — which is
-- precisely why the industry argument about attribution models never resolves.

WITH converters AS (
    SELECT DISTINCT user_id FROM events WHERE event_type = 'purchase'
),

journey AS (
    SELECT
        s.user_id, s.channel, s.touch_position,
        ROW_NUMBER() OVER (PARTITION BY s.user_id ORDER BY s.touch_position)      AS touch_asc,
        ROW_NUMBER() OVER (PARTITION BY s.user_id ORDER BY s.touch_position DESC) AS touch_desc,
        COUNT(*)     OVER (PARTITION BY s.user_id)                                AS journey_length
    FROM sessions s
    JOIN converters c ON c.user_id = s.user_id
    WHERE s.touch_position >= 0   -- exclude post-purchase return visits
),

model_credit AS (
    SELECT channel,
        SUM(CASE WHEN touch_asc  = 1 THEN 1.0 ELSE 0.0 END) AS first_touch,
        SUM(CASE WHEN touch_desc = 1 THEN 1.0 ELSE 0.0 END) AS last_touch,
        SUM(1.0 / journey_length)                           AS linear,
        SUM(CASE
                WHEN journey_length = 1 THEN 1.0
                WHEN journey_length = 2 THEN 0.5
                WHEN touch_asc = 1 OR touch_desc = 1 THEN 0.4
                ELSE 0.2 / (journey_length - 2)
            END)                                            AS position_based
    FROM journey
    GROUP BY channel
),

-- What actually happened.
truth AS (
    SELECT causal_channel AS channel, COUNT(*) * 1.0 AS true_credit
    FROM ground_truth
    GROUP BY causal_channel
),

total AS (SELECT COUNT(*) * 1.0 AS n FROM ground_truth)

SELECT
    t.channel,
    ROUND(100.0 * t.true_credit    / total.n, 2) AS true_pct,
    ROUND(100.0 * m.first_touch    / total.n, 2) AS first_touch_pct,
    ROUND(100.0 * m.last_touch     / total.n, 2) AS last_touch_pct,
    ROUND(100.0 * m.linear         / total.n, 2) AS linear_pct,
    ROUND(100.0 * m.position_based / total.n, 2) AS position_pct,

    -- Signed error in percentage points. Positive means the model OVER-credits.
    ROUND(100.0 * (m.first_touch    - t.true_credit) / total.n, 2) AS first_touch_err,
    ROUND(100.0 * (m.last_touch     - t.true_credit) / total.n, 2) AS last_touch_err,
    ROUND(100.0 * (m.linear         - t.true_credit) / total.n, 2) AS linear_err,
    ROUND(100.0 * (m.position_based - t.true_credit) / total.n, 2) AS position_err

FROM truth t
JOIN model_credit m ON m.channel = t.channel
CROSS JOIN total
ORDER BY true_pct DESC;
