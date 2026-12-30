# Briefing apps

A department's fixed week and a Today page per person
([NexPatch/infra plan 031](https://github.com/NexPatch/infra/blob/develop/planning/031-briefing-week.md),
D215–D221). Each founder owns one app, `app-briefing-<department>`, made
with:

```bash
nexpatch-app new briefing-dev --owner fabian --briefing --title "Dev-Briefing"
```

That is the `web` template with app-template's overlay `briefing` over it:
`needs = ["database"]`, an example `week.toml`, an `app/main.py` that calls
`briefing.mount` and a Dockerfile that copies `week.toml` into the image. The engine is
`nexpatch_app.briefing`; the app holds only its week and, if wanted, its own
`app/templates/briefing/today.html`.

**week.toml** (`nexpatch-app check` refuses one that breaks these rules):

| Key | Rule |
|---|---|
| `department` | the Keycloak group whose members see the cards; a slot's `for` defaults to it |
| `[delivery] token_sha256` | the briefings stack's token for this app, as a list of SHA-256 fingerprints (64 lowercase hex). Empty: every `/_briefing/` call is refused |
| `[[slot]]` `id` | 1–40 of `a-z 0-9 -`, unique: the card's key |
| `title`, `agent`, `prompt` | one line up to 120 characters; the agent's name in AgenticOS; the prompt, up to 8000 characters |
| `days`, `time` | `mon` … `sun`; `HH:MM` Europe/Berlin, default `08:00` (the briefings stack's rule) |
| `for` | groups that see the card; a group sent as a path (`/dev`) counts too |

Unknown keys are refused.

**The machine paths**, for the briefings stack: granted as
`public = ["/_briefing/"]` in the app's `[[apps.app]]`; the engine checks
`Authorization: Bearer <token>` against `token_sha256` itself.

| Call | Answer |
|---|---|
| `GET /_briefing/schedule` | `{"app", "department", "slots": [{"id", "title", "days", "time", "agent", "for", "prompt"}]}`; `prompt` ends with the answer format (`briefing.ANSWER_FORMAT`), so the stack sends it unchanged |
| `PUT /_briefing/cards/<slot>/<YYYY-MM-DD>` with `{"answer", "run"}` | `200 {"card": "<slot>/<date>"}`; the same call again replaces the card |

Errors are `{"error": {"code", "message"}}`: `token` (401, checked first),
`slot` and `date` (404), `body` (422, not `{"answer": str, "run": str}`) and
`shape` (422, the answer does not fit a card).

**The answer**: one JSON object, alone or in a ```` ```json ```` fence (the
last fence wins): `title` (one line, ≤120), `summary` (Markdown, ≤4000),
`items` (≤30 of `{"text" ≤300, "url": https or null, "todo": bool}`),
`sources` (≤20 of ≤200). `items` and `sources` may be left out; keys the
format does not name are ignored. The summary's Markdown is escaped, then a
fixed subset becomes HTML: lists, a heading as a bold line, `code`, bold,
italics and links to https addresses.

**The Today page** (`/`, behind the gate) shows the signed-in person the
cards of today's slots whose `for` holds one of their groups: delivered,
"kommt um HH:MM" before the slot's time, "nicht geliefert" after it without
a card. Each person can pin, hide and reorder cards, tick items as seen
(on the page only, never in Nexana, D219), add their own recurring items,
and sees yesterday's unticked to-dos folded away. No script: every button
is a small form posted to `/me/…` (`platform.read_form`, so a post from
another origin is refused) that redirects back. The page speaks the
installation's language (`NEXPATCH_LANGUAGE`; German says "Sie").

**Storage**: `PostgresStore` with the app's database; its tables start with
`briefing_` and come from `briefing.migrate(conn)`, recorded in the app's
`schema_migrations` next to the app's own files. Without a database
(`DATABASE_URL_FILE` unset) `mount` keeps everything in memory, for tests
and a laptop.

**A person's data** (contract 3, D258): each person's page (pins, ticks,
own items) is personal, so a briefing app has `[data] personal = true`
(`nexpatch-app new --briefing` writes it) and passes the engine's handlers
on: `platform.data_export(briefing.data_export)` and
`platform.data_delete(briefing.data_delete)`. The platform asks by e-mail; the
engine notes at each visit of the Today page which e-mail a person key
(the gate username) belongs to (`briefing_people`), so a person not seen since
kit 1.13 is found only where their key is their e-mail.
