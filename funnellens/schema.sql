-- funnel-lens schema.
--
-- Deliberately shaped like a real clickstream warehouse: an events table that
-- is long and thin, sessions carrying channel attribution, and users carrying
-- cohort membership. Everything downstream is derived in SQL rather than
-- precomputed, so the queries have to do real work.

DROP TABLE IF EXISTS events;
DROP TABLE IF EXISTS sessions;
DROP TABLE IF EXISTS users;
DROP TABLE IF EXISTS ground_truth;

CREATE TABLE users (
    user_id      INTEGER PRIMARY KEY,
    signup_date  TEXT    NOT NULL,
    cohort_week  INTEGER NOT NULL
);

CREATE TABLE sessions (
    session_id    INTEGER PRIMARY KEY,
    user_id       INTEGER NOT NULL REFERENCES users(user_id),
    session_date  TEXT    NOT NULL,
    channel       TEXT    NOT NULL,
    touch_position INTEGER NOT NULL,   -- 0-indexed order within the journey
    is_last_touch INTEGER NOT NULL     -- 1 if final session before conversion
);

CREATE TABLE events (
    event_id    INTEGER PRIMARY KEY,
    session_id  INTEGER NOT NULL REFERENCES sessions(session_id),
    user_id     INTEGER NOT NULL REFERENCES users(user_id),
    event_date  TEXT    NOT NULL,
    event_type  TEXT    NOT NULL       -- session_start | product_view | add_to_cart | checkout | purchase
);

-- The channel that ACTUALLY caused each conversion. Never joined by the
-- attribution queries — only used to score them afterwards.
CREATE TABLE ground_truth (
    user_id        INTEGER PRIMARY KEY REFERENCES users(user_id),
    causal_channel TEXT    NOT NULL,
    journey_length INTEGER NOT NULL
);

CREATE INDEX idx_events_user  ON events(user_id, event_type);
CREATE INDEX idx_events_type  ON events(event_type);
CREATE INDEX idx_sessions_user ON sessions(user_id, touch_position);
