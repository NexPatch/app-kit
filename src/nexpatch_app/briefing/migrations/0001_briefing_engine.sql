-- The briefing engine's tables (NexPatch/app-kit, nexpatch_app.briefing; infra
-- plan 031). Applied by briefing.migrate() through the kit's db.migrate, so
-- they are recorded in the app's schema_migrations under this file's name.
-- Every table starts with briefing_: an app's own tables never meet them.

-- One card per slot and day: the agent's answer, checked (D218).
CREATE TABLE IF NOT EXISTS briefing_cards (
    slot text NOT NULL,
    day date NOT NULL,
    title text NOT NULL,
    summary text NOT NULL DEFAULT '',
    items jsonb NOT NULL DEFAULT '[]'::jsonb,
    sources jsonb NOT NULL DEFAULT '[]'::jsonb,
    run text NOT NULL DEFAULT '',
    delivered_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (slot, day)
);

-- A person's arrangement of their page (D220): pin, hide, order.
CREATE TABLE IF NOT EXISTS briefing_prefs (
    person text NOT NULL,
    slot text NOT NULL,
    pinned boolean NOT NULL DEFAULT false,
    hidden boolean NOT NULL DEFAULT false,
    position integer,
    PRIMARY KEY (person, slot)
);

-- Items a person ticked as seen: on the page only, never in Nexana (D219).
-- slot is a slot's id or own:<id> for the person's own items.
CREATE TABLE IF NOT EXISTS briefing_ticks (
    person text NOT NULL,
    slot text NOT NULL,
    day date NOT NULL,
    item integer NOT NULL,
    PRIMARY KEY (person, slot, day, item)
);

-- A person's own recurring items (D220).
CREATE TABLE IF NOT EXISTS briefing_own_items (
    id bigserial PRIMARY KEY,
    person text NOT NULL,
    text text NOT NULL,
    days text[] NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS briefing_own_items_person ON briefing_own_items (person);
