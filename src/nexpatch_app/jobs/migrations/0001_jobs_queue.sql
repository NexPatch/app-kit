-- The job queue (nexpatch_app.jobs, infra plan 042, D288). Recorded in the
-- app's schema_migrations next to its own files. Written to also fit an app
-- that made the same table itself before (the jobs template's 0001_tables.sql):
-- every statement only adds what is missing. Never change it: add 0002_jobs_*.sql.
CREATE TABLE IF NOT EXISTS jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL,
    state text NOT NULL DEFAULT 'queued'
        CHECK (state IN ('queued', 'running', 'needs_review', 'done', 'failed')),
    input jsonb NOT NULL DEFAULT '{}',
    -- [{"name", "state", "started", "finished"}], one per step of the kind
    steps jsonb NOT NULL DEFAULT '[]',
    log text NOT NULL DEFAULT '',
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    -- The worker running it touches this every few seconds; a running job
    -- without a touch for 2 minutes was cut off (the app restarted).
    beat_at timestamptz,
    -- What went wrong, for the log (technical).
    error text
);
-- The word a person reads when the job failed (a key of the app's or the
-- kit's words); NULL: the kit's general text.
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS failure text;
-- The worker's claim reads only queued jobs, oldest first.
CREATE INDEX IF NOT EXISTS jobs_queued ON jobs (created_at) WHERE state = 'queued';
