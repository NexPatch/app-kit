-- The agent panel's thread (nexpatch_app.panel, infra plan 051, D368): what
-- a person asked the app's lead agent and what it answered. Each question is
-- a kit job (kind 'agent_ask'); its state is the job's. Organization work
-- (D350): who asked is the only thing about a person in it. Recorded in the
-- app's schema_migrations next to its own files, with the queue (jobs.migrate).
-- Never change it: add 0004_jobs_*.sql.
CREATE TABLE IF NOT EXISTS kit_agent_messages (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT now(),
    -- Who asked, as the gate names them (platform.User.display).
    who text NOT NULL,
    text text NOT NULL,
    -- The agent asked, by the name the installation gave it (NEXPATCH_AGENTS).
    agent text NOT NULL,
    -- The item asked about, "kind:id" (an app's @platform.agent_about); NULL:
    -- the app's own thread. Its title and page as they were when asked.
    about text,
    about_title text,
    about_href text,
    -- The kit job that asks the agent (jobs.id, kind 'agent_ask').
    job_id uuid,
    answer text,
    answered_at timestamptz,
    -- The relay's opaque handle of the conversation (plan 032, D226): the
    -- next question about the same item continues it.
    conversation text
);
CREATE INDEX IF NOT EXISTS kit_agent_messages_about
    ON kit_agent_messages (about, created_at DESC);
CREATE INDEX IF NOT EXISTS kit_agent_messages_job ON kit_agent_messages (job_id);
