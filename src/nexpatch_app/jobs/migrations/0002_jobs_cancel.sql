-- A person may cancel a job (infra plan 042, UX rule F2): a queued job ends
-- at once, a running one after the step that runs now. Fits a table an app
-- made itself: its inline CHECK on state has the same default name.
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS cancel_requested_at timestamptz;
ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_state_check;
ALTER TABLE jobs ADD CONSTRAINT jobs_state_check
    CHECK (state IN ('queued', 'running', 'needs_review', 'done', 'failed', 'cancelled'));
