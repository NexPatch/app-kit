-- A message to the lead agent about several items at once (app-kit
-- 2026-12-22, the window's chips): the first stays in about, about_title
-- and about_href; the others here, [{"about", "title", "href"}], in the
-- order the person added them. Never change it: add 0008_jobs_*.sql.
ALTER TABLE kit_agent_messages ADD COLUMN IF NOT EXISTS also jsonb NOT NULL DEFAULT '[]'::jsonb;
