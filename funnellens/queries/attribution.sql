-- Multi-touch attribution: four models, scored against ground truth.
--
-- Each model distributes one unit of credit per conversion across the channels
-- in that user's journey. They differ only in HOW they split it:
--
--   first_touch     100% to the first channel touched
--   last_touch      100% to the last channel touched      <- the industry default
--   linear          1/n to every channel touched
--   position_based  40% first, 40% last, 20% split across the middle (U-shaped)
--
-- The `ground_truth` table is deliberately NOT joined here. These four models
-- see only what a real analyst would see: the observable journey. Scoring
-- happens afterwards, in `score_attribution.sql`.

WITH converters AS (
    SELECT DISTINCT user_id
    FROM events
    WHERE event_type = 'purchase'
),

-- Every touchpoint on a converting journey, numbered from both ends.
journey AS (
    SELECT
        s.user_id,
        s.channel,
        s.touch_position,
        ROW_NUMBER() OVER (PARTITION BY s.user_id ORDER BY s.touch_position)      AS touch_asc,
        ROW_NUMBER() OVER (PARTITION BY s.user_id ORDER BY s.touch_position DESC) AS touch_desc,
        COUNT(*)     OVER (PARTITION BY s.user_id)                                AS journey_length
    FROM sessions s
    JOIN converters c ON c.user_id = s.user_id
    WHERE s.touch_position >= 0   -- exclude post-purchase return visits
),

credited AS (
    SELECT
        channel,
        journey_length,

        CASE WHEN touch_asc  = 1 THEN 1.0 ELSE 0.0 END AS first_touch,
        CASE WHEN touch_desc = 1 THEN 1.0 ELSE 0.0 END AS last_touch,

        1.0 / journey_length                            AS linear,

        CASE
            -- Single-touch journey: one channel takes everything.
            WHEN journey_length = 1 THEN 1.0
            -- Two touches: 50/50, since there is no middle to hold 20%.
            WHEN journey_length = 2 THEN 0.5
            -- Standard U-shape.
            WHEN touch_asc = 1 OR touch_desc = 1 THEN 0.4
            ELSE 0.2 / (journey_length - 2)
        END                                             AS position_based

    FROM journey
)

SELECT
    channel,
    COUNT(*)                    AS touchpoints,
    ROUND(SUM(first_touch), 1)    AS first_touch_credit,
    ROUND(SUM(last_touch), 1)     AS last_touch_credit,
    ROUND(SUM(linear), 1)         AS linear_credit,
    ROUND(SUM(position_based), 1) AS position_credit,

    ROUND(100.0 * SUM(first_touch)    / (SELECT COUNT(*) FROM converters), 2) AS first_touch_pct,
    ROUND(100.0 * SUM(last_touch)     / (SELECT COUNT(*) FROM converters), 2) AS last_touch_pct,
    ROUND(100.0 * SUM(linear)         / (SELECT COUNT(*) FROM converters), 2) AS linear_pct,
    ROUND(100.0 * SUM(position_based) / (SELECT COUNT(*) FROM converters), 2) AS position_pct

FROM credited
GROUP BY channel
ORDER BY linear_credit DESC;
