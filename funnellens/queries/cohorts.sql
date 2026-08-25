-- Weekly cohort retention.
--
-- Cohorts by signup week, columns by weeks-since-signup. The diagonal problem:
-- recent cohorts have not had time to reach the later week offsets, so their
-- cells are structurally empty rather than zero. Reporting those as 0% makes
-- retention look like it is collapsing when it is only young.
--
-- This query returns NULL for cells that have not had time to mature, and the
-- formatter renders them blank. That distinction is the whole reason cohort
-- tables get misread.

WITH cohort_sizes AS (
    SELECT cohort_week, COUNT(*) AS cohort_size
    FROM users
    GROUP BY cohort_week
),

max_week AS (
    SELECT MAX(cohort_week) AS latest FROM users
),

-- Every (user, weeks_since_signup) pair where the user was actually active.
activity AS (
    SELECT DISTINCT
        u.cohort_week,
        u.user_id,
        CAST((JULIANDAY(s.session_date) - JULIANDAY(u.signup_date)) / 7 AS INTEGER)
            AS week_offset
    FROM users u
    JOIN sessions s ON s.user_id = u.user_id
    WHERE s.session_date >= u.signup_date
),

retained AS (
    SELECT cohort_week, week_offset, COUNT(DISTINCT user_id) AS retained_users
    FROM activity
    WHERE week_offset BETWEEN 0 AND 7
    GROUP BY cohort_week, week_offset
)

SELECT
    cs.cohort_week,
    cs.cohort_size,
    r.week_offset,
    r.retained_users,
    CASE
        -- Structurally impossible: this cohort has not existed long enough.
        WHEN cs.cohort_week + r.week_offset > mw.latest THEN NULL
        ELSE ROUND(100.0 * r.retained_users / cs.cohort_size, 1)
    END AS retention_pct
FROM cohort_sizes cs
JOIN retained r  ON r.cohort_week = cs.cohort_week
CROSS JOIN max_week mw
ORDER BY cs.cohort_week, r.week_offset;
