-- A person dismisses a failed job they will not start again (app-kit,
-- nexpatch_app.jobs): it stays 'failed' in the app's lists but no longer
-- waits for anyone (the agent's "Waits for you", the app's state). NULL: not
-- dismissed. Never change it: add 0007_jobs_*.sql.
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS dismissed_at timestamptz;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS dismissed_by text;
