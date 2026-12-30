# Briefing apps

A briefing app holds a department's fixed week and shows each person a Today
page with the agents' briefings. Each founder owns one,
`app-briefing-<department>`.

```bash
nexpatch-app new briefing-dev --owner fabian --briefing --title "Dev-Briefing"
```

This is the `web` template plus an example `week.toml`. The engine is
`nexpatch_app.briefing`; the app holds only its week and, if wanted, its own
`app/templates/briefing/today.html`.

## week.toml

`nexpatch-app check` refuses unknown keys and values outside these rules:

| Key | Rule |
|---|---|
| `department` | the Keycloak group that sees the cards |
| `[delivery] token_sha256` | a list of SHA-256 fingerprints (64 lowercase hex) of the briefings stack's token. Empty: every `/_briefing/` call is refused |
| `[[slot]]` `id` | the card's key: 1–40 of `a-z 0-9 -`, unique |
| `title`, `agent` | one line, up to 120 characters; `agent` is its name in AgenticOS |
| `prompt` | up to 8000 characters |
| `days`, `time` | `mon` … `sun`; `HH:MM` Europe/Berlin, default `08:00` |
| `for` | the groups that see the card (default: `department`) |

## The Today page

`/` shows the signed-in person today's cards for their groups:

- before the slot's time: "kommt um HH:MM"
- after it, without a card: "nicht geliefert"

Each person can pin, hide and reorder cards, tick items as seen and add their
own recurring items. Ticks stay on this page and never reach Nexana.
Yesterday's open to-dos are folded away. The page works without JavaScript and
speaks the installation's language.

## Delivery

For the briefings stack. Grant `public = ["/_briefing/"]` in the app's
`[[apps.app]]`; the engine checks `Authorization: Bearer <token>` itself.

| Call | Answer |
|---|---|
| `GET /_briefing/schedule` | `{"app", "department", "slots": [{"id", "title", "days", "time", "agent", "for", "prompt"}]}`. Send `prompt` unchanged: it ends with the answer format |
| `PUT /_briefing/cards/<slot>/<YYYY-MM-DD>` with `{"answer", "run"}` | `200 {"card": "<slot>/<date>"}`. The same call again replaces the card |

Errors are `{"error": {"code", "message"}}`:

| Code | Status | Why |
|---|---|---|
| `token` | 401 | checked first |
| `slot`, `date` | 404 | unknown |
| `body` | 422 | not `{"answer": str, "run": str}` |
| `shape` | 422 | the answer does not fit a card |

### The answer

One JSON object, alone or in a `json` code fence (the last fence wins):

| Key | Rule |
|---|---|
| `title` | one line, up to 120 characters |
| `summary` | Markdown, up to 4000 characters |
| `items` | optional, up to 30 of `{"text", "url", "todo"}`: a text of up to 300 characters, an https address or null, a bool |
| `sources` | optional, up to 20 of up to 200 characters |

Other keys are ignored. The summary keeps lists, headings (as bold lines),
`code`, bold, italics and https links; everything else is escaped.

## Data

`PostgresStore` keeps its tables (`briefing_…`) in the app's database;
`briefing.migrate(conn)` makes them. Without `DATABASE_URL_FILE` everything
stays in memory, for tests and a laptop.

Pins, ticks and own items are personal data, so the app sets `[data] personal =
true` and passes on the engine's handlers. `--briefing` sets the key:

```python
platform.data_export(briefing.data_export)
platform.data_delete(briefing.data_delete)
```

A data request names an e-mail address. The engine learns whose it is when the
person visits the Today page. Someone who has not visited since kit 1.13 is
found only if their username is their e-mail address.
