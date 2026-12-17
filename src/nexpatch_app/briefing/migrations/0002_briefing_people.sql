-- Who a person key is (D258): the engine keeps a person's page under their
-- gate username, but the platform asks for a person's data by e-mail
-- (/_app/data/export and /_app/data/delete). Written at each visit of the
-- Today page; a person not seen since this table came is found only by an
-- e-mail used as their key.
CREATE TABLE IF NOT EXISTS briefing_people (
    person text PRIMARY KEY,
    email text NOT NULL,
    seen_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS briefing_people_email ON briefing_people (lower(email));
