# app-kit

The **contract**, the **bootstrap package**, the **design kit** and the **one
CI workflow** of every NexPatch app, hosted (a container apphost runs) or
static (a page with a send button). Why:
[NexPatch/infra plan 030](https://github.com/NexPatch/infra/blob/develop/planning/030-app-contract-and-static-apps.md)
(D203, D205, D206, D213), building on plan 023 (hosted apps). Contract 2,
the health and metrics endpoints and the templates:
[plan 036](https://github.com/NexPatch/infra/blob/develop/planning/036-app-templates.md)
(D248–D252). Contract 3, provided tools, data rules and the canary:
[plan 037](https://github.com/NexPatch/infra/blob/develop/planning/037-app-contract-v3.md)
(D253–D258).

**The contract's only home is [contract/CONTRACT.md](contract/CONTRACT.md)**
(the whole contract in one document, with its changelog) and
[contract/app.schema.json](contract/app.schema.json) (D253). This README
explains the package and the tools that implement it. Changes to the
contract are proposed as issues here and decided in a plan.

| Part | Where | Replaces (before plan 030, copied into every app) |
|---|---|---|
| The contract (v3; v2, and v1 until 2027-03-31) | [contract/CONTRACT.md](contract/CONTRACT.md), [contract/app.schema.json](contract/app.schema.json) | the rules inside each `app/appconfig.py` |
| Python package `nexpatch-app` | [src/nexpatch_app/](src/nexpatch_app/) | `app/appconfig.py`, `app/platform.py`, `app/db.py`, `templates/base.html`, `static/style.css` |
| CLI `nexpatch-app` | `new`, `id`, `check`, `labels`, `kind`, `bundle` | `python -m app.appconfig`, the manual "Use this template" steps |
| Reusable workflow | [.github/workflows/app.yml](.github/workflows/app.yml) | `checks.yml`, `image.yml`, `pr-title.yml` |
| GitHub App "NexPatch Review" | [review-app/](review-app/) | (new: Grace's check run, D207) |

This repository is public (D205), so CI, Docker builds and the offline
sandbox install the kit without a token. It holds no secrets.

## The contract: declare in app.toml, grant in site.toml

The full rules, endpoints and changelog: [contract/CONTRACT.md](contract/CONTRACT.md).
Below is the short version of contract 2's keys; contract 3 adds `tier`,
`review_by`, `[[provides]]` and `[data]` ([Contract 3](#contract-3-tools-and-data)).

An app **declares** what it is in `app.toml`. A person **grants** what it
may do in the installation's `site.toml` `[[apps.app]]` (NexPatch/site-nexpatch
for ours): who may open it, public paths, its needs, limits. Neither replaces
the other.

```toml
contract = 2                      # contract version, checked by every tool
id = "app_7kq2m9x4tc"             # set once at creation, never changes
name = "angebote"                 # address and repository; may be renamed
kind = "container"                # or "static"
template = "web"                  # page (static), web or jobs (container)
owner = "fabian"                  # a person's Keycloak username, accountable
title = "Angebote"
description = "Track offers"
design = "nexpatch/1"             # version 1 of the --np-* token contract
port = 8000                       # container only
needs = ["database"]              # container only: database, volume, model, agents
```

| Key | Kind | Rule |
|---|---|---|
| `contract` | all | `3` (current), `2` (accepted, `check` warns); `1` is still accepted until 2027-03-31 at the latest |
| `template` | all, contracts 2 and 3 (required there) | `page` for `kind = "static"`; `web` or `jobs` for `kind = "container"`. `jobs` needs `"database"` and `"volume"` in `needs` |
| `id` | all | `app_` and 10 characters of Crockford's base32 (`0-9 a-z` without `i l o u`); `nexpatch-app id` makes one. Unique in the installation. app-template's own id (`app_284zmvtnxm`) is refused for any other name |
| `name` | all | `^[a-z][a-z0-9-]{1,29}$`; not `www`, `api`, `mcp`, `oauth2`, `admin`, `apps`, `bridge`, `preview` |
| `kind` | all | `container` or `static` |
| `owner` | all | `^[a-z][a-z0-9._-]{1,62}$`, a person, never a group |
| `title`, `description` | all | one line, up to 60 and 200 characters |
| `design` | all | `nexpatch/1` |
| `port`, `needs` | container | 1024–65535 (8000); any of `database`, `volume`, `model`, `agents` |
| `health` | container, contract 1 only | a path (`/healthz`). Contract 2 refuses it: its endpoints are fixed ([Health and metrics](#health-and-metrics-contract-2)) |
| `audience` | static | `members` or `public` |
| `recipient` | static | `mail:<address>`, `matrix:#<room>` or `nexana:<project>` |
| `fields` | static | the path of a JSON Schema of what the send button delivers |

Unknown keys are refused. `nexpatch_app.config` implements the schema; the
tests check that both accept and refuse the same files.

### The image's labels

A container app's image carries app.toml as labels; apphost reads them.

| Label | From |
|---|---|
| `ai.nexpatch.app.name`, `.port`, `.health`, `.needs` | as before plan 030 (`needs` comma-separated, fixed order); contract 2: `.health` is `/_app/health/ready`, for readers that only know the label |
| `ai.nexpatch.app.contract`, `.id`, `.owner`, `.kind`, `.design` | contract v1 and v2 (`.contract` is `"1"` or `"2"`) |
| `ai.nexpatch.app.template` | contracts 2 and 3: `page`, `web` or `jobs` (build argument `APP_TEMPLATE`) |
| `ai.nexpatch.app.tier`, `.review_by`, `.personal`, `.provides` | contract 3 only (`APP_TIER`, `APP_REVIEW_BY`, `APP_PERSONAL`, `APP_PROVIDES`) |
| `ai.nexpatch.app.look` | contract 3, only with `[look]` (`APP_LOOK`): `artwork=<key>,density=<density>` (plan 051, "The look") |
| `ai.nexpatch.app.roles` | contract 3, only with `[[role]]` (`APP_ROLES`): the role ids, comma-separated (plan 059, "Roles") |
| `org.opencontainers.image.revision` | the full commit the image was built from |

`nexpatch-app labels` prints them; `--build-args` and `--docker-args` give the
Dockerfile's `APP_*` arguments, and `python -m nexpatch_app.config --check` in
the Dockerfile fails the build when an argument differs from app.toml (a
contract 2 Dockerfile without `ARG APP_TEMPLATE` fails it too).

## Contract 3: tools and data

Contract 3 (plan 037) adds to app.toml (details: [CONTRACT.md](contract/CONTRACT.md)):

```toml
contract = 3
tier = "internal"                 # or "showcase" (may be shown to customers)
review_by = "2027-06-01"          # at most 183 days ahead when checked

[[provides]]                      # container only, optional, at most 20
name = "list_customers"
description = "Customers with open projects"

[data]                            # required
personal = false                  # true: serve /_app/data/export and /delete
owns = ["process interviews"]
reads_from = ["nexana:customers"] # nexana:<thing>, keycloak:people, drive, app:<app>
```

The image gets four more labels: `ai.nexpatch.app.tier`, `.review_by`,
`.personal` (`true`/`false`) and `.provides` (the tool names, comma-separated),
from the build arguments `APP_TIER`, `APP_REVIEW_BY`, `APP_PERSONAL`,
`APP_PROVIDES`.

| In the package | What |
|---|---|
| `@platform.tool(name, description)` | a function typed `(data: InModel[, call: platform.ToolCall]) -> OutModel` (Pydantic) becomes a tool: listed with its JSON Schemas at `GET /_app/tools`, run at `POST /_app/tools/<name>` (400 on bad input, 404 unknown; `platform.ToolError(message, status)` for other answers) |
| `platform.ToolCall` | `caller` (`X-NexPatch-Caller`: an app id or `agent:<name>`), `user`, `email` (`X-Forwarded-User`/`-Email`), `roles` (the agent's, `X-NexPatch-Roles`; see [Roles](#roles-who-may-do-what-plan-059)) |
| `await platform.call_tool(app, tool, payload, user=None)` | POST `${TOOLS_URL}/tools/<app>/<tool>` through the relay with the app's relay token (`TOOLS_API_KEY_FILE`, which apphost gives an app with a grant `uses`; else `AGENTS_API_KEY_FILE`); the grant is `uses = ["<app>:<tool>"]` in site.toml; raises `platform.ToolError` with the status |
| `platform.data_export(fn)`, `platform.data_delete(fn)` | `fn(email)` returns the person's records (a list of dicts) or how many were deleted (an int); served at `GET /_app/data/export?user=` and `POST /_app/data/delete?user=` when `personal = true` |

`platform.setup(app)` adds the routes for a contract 3 app; the tools and
handlers are read at each request, so they may be registered after `setup`.
`/.well-known/nexpatch-app` adds `tier`, `review_by`, `personal` and
`provides`.

`nexpatch-app check` warns on contract 2, fails on a `review_by` that has
passed or is more than 183 days ahead, and on `personal = true` without the
data handlers in `app/`. `nexpatch-app check --live URL [DIR]` compares the
served tools with app.toml's `[[provides]]` (DIR's, else the current folder's,
else well-known's), checks each tool's schemas, and calls both data endpoints
for an address of nobody when `personal = true`.

## Health and metrics (contract 2)

Fixed endpoints under the reserved prefix `/_app/`, answered by
`platform.setup(app)` for every container app (contract 1 apps get them too,
and keep their own `health` path). They are **never public**: apphost's
Traefik rules send them to apphost, which answers 404; apphost reads them on
the app network.

| Endpoint | Answer |
|---|---|
| `GET /_app/health/live` | `200 {"status": "ok"}`; calls nothing (the image's `HEALTHCHECK`) |
| `GET /_app/health/ready` | `{"status": "ok\|degraded\|down", "checks": {"<name>": {"status", "ms", "detail"?}}, "version", "revision", "contract", "template"}`; 200 for `ok` and `degraded`, 503 for `down` (apphost's deploy switch) |
| `GET /_app/metrics` | Prometheus text (`text/plain; version=0.0.4`) from the app's own registry |
| `GET /.well-known/nexpatch-app` | as before, plus `template` (null in a contract 1 app) |

**Readiness**: one check per need present in the environment, run
concurrently (each up to 2.5 s), the answer cached 5 s. A failing
**critical** check makes the app `down`, any other `degraded`.

| Check | When | What | Critical |
|---|---|---|---|
| `database` | `DATABASE_URL_FILE` set | `SELECT 1`, 2 s | yes |
| `volume` | `DATA_DIR` set | the folder exists and a file can be made in it | yes |
| `model` | `LLM_BASE_URL` set | `GET {LLM_BASE_URL}/models` with the key, 2 s | no |
| `agents` | `AGENTS_URL` set | the relay's list of granted agents (as `list_agents`), 2 s | no |
| `jobs` | the jobs template adds it | the worker's heartbeat is younger than 60 s | yes |

An app adds its own: `platform.add_check(name, fn, critical=True)`; `fn` is
sync or async, passes by returning None or True, fails by raising or by
returning a string (the `detail`, up to 200 characters, no secrets). A check
named like a need replaces the kit's; `platform.remove_check(name)` takes one
away. For a worker loop: `platform.add_check("jobs",
platform.heartbeat_check(last_beat))`, where `last_beat()` returns the last
heartbeat's `time.time()` or None.

**Metrics**: the contract's own, with fixed label sets:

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

**Logs**: JSON lines on stdout, `{"ts", "level", "logger", "msg",
"request_id"}` (`log_json=False` leaves logging alone). The request id comes
from `X-Request-Id` or is made, and is sent back in that header;
`platform.request_id()` returns it. One access line per counted request
holds the method, the route's pattern, the status and the duration: no
paths with values, no query strings, no bodies. uvicorn's own access log is
off; start uvicorn with `log_config=None` so it keeps the JSON lines.

**Check a running app** (any language) against all of this:

```bash
nexpatch-app check --live http://127.0.0.1:8000
```

It GETs live, ready, well-known and metrics and fails (exit 1, one line per
problem) when a status or shape differs, a required metric is missing (the
jobs ones only for `template = "jobs"`), or `app_info`'s labels disagree with
well-known. app-template's CI runs it against every template's image.

## Enforced in five places

No single place has to hold (plan 030, B4):

| Where | What it refuses | State |
|---|---|---|
| `nexpatch-app check` (locally, pre-push hook, sandbox, CI; `--live` against a running app) | an app.toml that breaks the schema; missing files; a Dockerfile without the labels; with `--site`, an id or owner that differs from `[[apps.app]]` or an id another app has | this repository |
| Org ruleset on `app-*` | a merge without `app / checks`, `grace / review` and a person's approval | plan 030 step 3 |
| apphost `deploy_app` | an image without the contract labels, a digest not from the `image` check run, an app not in `[[apps.app]]`, an id that differs from the listed one | apphost, plan 030 step 3 |
| site-nexpatch CI | an `[[apps.app]]` without a repository, or whose app.toml has another id or owner (`nexpatch-app check --site`) | plan 030 step 5 |
| Nightly drift check in infra | an `app-*` repository not on `app.yml@v1`, an owner who has left, a listed app never deployed | plan 030 step 5 |

## Start an app

```bash
uvx --from git+https://github.com/NexPatch/app-kit@v1 nexpatch-app new offers --owner fabian
cd app-offers && uv lock && git init
```

```
nexpatch-app new <name> --owner <user> [--template page|web|jobs] [--frontend] [--briefing]
                 [--title T] [--description D] [--into DIR] [--source DIR_OR_TARBALL] [--ref vX.Y.Z]
```

`new` writes the whole repository (a fresh id, an `app.toml` of the contract
the release's `template.toml` names: contract 3 from app-template 1.1.0 on,
with `tier = "internal"`, `review_by` 180 days from today and an empty
`[data]`; contract 2 from a release that names none) from a release of
[NexPatch/app-template](https://github.com/NexPatch/app-template) (D248):

| Template | For | Kind, needs |
|---|---|---|
| `page` | forms, landing and info pages | static (an AgenticOS page, never apphost) |
| `web` (the default) | internal tools, records, lists, dashboards | container, `database` |
| `jobs` | slow and multi-step work: files, pipelines | container, `database` and `volume`; a job queue in Postgres and a worker |

`--frontend` adds a Vite + React front end to `web` or `jobs`; `--briefing`
makes a web briefing app ([Briefing apps](#briefing-apps)). `--kind static`
still means `--template page`, `--kind container` means `web`.

**Where the templates come from**, the first found: `--source` (an
app-template folder or a release tarball); `$NEXPATCH_APP_TEMPLATES` (the
same); `/opt/nexpatch/app-template` (the AgenticOS `appdev` sandbox, which is
offline); else the release `--ref` (default: the newest, from GitHub's
`releases/latest`) downloaded from
`https://github.com/NexPatch/app-template/releases/download/<ref>/app-template-<version>.tar.gz`
and checked against its `.sha256`, without a token.

app-template's `template.toml` (format 1) names each template's layers and
the overlays; `new` lays `base/`, then the template's folders, then the
overlays (in `template.toml`'s order), a later file replacing an earlier one
of the same path. A part `dot-x` becomes `.x`; `@@NAME@@`, `@@ID@@`,
`@@OWNER@@`, `@@TITLE@@`, `@@DESCRIPTION@@`, `@@KIT_VERSION@@` and
`@@TEMPLATE@@` are filled in. `app.toml` is always written by `new`, never
taken from a layer; a layer's or overlay's `pages.toml` (`[nav]` and
`[[pages]]`, plan 045) goes into it instead, a later page with the same path
replacing an earlier one. The agent's face of a template (plan 049: `[agent]`,
`[[views]]` and `[[provides]]` with `effect`, `job` and `view`) is in
`pages.toml` too; each is taken whole from the last layer that names it, and
an empty one (`views = []`) removes it. An agent works the same way in its sandbox and hands the
folder to the app bridge (app-template's AGENTS.md); a copy of another app
must get a new `id` with `nexpatch-app id`, which `check` enforces.

## Install

Apps depend on the **wheel attached to a release**:

```toml
dependencies = [
    "nexpatch-app[web] @ https://github.com/NexPatch/app-kit/releases/download/v1.0.0/nexpatch_app-1.0.0-py3-none-any.whl",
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
uv pip install --system "nexpatch-app[web] @ https://github.com/NexPatch/app-kit/releases/download/v1.0.0/nexpatch_app-1.0.0-py3-none-any.whl"
```

## Roles: who may do what (plan 059)

An app that lets not everybody do everything declares its roles in app.toml;
who has them is granted in site.toml. Optional; the rules are in
[CONTRACT.md, "Roles"](contract/CONTRACT.md#roles).

```toml
[[role]]
id = "maker"
title = { de = "Macht Beiträge", en = "Makes posts" }
description = { de = "Erstellt und ändert Beiträge", en = "Creates and changes posts" }
tools = ["make_post", "job_cancel"]   # every [[provides]] tool is named by a role

[[role]]
id = "approver"
title = { de = "Gibt frei", en = "Approves" }
description = { de = "Gibt Beiträge frei", en = "Approves posts" }
includes = ["maker"]
people_only = true                    # no agent ever gets it
```

| In the package | What |
|---|---|
| `platform.require_role("approver")` | a FastAPI dependency returning the `User`: 401 without sign-in, 403 without the role; in `log` mode it logs and lets through |
| `platform.may(user, "approver")` | show or hide a button; every template has it: `{% if may(user, "approver") %}`. True in `log` mode. It protects nothing: the route needs `require_role` |
| `platform.may(call, "maker")` | the same for a `ToolCall`, to tell an agent less: true with the role, while agents are on `log`, and for another app (its grant is the tool; never for a `people_only` role) |
| `platform.need_role(call, "maker")` | in a tool, for a part that needs more than calling it: `ToolError` 403, or only a log line in `log` mode |
| `platform.role_info("approver")` | `RoleInfo(id, title, description, groups)` for a sentence on a page: the texts in the installation's language, the groups that have the role, also through one that includes it; every template has it |
| `platform.roles_of(user)` | the person's roles, includes expanded; the truth in both modes |
| `ToolCall.roles` | the calling agent's roles. The kit has already refused a tool none of them names |

```python
@app.post("/posts/{id}/approve")
def approve(id: int, user: platform.User = Depends(platform.require_role("approver"))): ...
```

**The kit's own parts**: say who may use the agent window with `[agent] role =
"maker"`; without it nobody gets the window in an app with roles. Cancel, Start
again and Dismiss on the job page are for a role that names `job_cancel`; the
app's own routes behind the first two still need `require_role`.

**Hooks that know who looks**: `@platform.state`, `@platform.state_extra` and
`@platform.job_result` may take a parameter `viewer` (a `ToolCall`, a `User`
or None) and leave out what `platform.may(viewer, "maker")` does not allow. A
`job_result` hook without it is not called for an agent that may not start
such jobs: its `job_status` has no `result`.

```python
@platform.job_result
def job_result(job, viewer) -> dict:
    if job.state != "done" and not platform.may(viewer, "maker"):
        return {}
    ...
```

A misspelt role is an error where the route is declared. The Dockerfile takes
`APP_ROLES` in both `ARG` lines and sets the label
`ai.nexpatch.app.roles="$APP_ROLES"`. Without `NEXPATCH_ACCESS` nobody has a
role, so a **local run** sets it:

```bash
NEXPATCH_ACCESS='{"people":"enforce","agents":"enforce","access":[{"role":"approver","groups":["staff"]}]}'
```

`nexpatch-app check --live` with the same variable set also checks that an
agent without a role is refused every tool.

In tests, the fixture `access` gives every role a group of its own:
`access.person("approver")` and `access.person()` are the headers of a person
with and without the role, `access.agent("maker")` those of an agent's tool
call, `access.set(people="log")` changes the mode.

## The agent's face (plan 049)

An app is work an agent can hand off (infra plan 049, D345–D351): it gives
the agents that use it its state, its guide, what each tool does and views of
its results in the chat. All optional in contract 3; details:
[CONTRACT.md, "The agent's face"](contract/CONTRACT.md#the-agents-face).

```toml
[[provides]]
name = "make_post"
description = "Start a post from a brief; answers at once with the job"
effect = "change"                 # read, change or outside (only outside waits for a person)
job = "post"                      # template jobs: the kind of job it starts
view = "job"                      # the view the chat draws with the answer

[agent]
state = true                      # GET /_app/state and the tool `state`
guide = "agent.md"                # short part (before a line ---): instructions; long part: tool `guide`
window = false                    # plan 057: turns the agent window off (it is on with a database)

[[views]]
name = "job"
layout = "job"                    # card, table, state, job or media; or template = "app/views/x.html"
```

| In the package | What |
|---|---|
| `@platform.state` | `fn()` returns the state (`summary`, `attention`, `counts`; a dict or `platform.State`); the kit adds `updated` and refuses one beyond the limits. A `jobs` app without one answers from its jobs |
| `platform.job_tool(name, description, InModel, prepare=None)` | a provided tool that queues a job of the kind app.toml's `job` names and answers at once with `{"job", "state", "href"}` (`platform.JobStarted`); `prepare(data, call)` makes the job's input |
| `platform.job_page("/posts/{id}")` | the job's page in the app (default `/jobs/{id}`), linked from a job tool's answer and `job_status` |
| `@platform.job_result` | `fn(job)` returns what `job_status` adds to a finished job's `result` (a dict) |

The kit serves `GET /_app/agent` for every contract 3 app, and the reserved
tools `state`, `guide`, `job_status` (for views) and `job_cancel` where they
apply. An app with an agent's face carries two more labels, `agent` and
`views` (build arguments `APP_AGENT`, `APP_VIEWS`). `nexpatch-app check`
checks agent.md (its limits, and that the image gets it) and warns on a
provided tool without `effect`; `check --live` checks `/_app/agent`, the
state and the reserved tools.

### Views: results in the chat

A view is what the chat draws with a tool's result (MCP Apps, as AgenticOS
draws it). Declare it in `[[views]]`, name it on a tool (`view = "posts"`),
and the kit serves `GET /_app/views/<name>`: one self-contained document
(the kit's CSS, the bridge, the words in the installation's language, the
fallback tokens the relay replaces), at most 512 KiB, loading nothing from
elsewhere. The five layouts draw the tool's `structuredContent`:

| Layout | Draws |
|---|---|
| `card` | one record: `title` or `name`, a `state` badge, the other fields |
| `table` | `rows` (or the first list of objects), sortable; a row's `href` opens it in the app |
| `state` | the app's state: `summary`, `counts`, `attention` |
| `job` | a job tool's answer, then `job_status` until it ends; *Cancel* while it runs. The view with layout `job` is named `job` |
| `media` | `media`/`image` (a `data:image/...;base64,` address or `{src, alt, caption}`), `title`, `text` |

Every layout shows `used` (what the result was made from) and `check` (what
the person should check), and ends with "Open in <app>" (from
`APP_BASE_URL`). A field's label is the app's word `field_<key>`. An app's
own view is a template that extends `nexpatch/views/base.html` and sets
`window.NPView = {draw: function (data, kit) {...}}` in its block `draw`;
it sets data only as text. The tool `state` draws a view named `state`.

In tests, `testing.render_view("posts", {"rows": [...]})` returns the
document, its `problems`, a `preview` to open in a browser, and with Node on
PATH what the view drew (`text`, one line per element), the tools it called
and the links it opened; `answers` and `actions` drive it (a job's polling,
a click). `nexpatch-app check` refuses an own view that loads from elsewhere
or does not extend the base; `check --live` fetches each view.

## Your app's agent: nothing to install (plan 057)

Every container app with a database has its agent, as AgenticOS draws its
own assistant: a round launcher at the bottom right with the agent's face
that opens a chat window with a header (*New conversation*, *⋯* with
*Conversations*, *Close*), a welcome with ways to start, each person's own
conversations (D406), answers as they are written with the tool steps as
quiet rows (D407), a question card when the agent asks back, a failure
notice with *Retry*, and a composer. The look, the sizes and the faces are
ported from AgenticOS's frontend (`faces-NOTICE.txt`): the face is the blob
AgenticOS draws from the agent's handle and colour (`nexpatch_app.faces`,
equal to AgenticOS's own SVG, `tests/test_faces.py`), or its uploaded
picture through the relay.

**To have it:** the installation grants the app an agent in site.toml
(`[[apps.app]] agents = ["Iris"]`, lead first); apphost passes it as
`NEXPATCH_AGENTS`. The app needs `database` (its conversations) and, to ask
the agent, `agents` (the relay). Nothing else: no app.toml key, no template,
no worker (the window makes its tables and runs its jobs itself on its first
request; an app with a `jobs.Worker` runs them there).

**What an app may add**, all optional:

```toml
[[agent.start]]             # up to 4 ways to start; then the kit's "What am I looking at?"
label = "start_post"        # a key of the app's WORDS (de and en): the tile
ask = "start_post_ask"      # a key of WORDS: what the agent is asked ({agent}, {page})
icon = "image"              # a Lucide icon of the kit
```

- its own word `agent_lead_line` (the welcome's line on what the agent does)
  and words `tool_<name>` for its tools' steps;
- on an item's page `{% block agent_about %}post:{{ post.id }}{% endblock %}`
  with `@platform.agent_about("post")`, so messages there are about it;
- `{% block agent_note %}` on an item's page: plain text the window shows
  under its header as the agent's note on the item;
- `platform.agent_attach(url, accept)`: people may give the agent files in
  its window (dropped, pasted, the paperclip); each goes to the app's own
  `url` as the body (`X-File-Name`, `X-Np-Attach: 1`), the app keeps it
  where its files live and answers `{"about", "title", "picture",
  "existing"}`: the file becomes a chip of the message.
- `ask_button(about, label)` on the work, which opens the window with the
  message sent; `send=False` puts the words into the window's composer (a
  new conversation about the item) for the person to finish there.

`[agent] window = false` turns it off; `[agent] waits = false` leaves "What
waits for you" out of the window (the app's pages list it; the launcher's
dot stays); `[agent] panel = true` (plan 051's name) changes nothing. "What waits for you" and "Now" show only in an app
with a state or jobs. `nexpatch-app check` warns when agents are granted but
the app has no database.

**Reuse in another app.** The window is the kit's: bump `nexpatch-app` (the
kit-bump lane of plan 045 does it for every app) and grant the agent in
site.toml; the app shows its agent at once, in the same look. Nothing is
copied into the app, so a fix in the kit reaches every app with the next
bump.

Without a script every form posts and `/_kit/agent` is the window as a page
(also the one to open on a phone).

| Part (`nexpatch/agent.html`) | What |
|---|---|
| `ask_button(about, label, text=None, action=None, busy=None, send=True, subject=None, picture=None)` | "Ask on the work": a button that hands the item to the agent: the window opens with the message sent, in a new conversation. `label` is the app's words, verb + noun ("Ask {agent} for a video from this template"); `text` (default the label) is what the agent is asked; `action` posts to the app's own route instead (it gets `about`, `back` and `text`); `send=False` fills the window's message instead, with the item as a chip (`subject`, `picture`) |
| `add_button(about, subject, picture=None, label=None)` | "Add to {agent}": one more chip in the window's message, the conversation goes on; a person gathers several items (a template, a material, a piece) and says what to make of them. The agent reads each, first in `about`, the others with it (`Message.also`) |
| `ask_form(about=None, placeholder=None)` | a box on the page that starts a new conversation about the item |
| `agent_face(agent, size)` | an agent's face, as AgenticOS draws it |
| `with_agent(about=None, waits=True)`, `agent_panel(...)`, `agent_bar(...)` | plan 051's: `with_agent` draws only the work (its `about` goes to the window), the others nothing; `nexpatch-app check` says they can go (A6) |

**The routes** (the person's own conversations only): `POST
/_kit/agent/send`, `POST /_kit/agent/answer`, `POST /_kit/agent/cancel`,
`GET /_kit/agent/conversations`, `GET /_kit/agent/c/<id>`, `GET
/_kit/agent/m/<id>` and its stream `GET /_kit/agent/m/<id>/events`, `GET
/_kit/agent` (the page), `GET /_kit/agent/face/<handle>` (an agent's
picture, else its blob); `POST /_kit/agent/ask` and `GET /_kit/agent/thread`
stay for plan 051's parts. A message is the kit's job `agent_ask`: it starts
the run (`platform.start_agent`), follows its events (`platform.agent_events`,
else a poll with `platform.agent_request`) and keeps the answer; the
browser's stream only shows it, so a closed tab loses nothing.

**Items.** `about` is `"<kind>:<id>"`; the app says what it is:

```python
@platform.agent_about("post")
def post_about(post_id: str) -> platform.About | None:
    post = store.get(UUID(post_id))
    if post is None:
        return None  # the ask answers "gone"
    return platform.About(
        post.title,  # in the thread and the prompt
        context=post.brief,  # plain text after the person's words
        conversation=post.conversation,  # plan 051's thread only: the window keeps each person's own
        href=f"/posts/{post_id}",
    )
```

The kind `job` also names what the app's running jobs work on. Mark the
steps the agent does, and give them words:

```python
jobs.Kind("Script", (jobs.Step("write", run=write, agent=True), jobs.Step("fetch", run=fetch)))
WORDS = {"en": {"step_write": "{agent} writes the script"}, ...}
```

and the panel says "Iris writes the script for *Agent team teaser*".

**A question** is the kit's job `agent_ask`: `platform.run_agent(<lead>,
prompt, conversation=..., user=<who asked>)` through the relay (plan 032), as
the app's non-person account (D222), so the prompt names the person and the
item until the relay knows the person (D362). The answer shows in the panel;
while it is awaited the thread reloads itself every 5 seconds. The person
who asked can cancel it. A person has at most three open questions. The kit's
questions never appear in `jobs.recent()`, `jobs.counts()` or the app's
state.

| In Python | What |
|---|---|
| `platform.agents()`, `platform.lead_agent()` | the agents the app runs (`Agent`: `slug`, `name`, `role`, `portrait`, `lead`, `initials`), lead first; `[]`/None without any |
| `platform.agent_now(words=WORDS)` | `AgentNow`: `agent`, `working` (`Work`: the job, its step, the line in three parts, `href`), `waiting` (`Waiting`: `title`, `why`, `href`, `since`, `state`) |
| `platform.agent_thread(about=None)` | the thread, newest first (`Message`, `state`: `pending`, `answered`, `failed`, `cancelled`) |
| `@platform.agent_about(kind)`, `platform.About` | how the app resolves its items |

The thread is the app's: everyone who may open the app sees it, and the box
says so (D350). It holds who asked, never more about people.

In tests, the fixtures `panel_agents` (`NEXPATCH_AGENTS` with Iris and Lina)
and `agent_relay` (a `FakeAgents` that answers the questions at once:
`agent_relay.agents["Iris"] = lambda prompt: "..."`, `agent_relay.prompts`)
run a question end to end: `panel.ask(...)`, then
`jobs.Worker().run_one(kit=True)`.

## The package

| Module | What | Needs |
|---|---|---|
| `config` | read and check app.toml, the labels | standard library |
| `platform` | `setup(app)` (`/_app/health/live`, `/_app/health/ready`, `/_app/metrics`, a contract 1 app's health path, `/.well-known/nexpatch-app`, contract 3's `/_app/tools` and `/_app/data/`, `/_kit/`, `/_brand/`, security headers, request metrics, request id, JSON logs); `add_check`, `metrics`; the signed-in person from the gate; database, volume, model relay, AgenticOS agents through the relay; `tool`, `call_tool`, `data_export`, `data_delete`; forms | `[web]` |
| `tools` | what `platform` re-exports for contract 3's tools and data endpoints | `[web]` |
| `agent` | what `platform` re-exports for the agent's face (plan 049): state, guide, reserved and job tools | `[web]` |
| `roles` | the rules behind `platform`'s `roles_of`, `require_role` and `may` (plan 059) | standard library |
| `views` | the views at `/_app/views/` (plan 049); `viewcheck` holds their rules (standard library) | `[web]` |
| `crypto` | what `platform` re-exports to encrypt the app's own files with the data key (`DATA_KEY_FILE`): `encrypt`, `decrypt`, `write_encrypted`, `read_encrypted`; see [Encrypt the app's files](#encrypt-the-apps-files) | `[crypto]` |
| `telemetry` | what `platform` re-exports for health, metrics and logs | `[web]` |
| `db` | the app's SQL migrations, in order, once each | psycopg (the app's) |
| `design` | `templates(dir)` with `nexpatch/base.html`; `bundle()` for static pages | `[web]` for `templates` |
| `send` | the send button's link format (`send.js` is the button) | standard library |
| `testing` | pytest fixtures: `signed_in`, `access`, `database_url`, `model_env`, a clean environment | pytest |
| `briefing` | briefing apps (infra plan 031): `week.toml`, the agents' answers as cards, the Today page; see [Briefing apps](#briefing-apps) | `[web]` for `mount`, psycopg for `PostgresStore` |
| `cli` | `nexpatch-app` | standard library |

`/.well-known/nexpatch-app` answers `{"contract", "id", "name", "owner",
"kind", "template", "design", "version", "revision"}`; version and revision
come from the image (`APP_VERSION`, `APP_REVISION`, set by the Dockerfile);
`template` is null in a contract 1 app.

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

## Design: the brand's tokens, no colours of its own (D213)

`design = "nexpatch/1"` means **version 1 of the `--np-*` token contract** of
the brand kit (NexPatch/infra plan 020, D132: `--np-page`, `--np-card`,
`--np-tile`, `--np-fg`, `--np-muted`, `--np-sep`, `--np-line`, `--np-chev`,
`--np-accent`, `--np-accent-strong`, `--np-green`, `--np-red`, `--np-radius`,
`--np-font`), not a palette. The kit carries **no colour values**: its CSS
(`shell.css`, `app.css`) and its layout use only `var(--np-*)`, and a test
fails on any colour literal.

| Path | Served by | What |
|---|---|---|
| `/_brand/tokens.css`, `/_brand/logo.svg`, `logo-dark.svg`, `icon.svg`, `fonts.css` (+ `font-*.woff2`) | apphost, from the installation's brand kit; the app's own copy is the fallback: neutral, with the app's title for a logo | the colours, marks and fonts |
| `/_brand/skins/<skin>.css` | the installation only, when it sets `NEXPATCH_SKIN` | a skin: more `--np-*` values |
| `/_kit/shell.css`, `app.css`, `send.js` | the app (`platform.setup`) | the kit |

A container page loads `/_brand/tokens.css` **first**, then the fonts, the
skin, the kit's CSS, then its own. A client installation gets its own brand,
and an app another skin, without changing the app. The kit's CSS follows the
company style guide (`/_brand/guide.md`: Space Grotesk headings, H2 in
capitals, mono labels, 2 px corners, glass panels over a glow).

**One header, one navigation.** The top bar, the side bar and the footer
are the platform's shell, drawn from one macro file, `nexpatch/shell.html`
(plan 045, D309), the same as home's, docs', people's and the sign-in's
(infra renders theirs from the same file of the kit release it pins): Home,
the Apps menu with its search (Ctrl K or ⌘K), the app as the current item, the
person's menu, the style
guide and the app's version in the footer, in `NEXPATCH_LANGUAGE`. See
"The frame" below for an app's pages.

**Every app agrees to the style kit** (contract, "The style kit"):
`nexpatch-app check` refuses a contract 3 app whose pages do not extend
`nexpatch/base.html` or whose CSS carries a colour, a font name, a font
file, an outside import or a corner of its own (contracts 1 and 2: a
warning).

The fallback `src/nexpatch_app/brand/tokens.css` is **generated**, never
edited: `scripts/gen_tokens.py` renders `brand/tokens.css.j2` and
`brand/tokens-motion.css.j2` (copies of infra's
`ansible/roles/stack/templates/brand/`; the motion tokens `--np-motion-*`
since infra plan 048, D338) with
`brand/brand.toml` (the neutral `[brand]` values of NexPatch/brand-template),
as infra's stack role does. CI and a test fail when it is stale. To refresh
it, with a brand-template clone at its release:
`uv run python scripts/gen_tokens.py --from <infra clone> <brand-template clone>`.

**Without a brand kit an app looks neutral** (infra plan 061, D445): grey, the
device's fonts, the app's title instead of a logo and its first letter as the
icon; Home is the app's own start page and there is no Docs link. That is what
you see on your own computer. The company's look is never in the kit: it comes
from the installation, whose brand repository is the one source.

**Static apps** (AgenticOS pages: sandboxed, no outside CSS) get the
generated tokens **inlined at build time**: `nexpatch-app bundle <dir>`
turns the page's `<link href="/_brand/tokens.css">`, `/_kit/*.css`,
`/_kit/send.js` and `/_brand/*.svg` into inline `<style>`, `<script>` and
`data:` URLs (without the font). `--brand <folder>` or `NEXPATCH_BRAND_DIR`
names the installation's brand kit (a folder with its `tokens.css` and logos);
without one the page is neutral and `bundle` says so.

## The frame: pages and navigation in app.toml (plan 045)

An app declares its pages in `app.toml`; nobody writes navigation code. The
kit builds the side bar, marks the current page from the request's path and
writes the `<title>` ("Posts · Studio") and a layout's `<h1>` from the page's
words (contract, "Pages and navigation"; D311):

```toml
[nav]
groups = ["make"]                 # the side bar's groups: keys of WORDS

[[pages]]
path = "/"
words = "overview"
layout = "page"

[[pages]]
path = "/posts"
words = "posts"
group = "make"
layout = "list"

[[pages]]
path = "/posts/{id}"
words = "post"
layout = "detail"
nav = false                       # reached from the list

[[pages]]
path = "/templates"
words = "templates"
group = "make"
layout = "gallery"
icon = "layout-template"          # optional (plan 051): a Lucide icon for the side bar
```

`nexpatch-app page add /posts --layout list --words posts --group make`
(`--icon file-text` for the icon) writes the entry, the route in
`app/main.py`, the page on its layout, the words in `app/words.py` and a
test. Each page extends one of **seven layouts** (D312, and plan 051's
`gallery` and `workspace`, D366), so every app has the same anatomy:

| Layout | Template | Blocks | Context |
|---|---|---|---|
| `page` | `nexpatch/layouts/page.html` | `heading`, `action` (the one primary action), `body` | |
| `list` | `nexpatch/layouts/list.html` | `heading`, `action`, `filters`, `list`, `empty` | `items` (empty: the empty state), `empty_text`, `empty_href`, `empty_label` |
| `gallery` | `nexpatch/layouts/gallery.html` | `heading`, `action`, `filters`, `cards` (one `<li>` per card), `empty` | as `list` |
| `form` | `nexpatch/layouts/form.html` | `heading`, `intro`, `fields`, `submit` | `errors`, `form_action`, `submit_label`, `submit_busy`, `cancel_url` |
| `detail` | `nexpatch/layouts/detail.html` | `heading`, `state`, `facts` (`<dt>`/`<dd>`), `actions`, `history` | `state` |
| `workspace` | `nexpatch/layouts/workspace.html` | `heading`, `state`, `actions`, `work`, `panel` (empty unless the app fills it), `panel_bar` | `state`, `about` (the item the agent window's messages are about), `panel_label` |
| `job` | `nexpatch/layouts/job.html` (= `nexpatch/job.html`) | see "Jobs" | |

**The width** (plan 051, D364) is the frame's, one for the top bar, the
pages and the footer: the whole window up to `--np-frame` (default 1920 px)
with a gutter `--np-gutter` that grows with the screen, both settable in an
installation's `tokens.css` or skin. A page with the side bar uses the whole
width, and what is inside keeps a measure so nothing stretches: paragraphs at
72 characters, a `form` page's form at 46rem, a table as wide as its columns
need (at least 48rem, at most the page), an empty state or error summary at
46rem. To use the width, put parts side by side in `<div class="np-grid">`
(columns of at least 20rem, as many as fit). An app sizes what is inside its
page, never the frame (S7).

A list known only at run time comes from a function:

```python
@platform.nav_children("/projects")
def projects(request):
    return [(p.title, f"/projects/{p.id}") for p in recent_projects()]
```

**Front ends** get the same shell from the server (D313):
`platform.front_end(app, "/ui", HERE / "ui")` answers the built front end's
`index.html` (and every route below `/ui/` that is not a file) inside
`base.html`: its scripts and styles in `<head>`, its body in `<main>`. An
exported page (`/ui/about.html`, Next.js `out/`) gets the shell the same way;
other files are served as they are. Never a shell in JavaScript.

**A gallery** (templates, a library, pictures, videos) draws its cards in
a grid that fills the page, each at least 280 px wide, one column on a
phone. A card is an `<li>`; the kit draws it as glass and lays out what is
in it: a poster first (the first `<img>`, `<picture>`, `<video>` or
`.np-media`, edge to edge, 16:9), a title (`<h2>` or `<h3>`; a link in it
makes the whole card its target), text, and `.np-actions` at the card's foot.

```html
{% extends "nexpatch/layouts/gallery.html" %}
{% block action %}<a class="button" href="/templates/new">{{ say.new_template }}</a>{% endblock %}
{% block cards %}{% for t in items %}
  <li>
    <img src="{{ t.poster }}" alt="">
    <h2><a href="/templates/{{ t.id }}">{{ t.title }}</a></h2>
    <p class="muted">{{ t.note }}</p>
  </li>
{% endfor %}{% endblock %}
```

**A workspace** is where a person and an agent work on one thing (a post, a
draft, a job's stages): the work fills the page, and a panel the app fills
itself (`{% block panel %}`) sits beside it, as long as the page and sticky
while the work scrolls. The agent is the window over every page (plan 057,
"The agent in the app" below); its messages are about the context's
`about`. Where the
workspace is narrower than 52rem (a phone, a tablet, a narrow window), the
panel turns into a bar at the bottom of the page (`{% block panel_bar %}`)
that opens it over the page, with the browser's popover: no script. Without
a panel the work takes the whole width.

```html
{% extends "nexpatch/layouts/workspace.html" %}
{% block state %}{{ state_badge(post.state) }}{% endblock %}
{% block actions %}<a class="button" href="/posts/{{ post.id }}/approve">{{ say.approve_post }}</a>{% endblock %}
{% block work %}<article class="card">…</article>{% endblock %}
```

Their CSS is `/_kit/layouts.css` (base.html loads it after `app.css`);
like every page they use the width the frame gives them and never change it
(S7).

`nexpatch-app check` warns (UX rules S1–S10) until 2027-02-01, then refuses a
contract 3 app: no `[[pages]]`, a page route that is not declared, a declared
path without a route, words missing in `de` or `en`, a template that does not
extend its layout, a frame of its own (`<header>`, `<footer>`, `app_nav`), one
of our pages shown in an `<iframe>` (S6), CSS that changes the frame's
width (S7), a gallery without cards or a workspace without its work or a
panel (S8), or `[agent] panel = true` without `state = true` (S9).
`check --live` adds S10: `[look] artwork` must be one of the installation's
artwork, as `/_brand/brand.json` lists it.
An app that still passes `app_nav` and `nav_current` gets its side bar drawn
the same way until it moves.

**The shell's code comes with the kit, its content from the installation**
(D310): markup and CSS from the kit version the app pins (tested together in
its CI and the canary); links, Apps menu, language, skin and brand at run
time (`NEXPATCH_*`, `/_brand/`). A change to the shell reaches the apps with
the kit bumps of the installation's repository (D314); `shell_version` in
`shell.html` (`design.SHELL_VERSION`) counts changes a page around it must
follow, and such a bump always goes through a person.

## Pages people find natural: words, time, parts, errors (plan 042)

What every container page needs beyond the shell comes from the kit, so an
app uses it instead of writing its own (infra plan 042, D285, D286; the
rules: `contract/UX.md`):

```python
from nexpatch_app import design, pages, platform
from app.words import WORDS  # {"de": {...}, "en": {...}}, same keys, German says "Sie"

templates = design.templates(HERE / "templates", app_words=WORDS)
platform.setup(app, config=CONFIG, words=WORDS)


@app.get("/")
def home(request: Request):
    return pages.render(templates, request, "index.html", offers=offers.recent())
```

| In a page | What |
|---|---|
| `{{ say.start }}` | a word in the installation's language (`NEXPATCH_LANGUAGE`): the app's `WORDS`, then the kit's page words (`pages.UI_WORDS`), then the shell's |
| `{{ moment \| when }}`, `{{ moment \| day }}` | the company's time (`NEXPATCH_TIMEZONE`, default Europe/Berlin), the language's format |
| `{{ say_json("js_") }}` | the `js_*` words as JSON for `<script type="application/json">` (the page allows no inline script) |
| `{% from "nexpatch/ui.html" import state_badge, empty, field, error_summary, decision, section_head with context %}` | the parts: an agent's state in words and its token (working turns, "needs you" never moves), an empty list with its first action, a field that keeps its value and says its error, the error summary at the top, a decision that names its effect |
| `{{ section_head(say.scenes, say.scenes_intro) }}`, or `{% call section_head(title, text) %}…{% endcall %}` with an action | a section's header as the style guide draws it: the H2 on the left, one or two sentences on the right, stacked on phones |
| `<form data-np-busy>`, `<select data-np-only-with>`, `data-np-copy` | `/_kit/forms.js`, on every page: the button answers at once and takes no second click, an option only with another field's value, copy with a status line |

The rules these blocks serve are [contract/UX.md](contract/UX.md);
`nexpatch-app check` reports what it can see of them as `warning: UX <rule>`
(firm ones become errors for contract 3 with the release planned for
2027-02-01).

A browser that opens a page and meets an HTTP error gets `nexpatch/error.html`
in its language, never JSON; `raise platform.PageError(404)` or
`PageError(403, "not_yours")` names the text. Routes under `/_app/`, `/api/`,
`/_kit/`, `/_brand/` and `/static/` keep JSON errors. In tests,
`testing.assert_words_complete(WORDS)` refuses differing keys, empty words and
"du"; `testing.contrast_ratio(fg, bg)` measures a token pair.

## The look: the style guide's parts (plan 051)

Every app looks like the style guide (`/_brand/guide.html`) because the
guide's parts are the kit's (infra plan 051, D365). `base.html` loads
`/_kit/look.css` after `app.css`; the macros are in `nexpatch/look.html`.
Only `--np-*` tokens, so the installation's brand decides every colour.

```toml
# app.toml (contract 3, container apps, optional)
[look]
artwork = "bioai-flock"  # a key of the installation's [[brand.artwork]]
density = "compact"      # or "comfortable" (the default)
```

```html
{% from "nexpatch/look.html" import picture_band, icon_tile, icon, poster with context %}
{% call picture_band(say.claim, say.home_intro) %}
  <a class="button secondary" href="/brand">{{ say.brand_kit }}</a>
{% endcall %}
<div class="card" data-np-state="needs">{{ icon_tile("hand", tone="needs") }} …</div>
{% call poster(t.title, "/templates/" ~ t.name, image=t.preview, video=t.clip, meta=say.kind_video) %}
  <a class="button secondary" href="/make?template={{ t.name }}">{{ say.make_video }}</a>
{% endcall %}
```

| Part | What |
|---|---|
| `picture_band(title=None, text=None)` | the band at the top of an overview: the artwork `[look] artwork` names, as the installation has it, dimmed, with the hex motif and its credit line; a title, a text and the actions of a call block sit on glass. Without artwork (or without `NEXPATCH_LOOK`): the glow |
| `icon_tile(name, label=None, tone=None, size=None)` | a Lucide line icon in the guide's square tile; `tone` is `accent`, `working`, `needs`, `done` or `failed`; `size="large"`. With `label` the icon says something to a screen reader, without it only goes with text |
| `icon(name, label=None)` | the icon alone, in the text's colour. The names are `nexpatch_app.look.ICONS` (`/_kit/icons.svg`); an unknown name draws the hexagon |
| `poster(title, href, image, video, alt, meta, ratio, state, fallback_icon)` | a media-first card: the picture fills it, the title and meta sit on glass over it, the picture is the link. A video plays its preview without sound only while the card is hovered or focused, never on its own, never with `prefers-reduced-motion` (`/_kit/look.js`). `ratio` `4x5`, `1x1`, `16x9` or `9x16`; without `image` the glow, the hex motif and `fallback_icon`. Chips and actions go in a call block, under the picture. In a `gallery` page write `<li>{{ poster(...) }}</li>`: the poster is then the gallery's card (class `np-media`; the gallery's own poster slot `np-poster` is another thing) |
| `empty(text, href, label, icon=None)` | (ui.html) the hex motif sits beside every empty state; `icon` puts an icon tile on it |
| `icon` on `[[pages]]` | the side bar draws it in a small tile before the page's label (the accent's on the current page; not in the tabs on phones) |
| `data-np-state="<state>"` on a `.card`, a `poster`, a `<tr>` or a list item | the state's colour at its edge (`state_badge`'s names); "needs you" also gets a faint wash and never moves. List it first |
| `[look] density = "compact"` | tighter tables, lists, cards and grids in every page of the app (`<html data-np-density>`) |

`artwork` is the artwork's own `key` in the installation's
`[[brand.artwork]]`, else its file name without the extension
(`bioai-flock`). apphost reads the label `look`, looks the artwork up and
passes it as `NEXPATCH_LOOK` (`{"artwork": {"src",
"alt", "credit"}, "density"}`, contract/CONTRACT.md, "The look"); pages read
it as `kit.look`. The calm rules stay (UX L6): colour and pictures where they
carry meaning, nothing moves but a preview the person points at and the
working state's ring.

**Icons.** The sprite holds the icons in `look.ICONS`, from Lucide (ISC,
`kit/icons-lucide-LICENSE.txt`). To add one, add its Lucide name to
`ICONS`, unpack the npm package `lucide-static` and run
`python scripts/gen_icons.py <lucide-static>`; a test compares the sprite with
the list.

## Jobs: slow work, one queue for every app (plan 042)

`nexpatch_app.jobs` is the job queue of every app with work that takes
longer than a page load (template `jobs`): the table `jobs` in the app's
Postgres, a worker in the app's lifespan, local and remote executors, and the
page `nexpatch/job.html`. An app keeps only its kinds of job.

```python
from nexpatch_app import db, jobs, platform

KINDS = {"offer": jobs.Kind("Offer", (jobs.Step("draft", run=draft),), review=True)}
jobs.register(KINDS)


@asynccontextmanager
async def lifespan(_: FastAPI):
    with platform.connect() as conn:
        jobs.migrate(conn)  # the table jobs, before the app's own migrations
        db.migrate(conn, HERE.parent / "migrations")
    worker = jobs.Worker()
    worker.start()
    platform.add_check("jobs", platform.heartbeat_check(worker.last_beat, max_age=60))
    yield
    await worker.stop()
```

| Call | What |
|---|---|
| `jobs.create(kind, input, created_by, conn=None)` | queue a job; its id. Give `conn` to write the app's own row for the job in the same transaction: no worker claims the job before the row is there |
| `jobs.retry(job_id, created_by)` | a failed job again (same kind and input); the new id, or None |
| `jobs.get`, `recent(kinds=None)`, `files`, `approve(job_id, conn=None)`, `counts` | read and approve; `recent` lists the jobs that need a person first (`kinds`: only those, filtered in the database); `approve` with `conn` inside the app's own transaction |
| `jobs.cancel(job_id)` | a person stops a job: `"cancelled"` at once when queued or parked by `jobs.Wait`; `"stopping"` when running (it ends `cancelled` before its next step, and its result is not offered for review); None otherwise |
| `jobs.supersede(job_id, conn=None)` | a person asked for a new version: a job waiting for review, or failed, ends `cancelled` and no longer waits for anyone (with `conn` inside the transaction that starts the new one); False otherwise |
| `jobs.typical(kind)` | how long the kind usually runs, `(low, high)` seconds from its last runs; None with fewer than three |
| `raise jobs.Failure("offer_too_long", detail)` | in a step: the job's page says the word in the person's language; `detail` goes to the log |
| `raise jobs.Wait(10, "render 2 of 3")` | in a step that waits for something outside the app (a render): the job stays running but gives its worker back, and the same step runs again in 10 s; the steps before it are not run again |
| `jobs.RemoteExecutor(render=fn)` | a step with `executor="remote"` and `render` is drawn by the platform's render service through `fn(html, width, height, format) -> bytes` |

A failed job keeps `error` (technical, in the log) apart from `failure` (the
word a person reads; none: the kit's general text). The page: `{% extends
"nexpatch/job.html" %}` with the blocks `job_head`, `result` and `decision`; it
shows the state in words, "Step 2 of 3" while it works (reloading every 10 s
only then), the failure with *Start again* (`POST /jobs/<id>/retry`), the steps
(an app's word `step_<name>` if it has one), the files and the log. While it
works it also names the step that runs now ("Now: Check the offer."). Two
things the app passes when it offers them (UX rule F2): `typical=jobs.typical(job.kind)`
("This usually takes 2–4 minutes", the `|span` filter) and `cancel_url` (a
POST route calling `jobs.cancel`: the secondary button *Cancel job*). An app
that made the table itself (the template's `0001_tables.sql`) keeps it:
`jobs.migrate` only adds what is missing, and `0002_jobs_cancel.sql` adds the
state `cancelled`; `0003_jobs_agent_messages.sql` adds the agent panel's
thread and `0005_jobs_agent_conversations.sql` the agent window's
conversations (plan 057). `jobs.Step(..., agent=True)` marks a step the app's lead agent does
(the agent panel's "now"). The kit's own kinds (`agent_ask`) share the table
but stay out of `recent`, `counts` and the state, and a worker runs them in a
loop of their own; `jobs.register` refuses their names.

## CI: one entry point

Every app has one workflow file, `.github/workflows/app.yml`:

```yaml
name: app
on: {pull_request: {}, push: {branches: [main]}, workflow_dispatch: {}}
jobs:
  app:
    uses: NexPatch/app-kit/.github/workflows/app.yml@v1
    permissions: {contents: read, packages: write, checks: write}
```

| Check | When | What |
|---|---|---|
| `app / checks` | pull requests, pushes to main | the PR title is a Conventional Commit; container: `nexpatch-app check`, ruff, shellcheck, pytest with a throwaway Postgres, an image build without push; static: `nexpatch-app check` (contract, `fields.json`, the page loads nothing from elsewhere, `data-app` is the app's id) and each page bundles |
| `app / image` | push to main (after green checks), release | pushes `ghcr.io/nexpatch/<repository>:sha-<full 40-char commit>`; reuses a tag built from the same commit and **fails on one built from another**; never `latest`; then posts the check run **`image`** |
| `image` (check run) | with `app / image` | on the commit, posted with CI's token; its summary and text are `{"image": "ghcr.io/…:sha-…", "digest": "sha256:…", "revision": "<commit>"}` (plus `"release"` for a release) |
| `pages` (check run) | container apps, pull requests and runs by hand, inside `app / checks` | **report only, never red.** The built image runs as apphost runs it, signed in through the gate's headers; Playwright takes a desktop (1440 px) and a phone (390 px) picture, dark, of every `[[pages]]` path without a `{parameter}` (else `/`). The pictures are the workflow artifact **`pages`** (14 days); the check run's table lists each page and what to look at: not one `<h1>`, wider than the phone, a page that uses less than half the frame's width on a 1920 px screen (plan 051, D370: from the left-most to the right-most thing it draws; not a `form` or an empty state), a frame (`<iframe>`) inside the page, console errors, failed requests. `neutral` when there is something to look at. The reviewer looks at the pictures against [UX.md](contract/UX.md) (D292); the log says only how many pages, so a private app's pages stay in its artifact |

The image is one plain manifest (`provenance: false`), so apphost resolves
and pulls it by digest. Static apps get `app / checks` only (their `image` job
skips).

**release-please stays a workflow of its own** in each app
(`release-please.yml`, written by `nexpatch-app new`): it needs
`contents: write` and `pull-requests: write`, which the one entry point must
not have. When it releases, its job `release-image` calls `app.yml@v1` with `release: v1.2.3`, which
adds `:1.2.3` on the digest of that commit's `sha-` image. The pull-request
title check moved into `app / checks`; after editing a title, re-run the job.

## Static apps and the send button

`nexpatch-app new <name> --owner <user> --template page` writes `app.toml`,
`index.html` and `fields.json`. The page's form carries `data-np-send` and
`data-app="<id>"`; `send.js`:

| Page | Sends with | Who confirms |
|---|---|---|
| AgenticOS page, `audience = "members"` | `agenticos.run("Senden", {app: "<id>", data: "<JSON>"})` (the page bridge AgenticOS puts into every page): the shared workflow **App-Ergebnis senden** finds the app by the page in its table **Apps**, checks `data` against `fields` and delivers to the registered recipient | the viewer, in AgenticOS' dialog |
| public page, `audience = "public"` (form with `data-audience="public"`, published with `form=`) | `agenticos.submit({app, data: "<JSON>"})` to **App-Ergebnis senden (öffentlich)** | the visitor, by pressing the button |
| neither can send (or AgenticOS refuses with `unavailable`), form with `data-form-url` | opens that Form trigger link with each value as a query parameter of the same name, plus `app` (our fork's `from_link`) | the visitor, on the form page |

Links are limited to 4000 characters. The workflow and the table are built
on the AgenticOS side. Static apps' sources live in `NexPatch/static-apps`, one
folder per app under `apps/`. `app.yml` checks every `*/app.toml` at the
root, or in the folders its input `folders` names (one id per app across
all of them), and bundles each page:

```yaml
jobs:
  app:
    uses: NexPatch/app-kit/.github/workflows/app.yml@v1
    with: {folders: apps}
    permissions: {contents: read, packages: write, checks: write}
```

## Briefing apps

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

## Migrate an app (contract 1 → 2)

1. **app.toml:** `contract = 2`, add `template = "web"` (or `"jobs"`, with
   `"database"` and `"volume"` in `needs`; `"page"` for a static app), remove
   `health`.
2. **pyproject.toml:** the kit's wheel of this release or newer, `uv lock`.
3. **Dockerfile:** add `APP_TEMPLATE` to both `ARG` lines and the label
   `ai.nexpatch.app.template="$APP_TEMPLATE"`; the `HEALTHCHECK` asks
   `/_app/health/live`; drop `APP_HEALTH` from `ENV` (copy from a new app's
   Dockerfile).
4. **Start:** `uvicorn.run(..., log_config=None, access_log=False)` keeps the
   JSON log lines. Tests that asked `CONFIG.health` ask `/_app/health/live`.
5. `uv run nexpatch-app check`, `uv run pytest`, then run the app and
   `nexpatch-app check --live http://127.0.0.1:8000`.

## Migrate an app (contract v0 → v1)

1. **app.toml:** add `contract = 1`, `id = "<nexpatch-app id>"`, `kind =
   "container"`, `owner = "<person>"`, `title`, `description`,
   `design = "nexpatch/1"`; keep `name`, `port`, `health`, `needs`.
2. **pyproject.toml:** add the kit's wheel (see Install), `uv lock`.
3. **Code:** delete `app/appconfig.py`, `app/platform.py`, `app/db.py`; import
   `from nexpatch_app import config as appconfig, db, design, platform`;
   `templates = design.templates(HERE / "templates")`;
   `platform.setup(app, config=CONFIG)` replaces the app's `/healthz` route
   and security-headers middleware; `db.migrate(conn, HERE.parent / "migrations")`.
4. **Pages:** `{% extends "nexpatch/base.html" %}` instead of `base.html`;
   delete `templates/base.html`, `static/favicon.svg` and the copied CSS. Keep
   only what the app adds in `static/style.css`, linked in `{% block head %}`,
   with `var(--np-*)` instead of colours.
5. **Tests:** `pytest_plugins = ["nexpatch_app.testing"]` in `conftest.py`;
   delete the copies of the platform and appconfig tests.
6. **Dockerfile:** the nine `APP_*` arguments and labels and
   `/opt/venv/bin/python -m nexpatch_app.config --check` (copy from
   `nexpatch-app new`'s Dockerfile); `ENV APP_VERSION=$VERSION APP_REVISION=$REVISION`.
7. **Workflows:** replace `checks.yml`, `image.yml` and `pr-title.yml` by the
   one `app.yml`; replace `release-please.yml` by the kit's.
8. `uv run nexpatch-app check`, `uv run pytest`, open the pull request.

After the merge, the image tag is `sha-<full commit>` instead of
`sha-<7 characters>`.

## Versions

Semver releases by release-please (`v1.0.0`, `v1.1.0`, …), each with the wheel
attached. The **major tag `v1`** moves with every v1 release that passes the
**canary** (D254, [canary.yml](.github/workflows/canary.yml)): the candidate
kit builds `page`, `web`, `jobs` and `web --frontend` from app-template's
newest release and runs in NexPatch/app-briefing-dev and
NexPatch/app-prozessaufnahme (checked out read-only with the secret
`CANARY_TOKEN`): `nexpatch-app check`, the app's tests, the image with the
candidate kit in it and `check --live` against it. Only then the release
workflow tags the release's commit `v1` and force-pushes that tag, so every
app's `app.yml@v1` runs the newest v1. A failing canary opens an issue and
leaves `v1` where it was; fix the cause and re-run the failed jobs of the
release run. `CANARY_TOKEN` is a fine-grained token with Contents: Read-only
on exactly those two repositories; without it the canary fails.

A **hotfix** may skip a canary that fails for a reason unrelated to the fix
(plan 037, Risks): a maintainer moves the tag by hand and writes the reason
into the release notes:

```bash
git fetch --tags && git tag -f v1 vX.Y.Z^{commit} && git push -f origin refs/tags/v1
```
 A breaking change to the contract, the
check names or the labels is `v2`, a new major tag, never a move of `v1`.
Apps pin the package itself to an exact version (the wheel URL and `uv.lock`)
and move it in a pull request.

## Develop

[CONTRIBUTING.md](CONTRIBUTING.md); for coding agents, [AGENTS.md](AGENTS.md).

| Path | What |
|---|---|
| `contract/CONTRACT.md`, `contract/app.schema.json` | the contract (v3, v2, v1): the whole document with its changelog, and the app.toml schema |
| `src/nexpatch_app/` | the package; `kit/` the kit's files, `brand/` the generated fallback brand, `templates/nexpatch/` the base layout |
| `tests/fixtures/app-template/` | a small tree in app-template's layout (`template.toml` format 1) the tests build apps from |
| `brand/`, `scripts/gen_tokens.py` | the sources of the fallback tokens and their generator |
| `.github/workflows/app.yml` | the apps' one CI entry point |
| `.github/workflows/canary.yml` | the canary before `v1` moves (D254) |
| `review-app/` | the GitHub App "NexPatch Review" |
| `tests/` | pytest |
