-- A step that waits for something outside the app (a render on the
-- platform's render service, a reply) raises jobs.Wait: its job stays
-- 'running' for people but gives its worker back until wake_at, when a
-- worker takes it again at the step that waits (app-kit, nexpatch_app.jobs).
-- NULL: the job is not parked. Never change it: add 0005_jobs_*.sql.
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS wake_at timestamptz;
CREATE INDEX IF NOT EXISTS jobs_waking ON jobs (wake_at) WHERE wake_at IS NOT NULL;
