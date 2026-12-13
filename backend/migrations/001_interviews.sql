CREATE TABLE role_versions (
    id uuid PRIMARY KEY,
    version integer NOT NULL CHECK (version > 0),
    title text NOT NULL,
    duration_seconds integer NOT NULL CHECK (duration_seconds BETWEEN 120 AND 1800),
    questions jsonb NOT NULL,
    competencies jsonb NOT NULL
);

CREATE TABLE interviews (
    id uuid PRIMARY KEY,
    role_version_id uuid NOT NULL REFERENCES role_versions(id),
    candidate_hash text NOT NULL,
    demo_review_hash text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    consent_at timestamptz,
    consent_version text,
    started_at timestamptz,
    deadline timestamptz,
    ended_at timestamptz,
    state text NOT NULL DEFAULT 'invited' CHECK (state IN ('invited', 'active', 'complete', 'incomplete')),
    end_reason text,
    question_index integer NOT NULL DEFAULT 0,
    prompt_id uuid NOT NULL,
    prompt_kind text NOT NULL DEFAULT 'core' CHECK (prompt_kind IN ('core', 'follow_up')),
    prompt text NOT NULL,
    last_sequence integer NOT NULL DEFAULT 0,
    lease_id uuid,
    lease_until timestamptz,
    worker_owner uuid,
    worker_ready boolean NOT NULL DEFAULT false,
    dispatch_count integer NOT NULL DEFAULT 0,
    voice_problem text,
    audio_issues boolean NOT NULL DEFAULT false,
    review_status text CHECK (review_status IN ('pending', 'working', 'ready', 'unavailable')),
    review_attempts integer NOT NULL DEFAULT 0,
    review_after timestamptz NOT NULL DEFAULT clock_timestamp(),
    review_claim uuid,
    review_results jsonb
);

CREATE TABLE turns (
    id uuid PRIMARY KEY,
    interview_id uuid NOT NULL REFERENCES interviews(id) ON DELETE CASCADE,
    sequence integer NOT NULL CHECK (sequence > 0),
    prompt_id uuid NOT NULL,
    question_index integer NOT NULL,
    prompt_kind text NOT NULL CHECK (prompt_kind IN ('core', 'follow_up')),
    source_id text NOT NULL,
    speaker text NOT NULL CHECK (speaker IN ('interviewer', 'candidate')),
    text text NOT NULL,
    UNIQUE (interview_id, sequence),
    UNIQUE (interview_id, source_id),
    UNIQUE (interview_id, prompt_id, speaker)
);

CREATE TABLE demo_usage (
    hour timestamptz PRIMARY KEY,
    created integer NOT NULL
);

CREATE INDEX interview_deadlines ON interviews(deadline) WHERE state = 'active';
CREATE INDEX interview_reviews ON interviews(review_after) WHERE review_status IN ('pending', 'working');
CREATE INDEX recruiter_interviews ON interviews(created_at DESC) WHERE demo_review_hash IS NULL;

INSERT INTO role_versions (id, version, title, duration_seconds, questions, competencies)
VALUES (
    '9fe4f76b-cfb4-4959-b0f2-d5176b5ebac5', 1, 'Backend Engineer', 180,
    '["A background job sometimes fails after writing to the database. How would you make it safe to run again?", "An API endpoint starts timing out in production. How would you investigate it?"]',
    '[{"id":"retry-safety","name":"Retry safety","criteria":"Explains how a retry avoids a duplicate write, such as with a stable idempotency key, a unique constraint, or a transactional checkpoint."}, {"id":"failure-handling","name":"Failure handling","criteria":"Describes a practical retry policy, such as bounded retries, backoff, or what happens when attempts run out."}, {"id":"diagnosis","name":"Production diagnosis","criteria":"Describes how to use concrete measurements, traces or logs to narrow down the cause of rising latency."}]'
);
