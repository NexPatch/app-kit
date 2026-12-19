-- The agent window (nexpatch_app.panel, infra plan 057, D405–D409): each
-- person's own conversations with the app's lead agent. A conversation is
-- one person's; nobody else in the app sees it (D406). Runs still go as the
-- app's account upstream (D222): who asked is named in the prompt.
-- Never change it: add 0006_jobs_*.sql.
CREATE TABLE IF NOT EXISTS kit_agent_conversations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    -- Whose it is, as the gate names them (platform.User.display).
    who text NOT NULL,
    -- The agent, by the name the installation gave it (NEXPATCH_AGENTS).
    agent text NOT NULL,
    -- The first question, shortened: what the list of conversations shows.
    title text NOT NULL DEFAULT '',
    -- The relay's opaque handle of the AgenticOS conversation (D226).
    conversation text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS kit_agent_conversations_who
    ON kit_agent_conversations (who, agent, updated_at DESC);

-- A message in the window belongs to a conversation; rows without one are the
-- shared threads of plan 051 (kept, not shown).
ALTER TABLE kit_agent_messages
    ADD COLUMN IF NOT EXISTS conversation_id uuid
        REFERENCES kit_agent_conversations (id) ON DELETE CASCADE,
    -- The relay's handle of the run request: what the browser's stream follows.
    ADD COLUMN IF NOT EXISTS request text,
    -- The run's handle once it asked back (answer_agent takes it).
    ADD COLUMN IF NOT EXISTS run text,
    -- The tool steps as they happened: [{"id", "name", "state"}].
    ADD COLUMN IF NOT EXISTS steps jsonb NOT NULL DEFAULT '[]'::jsonb,
    -- What the agent asked back (parked questions, as AgenticOS gives them).
    ADD COLUMN IF NOT EXISTS questions jsonb,
    -- The answers a person sent to an earlier message's questions: this
    -- message continues that run instead of starting one.
    ADD COLUMN IF NOT EXISTS reply_to uuid,
    ADD COLUMN IF NOT EXISTS responses jsonb,
    -- The page the person was on when they asked.
    ADD COLUMN IF NOT EXISTS page_title text,
    ADD COLUMN IF NOT EXISTS page_path text;
CREATE INDEX IF NOT EXISTS kit_agent_messages_conversation
    ON kit_agent_messages (conversation_id, created_at);
