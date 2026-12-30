# Platform

The Python package `nexpatch-app`: what each module does, how an app gets it,
and the calls behind the contract's endpoints. What the endpoints answer is in
[the contract](../contract/CONTRACT.md).

## Modules

| Module | What | Needs |
|---|---|---|
| `config` | read and check app.toml, the labels | standard library |
| `platform` | `setup(app)` (`/_app/health/live`, `/_app/health/ready`, `/_app/metrics`, a contract 1 app's health path, `/.well-known/nexpatch-app`, contract 3's `/_app/tools` and `/_app/data/`, `/_kit/`, `/_brand/`, security headers, request metrics, request id, JSON logs); `add_check`, `metrics`; the signed-in person from the gate; database, volume, model relay, AgenticOS agents through the relay; `tool`, `call_tool`, `data_export`, `data_delete`; forms | `[web]` |
| `tools` | what `platform` re-exports for contract 3's tools and data endpoints | `[web]` |
| `agent` | what `platform` re-exports for the agent's face (plan 049): state, guide, reserved and job tools | `[web]` |
| `roles` | the rules behind `platform`'s `roles_of`, `require_role` and `may` (plan 059) | standard library |
| `views` | the views at `/_app/views/` (plan 049); `viewcheck` holds their rules (standard library) | `[web]` |
| `jobs` | the job queue, its worker and the job page; see [Jobs](jobs.md) | `[web]`, psycopg |
| `pages` | words, times and one way to render a page; see [Pages](pages.md) | `[web]` |
| `frame` | the shell around every page, `[[pages]]`, `front_end`; see [Pages](pages.md) | `[web]` |
| `look` | icons, the picture band, density; see [Design](design.md) | standard library |
| `panel`, `faces` | the agent window and the agents' faces; see [Agent](agent.md) | `[web]`, the app's database (`faces`: standard library) |
| `handoff` | files between an agent's sandbox and the app ([contract](../contract/CONTRACT.md#files-from-and-to-a-sandbox)) | `[web]` |
| `crypto` | what `platform` re-exports to encrypt the app's own files with the data key (`DATA_KEY_FILE`): `encrypt`, `decrypt`, `write_encrypted`, `read_encrypted`; see [Encrypt the app's files](#encrypt-the-apps-files) | `[crypto]` |
| `telemetry` | what `platform` re-exports for health, metrics and logs | `[web]` |
| `db` | the app's SQL migrations, in order, once each | psycopg (the app's) |
| `design` | `templates(dir)` with `nexpatch/base.html`; `bundle()` for static pages | `[web]` for `templates` |
| `send` | the send button's link format (`send.js` is the button) | standard library |
| `testing` | pytest fixtures: `signed_in`, `access`, `database_url`, `model_env`, a clean environment | pytest |
| `briefing` | briefing apps (infra plan 031): `week.toml`, the agents' answers as cards, the Today page; see [Briefing apps](briefing.md) | `[web]` for `mount`, psycopg for `PostgresStore` |
| `cli` | `nexpatch-app` | standard library |

`/.well-known/nexpatch-app` answers `{"contract", "id", "name", "owner",
"kind", "template", "design", "version", "revision"}`; version and revision
come from the image (`APP_VERSION`, `APP_REVISION`, set by the Dockerfile);
`template` is null in a contract 1 app.

## Commands

| Command | What |
|---|---|
| `nexpatch-app new` | start an app; see [Templates](templates.md) |
| `nexpatch-app check [DIR]` | check an app folder against the contract; `--site site.toml` also checks its id and owner |
| `nexpatch-app check --live URL [DIR]` | check a running app, in any language, against the contract; exit 1, one line per problem |
| `nexpatch-app page add` | add a page; see [Pages](pages.md) |
| `nexpatch-app labels` | print the image's labels; `--build-args` and `--docker-args` give the Dockerfile's `APP_*` arguments |
| `nexpatch-app bundle DIR` | a static app's page as one HTML file; see [Design](design.md) |
| `nexpatch-app id` | a fresh app id, for example for a copy of another app |
| `nexpatch-app kind [DIR]` | `container`, `static` or `folders`, for CI |

## Install

`nexpatch-app new` writes this for you.

Apps depend on the **wheel attached to a release**:

```toml
dependencies = [
    "nexpatch-app[web] @ https://github.com/NexPatch/app-kit/releases/download/vX.Y.Z/nexpatch_app-X.Y.Z-py3-none-any.whl",
]
```

`uv lock` records its hash in `uv.lock`; `uv sync --locked` in CI and in the
Docker build fetches it without a token and without git (a `git+https` URL
would need git in the image). The `web` extra brings FastAPI, Jinja2 and
httpx for `platform` and `design`, and prometheus-client for `/_app/metrics`;
`config`, `send` and the CLI need only the standard library (`new` downloads
with httpx when it is there).

**The AgenticOS `appdev` sandbox is offline**, so its image must have the kit
installed (NexPatch/infra `stacks/agenticos`, done there):

```bash
uv pip install --system "nexpatch-app[web] @ https://github.com/NexPatch/app-kit/releases/download/vX.Y.Z/nexpatch_app-X.Y.Z-py3-none-any.whl"
```

## Tools and data

Declared in app.toml as `[[provides]]` and `[data]`; the rules:
[Provided tools](../contract/CONTRACT.md#provided-tools) and
[Data rules](../contract/CONTRACT.md#data-rules).

| In the package | What |
|---|---|
| `@platform.tool(name, description)` | a function typed `(data: InModel[, call: platform.ToolCall]) -> OutModel` (Pydantic) becomes a tool: listed with its JSON Schemas at `GET /_app/tools`, run at `POST /_app/tools/<name>` (400 on bad input, 404 unknown; `platform.ToolError(message, status)` for other answers) |
| `platform.ToolCall` | `caller` (`X-NexPatch-Caller`: an app id or `agent:<name>`), `user`, `email` (`X-Forwarded-User`/`-Email`), `roles` (the agent's, `X-NexPatch-Roles`; see [Roles](roles.md)) |
| `await platform.call_tool(app, tool, payload, user=None)` | POST `${TOOLS_URL}/tools/<app>/<tool>` through the relay with the app's relay token (`TOOLS_API_KEY_FILE`, which apphost gives an app with a grant `uses`; else `AGENTS_API_KEY_FILE`); the grant is `uses = ["<app>:<tool>"]` in site.toml; raises `platform.ToolError` with the status |
| `platform.data_export(fn)`, `platform.data_delete(fn)` | `fn(email)` returns the person's records (a list of dicts) or how many were deleted (an int); served at `GET /_app/data/export?user=` and `POST /_app/data/delete?user=` when `personal = true` |

`platform.setup(app)` adds the routes for a contract 3 app; the tools and
handlers are read at each request, so they may be registered after `setup`.

## Health

`platform.setup(app)` answers the contract's
[`/_app/` endpoints](../contract/CONTRACT.md#the-_app-endpoints), with one
readiness check per need. The kit's `database`, `model` and `agents` checks give
up after 2 s.

An app adds its own: `platform.add_check(name, fn, critical=True)`; `fn` is
sync or async, passes by returning None or True, fails by raising or by
returning a string (the `detail`, up to 200 characters, no secrets). A check
named like a need replaces the kit's; `platform.remove_check(name)` takes one
away. For a worker loop: `platform.add_check("jobs",
platform.heartbeat_check(last_beat))`, where `last_beat()` returns the last
heartbeat's `time.time()` or None.

## Metrics

The contract's own metrics, with fixed label sets:

| Metric | Type | Labels |
|---|---|---|
| `app_info` | gauge, always 1 | `version`, `revision`, `contract`, `template` |
| `app_http_requests_total` | counter | `method`, `route` (the route's pattern, `/items/{id}`; `<unmatched>` for a 404 without a route), `status` (`2xx` … `5xx`) |
| `app_http_request_duration_seconds` | histogram (.005 … 10 s) | `method`, `route` |
| `app_ready` | gauge, the last readiness answer (1 ok or degraded, 0 down) | – |
| `app_jobs` | gauge (jobs template) | `state` |
| `app_job_duration_seconds` | histogram, 1 s … 1 h (jobs template) | `kind`, `result` |

Requests under `/_app/`, `/_kit/`, `/_brand/` and `/static/` are not counted.
An app's own metrics come from `platform.metrics.counter(name, doc,
labels=())`, `.gauge(...)` and `.histogram(..., buckets=None)`: names start
with `app_` and never take one of the contract's; asking again for the same
name returns the same metric. The jobs template's two metrics come from
`jobs = platform.metrics.jobs()`: `jobs.set_counts({"queued": 2, ...})`
(every state not given is 0) and `jobs.observe(kind, result, seconds)`.

## Logs

The log lines are the contract's ([Logs](../contract/CONTRACT.md#logs)).
`log_json=False` leaves logging alone. `platform.request_id()` returns the
request id, taken from `X-Request-Id` or made, and sent back in that header.
uvicorn's own access log is off; start uvicorn with `log_config=None` so it
keeps the JSON lines.

## Encrypt the app's files

apphost (0.11.0 or newer) gives every app with `volume` a key in the file
`DATA_KEY_FILE` names: 32 random bytes as URL-safe Base64, made once, never
replaced, in the same restic backup as the volume. With the `crypto` extra
(`nexpatch-app[web,crypto]`, which brings `cryptography`) the app encrypts
what it stores in `/data`:

```python
from nexpatch_app import platform

# atomic
platform.write_encrypted(path, json.dumps(interview).encode())
# also reads an old plain file
interview = json.loads(platform.read_encrypted(path))
# bytes in, bytes out
token = platform.encrypt(data)
data = platform.decrypt(token)
# not ready without a usable key
platform.add_check("data_key", platform.check_data_key)
```

The format is Fernet (AES-128-CBC with HMAC-SHA256): a changed or foreign file
raises `platform.DecryptError` instead of being read. `read_encrypted` returns a
file that is not a token as it is, so files written before encryption still
read; write them back to encrypt them, then pass `allow_plain=False`. The file
may hold several keys, one per line: the first encrypts, all decrypt.

What it protects: a copied disk or snapshot. Backups are protected by restic
only (the key is in the same backup), and nothing here protects against root
on the host. Locally, point `DATA_KEY_FILE` at a file with a key from
`python -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'`.
