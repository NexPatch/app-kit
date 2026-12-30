# Platform

The Python package `nexpatch-app` gives an app everything the contract asks
for. One call does most of it:

```python
from nexpatch_app import platform

platform.setup(app, config=CONFIG)
```

It adds the health, metrics, tool and data endpoints, the kit's CSS and
scripts, the security headers, the request id and JSON logs. What the endpoints
answer is in [the contract](../contract/CONTRACT.md#the-_app-endpoints).

## Commands

| Command | What |
|---|---|
| `nexpatch-app new` | start an app; see [Templates](templates.md) |
| `nexpatch-app check [DIR]` | check an app folder against the contract; `--site site.toml` also checks its id and owner |
| `nexpatch-app check --live URL [DIR]` | check a running app, in any language; exit 1, one line per problem |
| `nexpatch-app page add` | add a page; see [Pages](pages.md) |
| `nexpatch-app labels` | print the image's labels; `--build-args` and `--docker-args` give the Dockerfile's `APP_*` arguments |
| `nexpatch-app bundle DIR` | a static app's page as one HTML file; see [Design](design.md#static-pages) |
| `nexpatch-app id` | a fresh app id |
| `nexpatch-app kind [DIR]` | `container`, `static` or `folders`, for CI |

## Install

`nexpatch-app new` writes this for you. An app depends on the wheel of a
[release](https://github.com/NexPatch/app-kit/releases):

```toml
dependencies = [
    "nexpatch-app[web] @ https://github.com/NexPatch/app-kit/releases/download/vX.Y.Z/nexpatch_app-X.Y.Z-py3-none-any.whl",
]
```

Use the wheel, not a `git+https` address: it needs no token and no git in the
image, and `uv.lock` records its hash. The offline AgenticOS sandbox has the
kit in its image already (NexPatch/infra `stacks/agenticos`).

| Extra | Brings |
|---|---|
| `web` | FastAPI, Jinja2, httpx, prometheus-client |
| `crypto` | `cryptography`, to [encrypt files](#encrypt-the-apps-files) |

Without extras, `config`, `send` and the commands work with plain Python.

## Tools and data

Declare tools as `[[provides]]` and data as `[data]` in app.toml; the contract
has the rules for [tools](../contract/CONTRACT.md#provided-tools), with an
example, and for [data](../contract/CONTRACT.md#data-rules).

| Call | What |
|---|---|
| `@platform.tool(name, description)` | makes a function a tool. Its input and output are Pydantic models: `(data: InModel, call: platform.ToolCall) -> OutModel`; `call` is optional |
| `platform.ToolCall` | who calls: `caller` (an app id or `agent:<name>`), `user`, `email`, `roles` ([Roles](roles.md)) |
| `platform.ToolError(message, status)` | raise it to answer with another status |
| `await platform.call_tool(app, tool, payload, user=None)` | calls another app's tool. Needs the grant `uses = ["<app>:<tool>"]` in site.toml; raises `platform.ToolError` |
| `platform.data_export(fn)` | `fn(email)` returns the person's records, a list of dicts |
| `platform.data_delete(fn)` | `fn(email)` deletes them and returns how many |

An app with `personal = true` needs both data functions. Tools and data
functions may be registered after `setup`.

## Health

The kit checks each need the app has (database, volume, model, agents). Add a
check of your own:

```python
platform.add_check("search", fn, critical=True)
```

- `fn` may be sync or async. It passes with None or True. It fails when it
  raises or returns a text (up to 200 characters, no secrets).
- A failing critical check makes the app `down`, and apphost does not switch to
  it on a deploy. Another failing check only makes it `degraded`.
- A check has 2.5 s; the kit's own for the database, the model and the agents
  give up after 2 s.
- A check with a need's name replaces the kit's. `platform.remove_check(name)`
  removes one.
- For a worker use `platform.heartbeat_check(last_beat)`, where `last_beat()`
  returns the last `time.time()` or None.

## Metrics

```python
sent = platform.metrics.counter("app_mails_sent_total", "Mails sent", labels=("kind",))
```

There are also `.gauge(...)` and `.histogram(..., buckets=None)`. Names start
with `app_`; the same name returns the same metric. These are taken:

| Metric | Type | Labels |
|---|---|---|
| `app_info` | gauge, always 1 | `version`, `revision`, `contract`, `template` |
| `app_http_requests_total` | counter | `method`, `route`, `status` (`2xx` … `5xx`) |
| `app_http_request_duration_seconds` | histogram, .005 … 10 s | `method`, `route` |
| `app_ready` | gauge: 1 ok or degraded, 0 down | – |
| `app_jobs` | gauge (template `jobs`) | `state` |
| `app_job_duration_seconds` | histogram, 1 s … 1 h (template `jobs`) | `kind`, `result` |

`route` is the pattern, such as `/items/{id}`, or `<unmatched>`. Requests under
`/_app/`, `/_kit/`, `/_brand/` and `/static/` are not counted.

The two job metrics come from `jobs = platform.metrics.jobs()`:
`jobs.set_counts({"queued": 2, ...})` (a state not given is 0) and
`jobs.observe(kind, result, seconds)`.

## Logs

Logs are JSON lines ([Logs](../contract/CONTRACT.md#logs)). Start uvicorn with
`log_config=None` so it keeps them. `platform.request_id()` returns the
request's id; `log_json=False` in `setup` leaves logging alone.

The version and revision an app reports come from `APP_VERSION` and
`APP_REVISION`, which its Dockerfile sets.

## Encrypt the app's files

An app with `volume` gets its own key from apphost. With the `crypto` extra it
can encrypt what it stores in `/data`:

```python
from nexpatch_app import platform

platform.write_encrypted(path, json.dumps(interview).encode())
interview = json.loads(platform.read_encrypted(path))
platform.add_check("data_key", platform.check_data_key)  # not ready without a usable key
```

`platform.encrypt(data)` and `platform.decrypt(token)` do the same for bytes.
A changed or foreign token raises `platform.DecryptError`.

- **It protects** a copied disk or snapshot. It does not protect against root on
  the host, and the backup holds the key next to the files.
- **Old plain files** still read. Write them back to encrypt them, then pass
  `allow_plain=False`.
- **The key** is in the file `DATA_KEY_FILE` names, 32 random bytes as URL-safe
  Base64. With several keys, one per line, the first encrypts and all decrypt.
- **The format** is Fernet (AES-128-CBC with HMAC-SHA256).

On your own computer, make a key and point `DATA_KEY_FILE` at the file:

```bash
python -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'
```

## Modules

Most apps need only `platform`, `design`, `pages` and `jobs`.

| Module | What | Needs |
|---|---|---|
| `platform` | the calls on this page, the signed-in person, the database, the model and agents | `[web]` |
| `design` | `templates(dir)` with `nexpatch/base.html`; `bundle()` for static pages | `[web]` for `templates` |
| `pages` | words, times and one way to render a page; see [Pages](pages.md) | `[web]` |
| `jobs` | the job queue, its worker and page; see [Jobs](jobs.md) | `[web]`, psycopg |
| `db` | runs the app's SQL migrations, in order, once each | psycopg |
| `testing` | pytest fixtures: `signed_in`, `access`, `database_url`, `model_env` | pytest |
| `config` | reads and checks app.toml | – |
| `look` | icons, the picture band, density; see [Design](design.md) | – |
| `handoff` | files between an agent's sandbox and the app ([contract](../contract/CONTRACT.md#files-from-and-to-a-sandbox)) | `[web]` |
| `briefing` | [briefing apps](briefing.md) | `[web]`, psycopg |
| `send` | the send button's link format; see [Static apps](static-apps.md) | – |
| `cli` | the commands | – |

`platform` passes on what `tools`, `agent`, `panel`, `roles`, `crypto` and
`telemetry` hold, so import it from there. `frame`, `views`, `viewcheck` and
`faces` are the kit's own.
