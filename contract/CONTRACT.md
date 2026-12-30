# The NexPatch app contract

The whole contract every NexPatch app follows, in one place (NexPatch/infra
plan 037, D253). This file and [`app.schema.json`](app.schema.json) are its
**only home**: a plan decides a change, an app-kit issue proposes it, and it
lands here first. Everything else (the package `nexpatch-app`, apphost, the
templates, the team guide) implements or explains it.

**The contract is the rule; the package is the easy way to obey it.** An app
in another language follows the same rules and passes the same
`nexpatch-app check` and `nexpatch-app check --live`.

| Version | Status | Decided in |
|---|---|---|
| **3** | current: what `nexpatch-app new` writes with app-template 1.1.0 or newer | plan 037 (D253–D258) |
| 2 | accepted; `nexpatch-app check` warns | plan 036 (D248–D252) |
| 1 | accepted until 2027-03-31 at the latest; `check` fails after that day | plan 030 (D203–D213) |

apphost accepts the current version N and N−1 for at least three months after
N is released (D253). A breaking change raises N and is a decision in a plan.

Contents: [app.toml](#apptoml) · [The image's labels](#the-images-labels) ·
[The /_app/ endpoints](#the-_app-endpoints) · [Sign-in headers](#sign-in-headers) ·
[Logs](#logs) · [Brand tokens](#brand-tokens) · [Needs and grants](#needs-and-grants) ·
[Provided tools](#provided-tools) · [The agent's face](#the-agents-face) · [Roles](#roles) ·
[Data rules](#data-rules) ·
[Owner, tier and review](#owner-tier-and-review) · [Static apps](#static-apps) ·
[Checks](#checks) · [Migrate](#migrate) · [Changelog](#changelog)

## app.toml

An app **declares** what it is in `app.toml` at its root. A person **grants**
what it may do in the installation's `site.toml` `[[apps.app]]`. Unknown keys
are refused.

```toml
contract = 3
id = "app_7kq2m9x4tc"                 # set once, never changes
name = "angebote"                     # <name>.apps.nexpatch.ai, NexPatch/app-<name>
kind = "container"                    # or "static"
template = "web"                      # page (static), web or jobs (container)
owner = "fabian"                      # a person's Keycloak username
tier = "internal"                     # or "showcase"
review_by = "2027-06-01"              # at most 183 days ahead
title = "Angebote"
description = "Track offers"
design = "nexpatch/1"
port = 8000                           # container only
needs = ["database"]                  # container only

[[provides]]                          # container only, optional, at most 20
name = "list_offers"
description = "Open offers"
effect = "read"                       # optional (plan 049): read, change or outside
view = "offers"                       # optional (plan 049): the view the chat draws

[agent]                               # container only, optional (plan 049)
state = true                          # GET /_app/state and the tool `state`
guide = "agent.md"                    # instructions and the tool `guide`
window = false                        # optional (plan 057): the agent window is on with a database
waits = false                         # optional: no "Waits for you" in the window (the app's pages list it)
role = "reader"                       # with [[role]] (plan 059): who may use the window

[[agent.start]]                       # optional, at most 4 (plan 057): the window's start tiles
label = "start_post"                  # keys of the app's WORDS
ask = "start_post_ask"

[[views]]                             # container only, optional, at most 20 (plan 049)
name = "offers"
layout = "table"                      # card, table, state, job or media; or template = "app/views/x.html"

[look]                                # container only, optional (plan 051)
artwork = "bioai-flock"               # a key of the installation's [[brand.artwork]]
density = "compact"                   # or "comfortable" (the default)

[[role]]                              # container only, optional, at most 6 (plan 059)
id = "reader"
title = { de = "Liest", en = "Reads" }
description = { de = "Sieht Angebote", en = "Sees offers" }
tools = ["list_offers"]               # every [[provides]] tool is named by a role

[data]
personal = false
owns = ["offers"]
reads_from = ["nexana:customers"]

[nav]                                 # container only, optional
groups = ["work"]                     # the side bar's groups: keys of the app's WORDS

[[pages]]                             # container only, optional, at most 40
path = "/offers"
words = "offers"                      # the link's label and the page's title
group = "work"
layout = "list"                       # page, list, form, detail, job, gallery or workspace
icon = "file-text"                    # optional (plan 051): a Lucide icon for the side bar
```

| Key | Versions | Kind | Rule |
|---|---|---|---|
| `contract` | all | all | `3`, `2` or `1` |
| `id` | all | all | `app_` and 10 characters of Crockford's base32 (`0-9 a-z` without `i l o u`); `nexpatch-app id` makes one; unique in the installation; app-template's own id (`app_284zmvtnxm`) is refused for any other name |
| `name` | all | all | `^[a-z][a-z0-9-]{1,29}$`; not `www`, `api`, `mcp`, `oauth2`, `admin`, `apps`, `bridge`, `preview` |
| `kind` | all | all | `container` (an image apphost runs) or `static` (an AgenticOS page) |
| `template` | 2, 3 (required) | all | `page` for `static`; `web` or `jobs` for `container`; `jobs` needs `database` and `volume` |
| `owner` | all | all | a person's Keycloak username, `^[a-z][a-z0-9._-]{1,62}$`, never a group |
| `tier` | 3 | all | `internal` (default) or `showcase`; see [Owner, tier and review](#owner-tier-and-review) |
| `review_by` | 3 (required) | all | an ISO date as a string, `"YYYY-MM-DD"` |
| `title`, `description` | all | all | one line, up to 60 and 200 characters |
| `design` | all | all | `nexpatch/1` |
| `port` | all | container | 1024–65535, default 8000 |
| `health` | 1 only | container | a path (`/healthz`); contracts 2 and 3 refuse it (fixed endpoints) |
| `needs` | all | container | any of `database`, `volume`, `model`, `agents` |
| `[[provides]]` | 3 | container | see [Provided tools](#provided-tools); `effect`, `job` and `view` (optional): [The agent's face](#the-agents-face) |
| `[agent]`, `[[views]]` | 3 (optional) | container | see [The agent's face](#the-agents-face) |
| `[look]` | 3 (optional) | container | see [The look](#the-look) |
| `[[role]]` | 3 (optional) | container | see [Roles](#roles) |
| `[data]` | 3 (required) | all | see [Data rules](#data-rules) |
| `[[pages]]`, `[nav]` | 3 (optional) | container | see [Pages and navigation](#pages-and-navigation) |
| `audience`, `recipient`, `fields` | all | static | see [Static apps](#static-apps) |

Rules that depend on the day (contract 1's end, `review_by`'s window) are
checked by `nexpatch-app check`, never when the app reads app.toml: a running
app never fails because a date passed.

## The image's labels

A container app's image carries app.toml as labels; apphost reads them at
deploy. The Dockerfile takes each as a build argument `APP_<KEY>` and runs
`python -m nexpatch_app.config --check`, which fails the build when an
argument differs from app.toml. `nexpatch-app labels --docker-args` prints the
arguments.

| Label `ai.nexpatch.app.*` | Versions | Value |
|---|---|---|
| `name`, `port`, `needs` | all | as app.toml; `needs` comma-separated in the fixed order database, volume, model, agents |
| `health` | all | contract 1: app.toml's path; 2 and 3: `/_app/health/ready` |
| `contract`, `id`, `owner`, `kind`, `design` | all | as app.toml |
| `template` | 2, 3 | as app.toml |
| `tier`, `review_by` | 3 | as app.toml (apphost reads a missing `tier` as `internal`; `review_by` is required) |
| `personal` | 3 | `true` or `false` (`[data] personal`); apphost reads a missing one as `false` |
| `provides` | 3 | the names of `[[provides]]`, comma-separated in app.toml's order; empty for none |
| `agent` | 3, with an agent's face | `state` and `guide`, those `[agent]` sets, comma-separated in that order; empty for none |
| `views` | 3, with an agent's face | the names of `[[views]]`, comma-separated in app.toml's order; empty for none |
| `look` | 3, with `[look]` | `artwork=<key>` and `density=<density>`, those `[look]` sets, comma-separated in that order (`artwork=bioai-flock,density=compact`) |
| `roles` | 3, with `[[role]]` | the role ids, comma-separated in app.toml's order |
| `kit` | all, from app-kit 1.14 | the nexpatch-app version the image runs (`nexpatch-app labels --kit`; app.yml adds it, not the Dockerfile) |
| `warnings` | all, from app-kit 1.14 | the number of `nexpatch-app check` warnings at the build (app.yml) |

`agent` and `views` (plan 049) are carried only by an app with an agent's face
(`[agent]` or `[[views]]`), so an app without one keeps its Dockerfile; an app
that gets one adds `APP_AGENT APP_VIEWS` to both `ARG` lines and the two
labels. apphost reads a missing one as none. `look` (plan 051) is carried
only by an app with `[look]`, the same way: such an app adds `APP_LOOK` to
both `ARG` lines and the label `ai.nexpatch.app.look="$APP_LOOK"`. `roles`
(plan 059) is carried only by an app with `[[role]]`: `APP_ROLES` and
`ai.nexpatch.app.roles="$APP_ROLES"`.

`kit` and `warnings` (plan 045, D315) are not app.toml's: they let apphost's
`/_status/` show how far each app's kit is behind and how many warnings it
carries. apphost reads a missing one as unknown; it refuses an image only
when the installation sets `[apps] min_kit` and the image's kit is below it.

Plus `org.opencontainers.image.revision`: the full commit the image was built
from. The image is one plain manifest (no provenance), pushed as
`ghcr.io/nexpatch/<repository>:sha-<commit>` by the kit's `app.yml`.

## The /_app/ endpoints

Under the reserved prefix `/_app/`, served by every container app
(`platform.setup(app)` answers them all). They are **never public**: apphost's
Traefik answers 404 for them on public routers; only apphost and the relay
reach them, on the app's network. Requests under `/_app/` are not counted in
the request metrics.

| Endpoint | Versions | Answer |
|---|---|---|
| `GET /_app/health/live` | 2, 3 (and 1 with the kit) | `200 {"status": "ok"}`; calls nothing (the image's `HEALTHCHECK`) |
| `GET /_app/health/ready` | 2, 3 | `{"status": "ok"\|"degraded"\|"down", "checks": {"<name>": {"status", "ms", "detail"?}}, "version", "revision", "contract", "template"}`; 200 for ok and degraded, 503 for down |
| `GET /_app/metrics` | 2, 3 | Prometheus text (`text/plain; version=0.0.4`) |
| `GET`, `POST /_app/health/drain` | 2, 3 with `database`, from the kit of infra#1396 | `{"draining": <bool>, "running": <n>}`. `POST`: this process's workers claim no new job; the jobs running finish and keep their heartbeat. apphost posts it to the old slot after a deploy's switch and stops that container when `running` is 0 (or after its limit); a kit from before answers 404 and is stopped at once. 404 for a request through the gate |
| `GET /_app/tools` | 3 | `{"contract": 3, "app": "<id>", "tools": [{"name", "description", "input_schema", "output_schema"}]}`; an empty list when the app provides nothing. From the kit of plan 049 a tool may also carry `effect`, `view`, `visibility` and `reserved` ([The agent's face](#the-agents-face)) |
| `POST /_app/tools/<name>` | 3, per provided tool | see [Provided tools](#provided-tools) |
| `GET /_app/roles` | 3, with `[[role]]` (plan 059) | `{"contract": 3, "app": "<id>", "roles": [{"id", "title": {"de", "en"}, "description": {"de", "en"}, "includes": [], "tools": [], "people_only": false}]}`; 404 for an app without roles |
| `GET /_app/agent` | 3, from the kit of plan 049 | `{"contract": 3, "app": "<id>", "instructions": "<agent.md's short part, or empty>", "guide": <bool>, "state": <bool>, "views": ["<name>", ...]}`; a kit from before answers 404 (no agent's face) |
| `GET /_app/state` | 3, `[agent] state = true` | the app's state ([The agent's face](#the-agents-face)); 404 without `[agent] state` |
| `GET /_app/views` | 3, with `[[views]]` | `{"views": [{"name", "layout"}]}` (`layout` is `"template"` for an app's own) |
| `GET /_app/views/<name>` | 3, per view | `200 text/html;profile=mcp-app`: one self-contained document ([Views](#views)) |
| `GET /_app/data/export?user=<email>` | 3, `personal = true` | `200 {"user": "<email>", "app": "<id>", "records": [...]}` |
| `POST /_app/data/delete?user=<email>` | 3, `personal = true` | `200 {"user": "<email>", "deleted": <int>}` |
| `GET /_app/handoff/<token>/slot`, `PUT` and `GET /_app/handoff/<token>` | 3, `receive_file` / `send_file` ([Files from and to a sandbox](#files-from-and-to-a-sandbox)) | the slot's direction, size and expiry; a file in (`200 {"name", "bytes", "sha256", "type"}`) or out (the file, with `X-Handoff-Name`, `-Sha256`, `-Bytes`); 404 unknown, 409 wrong direction, 410 used or expired, 413 too large, 415 a type the slot does not take |
| `GET /.well-known/nexpatch-app` | all | `{"contract", "id", "name", "owner", "kind", "template", "design", "version", "revision"}`; contract 3 adds `"tier", "review_by", "personal", "provides"` (the tool names of app.toml) |

Errors of the tool and data endpoints are `{"error": "<one line>"}`.

**Readiness**: one check per need present in the environment, run
concurrently (each up to 2.5 s), the answer cached 5 s; a failing critical
check makes the app `down`, any other `degraded`.

| Check | When | Critical |
|---|---|---|
| `database` | `DATABASE_URL_FILE` set: `SELECT 1` | yes |
| `volume` | `DATA_DIR` set: a file can be made in it | yes |
| `model` | `LLM_BASE_URL` set: `GET {LLM_BASE_URL}/models` | no |
| `agents` | `AGENTS_URL` set: the relay's list of granted agents | no |
| `jobs` | template `jobs`: the worker's heartbeat is younger than 60 s | yes |

**Metrics** the contract fixes: `app_info` (gauge 1; `version`, `revision`,
`contract`, `template`), `app_http_requests_total` (counter; `method`,
`route`, `status` as `2xx`…), `app_http_request_duration_seconds`
(histogram; `method`, `route`), `app_ready` (gauge), and for template `jobs`
`app_jobs` (gauge; `state`) and `app_job_duration_seconds` (histogram;
`kind`, `result`). An app's own metrics start with `app_` and never take one
of these names.

## Sign-in headers

| Header | Set by | Where |
|---|---|---|
| `X-Auth-Request-User`, `-Email`, `-Groups` | the gate in front of the app (Traefik removes what the browser sent) | every request from a person; absent on public paths |
| `X-NexPatch-Caller` | the relay | `POST /_app/tools/<name>`: the calling app's id, or `agent:<name>` |
| `X-NexPatch-Roles` | the relay (it removes one a caller sent) | `POST /_app/tools/<name>` from an agent: its role ids in this app, comma-separated, includes expanded ([Roles](#roles)) |
| `X-Forwarded-User`, `X-Forwarded-Email` | the relay, passed on from the caller | `POST /_app/tools/<name>`: the person the call is for, if any |
| `X-Request-Id` | taken or made by the app, sent back | every request |

An app trusts these headers behind apphost only. `platform.current_user`
reads the first row, `platform.ToolCall` the next three.

## Logs

JSON lines on stdout: `{"ts", "level", "logger", "msg", "request_id"}`. One
access line per counted request: method, the route's pattern, status,
duration; never paths with values, query strings or bodies. A tool call logs
its name, the caller, the status and the time, never its input or output.
An access decision ([Roles](#roles)) adds its own keys to the line.

## Brand tokens

`design = "nexpatch/1"` is version 1 of the `--np-*` token contract (plan 020,
D132): `--np-page`, `--np-card`, `--np-tile`, `--np-fg`, `--np-muted`,
`--np-sep`, `--np-line`, `--np-chev`, `--np-accent`, `--np-accent-strong`,
`--np-green`, `--np-red`, `--np-radius`, `--np-font`, and since plan 035
(D243, additive) `--np-font-heading`, `--np-font-mono`, `--np-glass`,
`--np-glass-border`, `--np-glass-blur`, `--np-glow-1` to `--np-glow-3`,
`--np-state-working`, `--np-state-needs`, `--np-state-done`. Apps use only
these, never colour values of their own (D213). A container page loads
`/_brand/tokens.css` first (apphost serves the installation's brand; the
kit's copy is the fallback: neutral, with the app's title for a logo), then `/_brand/fonts.css`, the skin if one is
set, then `/_kit/*.css`, then its own. Pages load nothing from elsewhere: no
CDN, no outside fonts (the kit's Content-Security-Policy).

## The style kit

Every app **agrees to the style kit** it names in `design`: it takes its
whole look from the kit and the installation's brand, and adds layout only.
The rules (the company style guide, `/_brand/guide.md`, made checkable):

| Rule | Where |
|---|---|
| Every page in `app/templates/` extends `nexpatch/base.html` (directly or through another page of the app); no page is an `<html>` document of its own or has a `<header>` (a top bar) of its own | container apps |
| A static page links `/_brand/tokens.css` and `/_kit/app.css` | static apps |
| The app's own CSS (every `.css` in the repository but dependencies, builds and tests) and every `<style>`: no colour value, no font by name (`var(--np-font)`, `var(--np-font-heading)`, `var(--np-font-mono)`), no `@font-face`, nothing imported from elsewhere, corners only `var(--np-radius)` (or `0`, `50%`) | all |

`nexpatch-app check` refuses a contract 3 app that breaks them and warns
for contracts 1 and 2 ("an error from contract 3").

**One header and one navigation.** `base.html` brings the platform's shell
(plan 020, D133; plan 045, D309: one macro file, `nexpatch/shell.html`, that
infra also renders home's, docs', people's and the sign-in's from), the same
everywhere: the logo back to
Home, then Home, **Apps** and the app as the current item, the person's
initials, which open the person's menu as on home (who is signed in, Your
account, Home, Sign out: the gate's `/oauth2/sign_out`, which ends the
Keycloak session too); the footer with Home, Docs, Your account and the style guide; in
the installation's language (`NEXPATCH_LANGUAGE`: `en`, `de`). An app's own
pages are navigated with the kit's side bar, built from app.toml's
`[[pages]]` (see [Pages and navigation](#pages-and-navigation)); on phones
it is a row of tabs. The footer ends with the app's title and version. The links come from `NEXPATCH_HOME_URL`,
`NEXPATCH_DOCS_URL` and `NEXPATCH_ACCOUNT_URL` (apphost sets them; without them
Home is the app's `/` and the other two are left out).
**Apps** opens every tool the person may open, in home's sections (Apps,
Custom apps, Admin), the app itself marked: apphost gives every app the
installation's list as `NEXPATCH_APPS` (JSON `[{section, title, href, name,
groups}]`, from site.toml), and the kit shows the entries of the person's
groups (`X-Auth-Request-Groups`; no groups on an entry: everyone signed in).
Without the variable, or with nobody signed in, the bar shows Docs instead.

**Skins.** Because the look is only tokens, a skin is another set of them.
The installation picks one per app with `NEXPATCH_SKIN=<skin>` (apphost,
from site.toml; lowercase letters, digits and `-`): `base.html` sets
`data-skin="<skin>"` on `<html>` and loads `/_brand/skins/<skin>.css` after
`tokens.css`. An app never names or ships a skin; without one it shows the
installation's brand as it is. Changing the brand or the skin changes every
app at once, with no app release.

## Pages and navigation

Contract 3, container apps, optional until 2027-02-01 (infra plan 045,
D311, D312, D316). An app **declares** its pages; the kit builds the side
bar, marks the current page from the request's path and writes the page's
`<title>` ("Posts · Studio") from its words. Nobody writes navigation code.

| Key | Rule |
|---|---|
| `[nav] groups` | the side bar's groups in order, at most 10, each a key of the app's `WORDS` (its heading) |
| `[[pages]] path` | `/` or segments of `A-Z a-z 0-9 . _ ~ -` and `{parameters}`; not under `/_app`, `/_kit`, `/_brand`, `/static`, `/api`, `/.well-known`; each once |
| `words` | a key of the app's `WORDS` in `de` and `en`: the link's label and the page's title |
| `layout` | `page`, `list`, `form`, `detail`, `job`, `gallery` or `workspace`: the kit layout (`nexpatch/layouts/<layout>.html`) the page's template extends. `gallery` (cards in a grid) and `workspace` (the work beside the agent panel) are plan 051's (D366); the kit's job page `nexpatch/job.html` is a `workspace` too, so a job's page may be either `job` or `workspace` |
| `group` | one of `[nav] groups`; none: at the top of the side bar, without a heading |
| `groups` | the Keycloak groups that see the link; none: everyone. **It only hides the link**: the gate and the app still decide access |
| `nav` | `false`: no side bar entry (a record reached from its list). A path with a parameter needs `false` |
| `icon` | optional (plan 051, D365): a [Lucide](https://lucide.dev/icons/) icon's name (`^[a-z][a-z0-9]*(-[a-z0-9]+)*$`, at most 48 characters), such as `layout-template`; the side bar draws it in a tile where the kit has one, else leaves it out |

- One level of groups; an app with fewer than two links shows no side bar.
- The current page is the declared one whose path the request's path is or
  lies below (`/posts/42` marks Posts); `/` only on itself.
- A list known only at run time (a project's pages) comes from a function the
  app registers for that page: `@platform.nav_children("/projects")`, called
  while the page is drawn, returns `(label, href)` pairs.
- `[[pages]]` holds only what the frame needs: no routing, no access rules.
- `nexpatch-app page add /posts --layout list --words posts --group make`
  writes the entry, the route, the page, the words and a test.
- A front end (React, Next.js) is served by `platform.front_end(app, "/ui",
  directory)` inside `base.html`: the shell is drawn on the server (D313).

`nexpatch-app check` warns (rules S1–S7 of [UX.md](UX.md)) when a contract 3
app declares no pages, a route that draws a page is not declared or a declared
path has no route, a page's words lack `de` or `en`, a page's template does not
extend its layout, a page draws its own top bar, footer or side bar (or
passes `app_nav`), shows one of our pages in an `<iframe>`, or its CSS
changes the frame's width. They become errors for contract 3 on 2027-02-01, with
plan 042's (D316). No new contract: `[[pages]]` is an optional key of 3.

Plan 051 (D370) adds, with the same strictness: a `gallery` page fills its
block `cards` and a `workspace` page its block `work` and has a panel
(`[agent] panel = true` or its own block `panel`) (S8); `[agent] panel =
true` needs `state = true` (S9); `check --live` finds `[look] artwork` among
the installation's artwork in `/_brand/brand.json` (S10).

## The look

Contract 3, container apps, optional (infra plan 051, D365, D367). The style
guide's parts are the kit's: the section header, Lucide icons in the guide's
tile, the hex motif, agent-state colours, media-first cards and the picture
band ([docs/design.md](../docs/design.md#the-look-the-style-guides-parts)).
An app **declares** which picture fits its pages and how dense its tables are; the **installation** decides what that picture
is; the kit draws it.

| Key | Rule |
|---|---|
| `[look] artwork` | a key of the installation's `[[brand.artwork]]`: the artwork's own `key`, else its file name without the extension (`bioai-flock` for `bioai-flock.webp`); `^[a-z0-9][a-z0-9-]{0,39}$`. The picture of the band at the top of the overview (`picture_band`). `check --live` warns when the installation has no such artwork (S10) |
| `density` | `comfortable` (the default) or `compact`, for tables and lists of many rows |

At least one of them. apphost reads the label `look`, looks the key up in the
installation's `[[brand.artwork]]` and gives the app what it found as
`NEXPATCH_LOOK`, one line of JSON:

```json
{"artwork": {"src": "/_brand/artwork/bioai-flock.webp",
             "alt": "Silhouetted birds on pixelated branches, linked by neon green lines",
             "credit": "Georgina Leeuwendal / Better Images of AI / Pandemonium (Stochastic Flock) / CC BY 4.0"},
 "density": "compact"}
```

| Key | Rule |
|---|---|
| `artwork` | left out or `null` when the app names none or the installation has no such key; else `src` (a path under `/_brand/artwork/`, a `.webp`, `.avif`, `.jpg` or `.png` file), `alt` and `credit` (each one line of 1 to 300 characters; the credit exactly as the brand kit gives it, D242) |
| `density` | as `[look] density`, or left out |

The kit checks the value and ignores what breaks the shape: then there is no
picture, and the band shows the glow. Without the variable (a test, a local
run, an installation that has not set it yet) the band shows the glow too,
and the density is app.toml's. An app never names a file or a credit itself.

## The UX standard

Every app also follows the UX standard in [UX.md](UX.md) (infra plan 042,
D284): rules for apps that feel natural, give feedback and stay lean, each
held by the kit's building blocks, by `nexpatch-app check` (`warning: UX
<rule>`) or by a person in review. The firm checks become errors for
contract 3 with the kit release planned for 2027-02-01 (D287); until then
they warn.

## Needs and grants

An app **declares** `needs`; a person **grants** them in `site.toml`
`[[apps.app]]` (with who may open the app, public paths and limits). apphost
gives each granted need as environment:

| Need | Environment |
|---|---|
| `database` | `DATABASE_URL_FILE` (a file holding the URL of the app's own Postgres database) |
| `volume` | `DATA_DIR` (`/data`, the only writable place besides `/tmp`); `DATA_KEY_FILE` (a file holding the app's data key, 32 bytes as URL-safe Base64, apphost 0.11.0 or newer) |
| `model` | `LLM_BASE_URL`, `LLM_API_KEY_FILE`, `LLM_MODEL` (the relay to the company model) |
| `agents` | `AGENTS_URL`, `AGENTS_API_KEY_FILE` (the relay to granted AgenticOS agents); `NEXPATCH_AGENTS` (plan 051: the agents' public view for the agent panel, below) |
| tools of other apps (a grant `uses`) | `TOOLS_URL` (the relay, `http://relay:8080`), `TOOLS_API_KEY_FILE` (the relay token), `TOOLS` (the grants) |

Grants in `site.toml` (contract 3 adds the last two):

```toml
[[apps.app]]
name = "angebote"
agents = ["Nora"]                       # agents it may ask (plan 032)
uses = ["crm:list_customers"]           # tools of other apps it may call, at most 20
tools_for_agents = false                # on the providing app: offer its tools to agents
```

The image runs as uid 10001 with a read-only root file system and a tmpfs at
`/tmp`; apps never reach each other's network (D159).

## Provided tools

Contract 3, container apps (D256, D257). A tool is an exact, typed interface
one app offers other apps and agents: **exact, repeated data exchange goes
through tools; an agent is for judgement** (summarise, decide, write).

1. **Declare** it in app.toml: `[[provides]]` with `name`
   (`^[a-z][a-z0-9_]{1,63}$`, unique in the app) and `description` (one line,
   1–200 characters); at most 20. Static apps provide nothing.
2. **Serve** it: `GET /_app/tools` lists each tool with its `input_schema` and
   `output_schema`, JSON Schema draft 2020-12 objects (`"type": "object"`).
   `POST /_app/tools/<name>` takes the input as the JSON body and answers
   200 with the output; 400 `{"error"}` for input that is not JSON or breaks
   the schema; 404 for an unknown tool; bodies are at most 1 MiB. The two
   lists (app.toml and served) must name the same tools.
3. **Grant** it: the calling app's `[[apps.app]]` names `uses =
   ["<app>:<tool>"]` in a reviewed pull request. For agents, the providing
   app's entry sets `tools_for_agents = true`; the relay then offers its tools
   as an MCP server at `/mcp/<app>`, an organisation connection (D171).

A call goes **only through the relay**: `POST ${TOOLS_URL}/tools/<app>/<tool>`
with the caller's relay token. The relay answers 403 without the grant,
checks the body against the target's input schema, adds
`X-NexPatch-Caller` (the caller's app id, or `agent:<name>`), passes on
`X-Forwarded-User`/`-Email`, allows 60 calls a minute per caller and 1 MiB
each way, and logs caller, target, tool, status and time, never bodies. Its
own errors are `{"error": "..."}` too. At deploy, apphost refuses a contract 3
image whose `/_app/tools` does not answer, names other tools than the label
`ai.nexpatch.app.provides`, or serves schemas that are not valid JSON Schema
2020-12.

Removing or changing a tool's input incompatibly is a breaking change of the
providing app (its major version).

In Python, with the kit:

```python
from pydantic import BaseModel
from nexpatch_app import platform


class CustomersIn(BaseModel):
    open_only: bool = True


class CustomersOut(BaseModel):
    customers: list[str]


@platform.tool("list_customers", "Customers with open projects")
def list_customers(data: CustomersIn, call: platform.ToolCall) -> CustomersOut:
    # call.caller, call.user, call.email: who asked
    ...


# in another app, granted uses = ["crm:list_customers"]:
out = await platform.call_tool(
    "crm", "list_customers", {"open_only": True}, user=platform.current_user(request)
)
```

The input model's and the output model's JSON Schemas are what
`/_app/tools` serves. The kit validates the input (400), answers a
`platform.ToolError(message, status)` raised in the tool with that status,
and answers 500 when the output does not fit its model or the tool fails.

## The agent's face

Contract 3, container apps, optional (NexPatch/infra plan 049, D345–D351).
**An app is work an agent can hand off**: its state and logic stay in the app,
the agent brings judgement and the conversation, and the person sees the
result in the chat. Besides its tools an app may give the agents that use it
four things, all through the relay (the relay offers them at `/mcp/<app>`):

| What | Declared in app.toml | The app serves |
|---|---|---|
| Its state: what waits, what runs, what needs a person | `[agent] state = true` | `GET /_app/state` and the reserved tool `state` |
| Its guide: how to use it well | `[agent] guide = "agent.md"` | the short part as the MCP server's instructions (`GET /_app/agent`), the long part as the reserved tool `guide` |
| What each tool does, and long work as jobs | `[[provides]]` `effect`, `job` | `effect` in `/_app/tools`; a job tool answers at once; the reserved tools `job_status` and `job_cancel` |
| Views of its results in the chat | `[[views]]`, `[[provides]]` `view` | `GET /_app/views/<name>` |

The other way round, `[agent] panel = true` (plan 051, D368) puts the agent
into the app: the kit draws an agent panel on the app's overview and
`workspace` pages, with what the agent does now and what waits for a person,
both from the app's state, so it needs `state = true` (UX S9). The panel is
for people: the image's label `agent` and `GET /_app/agent` name only
`state` and `guide`. See [The agent window](#the-agent-window).

`GET /_app/agent` answers for every contract 3 container app of this kit,
with or without an agent's face: apphost reads it at deploy.

### State

`GET /_app/state` and the tool `state` (no input) answer one shape:

```json
{
  "summary": "Waiting for you: 2 · Running: 1",
  "attention": [
    {"title": "LinkedIn: Advent door 18", "why": "waits for review",
     "href": "/posts/42", "since": "2026-12-18T08:10:00Z"}
  ],
  "counts": {"waiting": 2, "running": 1},
  "updated": "2026-12-18T09:00:00Z"
}
```

| Key | Rule |
|---|---|
| `summary` | one line, 1 to 200 characters, in the installation's language |
| `attention` | what needs a person, at most 20, those that need a person before those that failed: `title` (1 to 120 characters, one line), `why` (at most 120), `href` (a path of the app), `since` (a time, optional), `kind` (`needs`, the default, or `failed`; a failed item is drawn in the failed colour, never as "Needs you") |
| `counts` | at most 10 named numbers (`a-z 0-9 _`), none below 0 |
| `updated` | when the state was read; the kit adds it |

- A `jobs` app gets it from the kit without code of its own: the jobs that
  wait for review and those that failed in the last 24 hours, and the counts
  `waiting`, `running`, `queued` and `failed`. Any app may answer its own with
  `@platform.state` (a function returning a dict of these keys); the kit
  refuses an answer beyond the limits (500, and the log says why).
- To **add** to the state instead of replacing it, an app registers
  `@platform.state_extra` (app-kit#145): a function returning a list of
  attention items, or a dict with `attention`, `counts` and `summary` (one
  more phrase). Its items join the kit's default (or the app's own
  `@platform.state`) in `/_app/state`, the tool `state` and the agent panel;
  the same count key adds up; the phrase follows the summary (or replaces
  "Nothing waits"). A failing extra breaks `/_app/state` like a failing
  state, but never the panel: the panel logs it and leaves it out.
- **No personal data** while the relay cannot tell which person an agent's
  call is for (plan 049, D350): titles of work, never details about people.

### Guide

`[agent] guide` names a Markdown file in the app's folder (`agent.md`). The
**short part**, before the first line that is exactly `---`, is 1 to 2,000
characters: what the app is for, when to use which tool, its rules. The relay
serves it as the MCP server's instructions, so every agent bound to the app
reads it with the tools. The **long part**, after that line, is at most
50,000 characters: procedures and examples, returned by the reserved tool
`guide` (`{"guide": "<the long part>"}`) when an agent needs it. The file is
released with the app: a tool and the text that explains it change together.
A file outside `app/` must reach the image (the Dockerfile copies it).

### Effect, jobs and reserved tools

`[[provides]]` takes three optional keys:

| Key | Rule |
|---|---|
| `effect` | `read` (nothing changes), `change` (the app's own data, which the app can undo) or `outside` (something leaves our systems: a mail, a post, a payment, a file in Drive). The relay passes it on as MCP annotations; an agent's binding waits for a person on `outside`, and on a tool that does not say (`check` warns about one). Whether it is honest is part of the review |
| `job` | template `jobs` only: the kind of job the tool starts (`platform.job_tool`). The call checks the input, queues the job and answers at once with `{"job": "<uuid>", "state": "queued", "href": "<the job's page>"}`; no tool call takes longer than the relay's 30 seconds |
| `view` | the name of a `[[views]]` entry: the chat draws it with the tool's answer |

The kit serves its own tools, listed in `/_app/tools` with `"reserved": true`
and only where they apply; an app's `[[provides]]` never takes their names,
and they are not in the label `provides`:

| Tool | When | Input → output | `effect` |
|---|---|---|---|
| `state` | `[agent] state = true` | `{}` → the state; `view: "state"` when the app declares a view named `state` | `read` |
| `guide` | agent.md has a long part | `{}` → `{"guide"}` | `read` |
| `job_status` | a tool has `job` | `{"job": "<uuid>"}` → `{"job", "kind", "title", "state", "step", "steps": [{"name", "state"}], "typical": [low, high] \| null, "result", "href", "updated"}`. With a view named `job`: `view: "job"` and `visibility: ["app"]` (the job's page follows it, the model does not); without one, neither (the model may ask) | `read` |
| `job_cancel` | a tool has `job` | `{"job"}` → `{"job", "state": "cancelled" \| "stopping"}`; 404 unknown, 409 neither queued nor running | `change` |

`result` is null until the job ends: then `{"files": [...]}` and what the
app adds with `@platform.job_result`, or `{"failure": "<the text a person
reads>"}`. A job's input and log are never in it. `platform.job_page("/posts/{id}")`
sets the job's page (default `/jobs/{id}`).

A tool's entry in `/_app/tools` carries `effect` and `view` as app.toml
declares them, and the reserved ones also `visibility` and `reserved`.

### Views

`[[views]]` declares what the chat draws with a tool's result (the MCP Apps
extension, as AgenticOS draws it): `name` (`^[a-z][a-z0-9_-]{1,39}$`, unique)
and exactly one of `layout` (`card`, `table`, `state`, `job` or `media`) and
`template` (an HTML file in the app's folder). At most 20. The view with
layout `job` is named `job`: a page may call a tool only when that tool's view
is the page's own (the relay and the chat hold it so), and `job_status` names
the view `job`. A job tool says `view = "job"`.

`GET /_app/views/<name>` answers `text/html;profile=mcp-app`: **one
self-contained document of at most 512 KiB** that loads nothing from
elsewhere (the chat runs it in a sandbox with no network). It holds exactly
one `<style data-np-tokens>` with the kit's fallback tokens, which the relay
replaces with the installation's. It draws the tool's `structuredContent`,
sets data only as text (never as HTML), follows the chat's light or dark
theme (`data-theme`) and ends with a link into the app. The relay names it
`ui://<app>/<name>` on each tool whose `view` it is, reads it once at deploy,
and passes it on with exactly the type `text/html;profile=mcp-app` (the only
one the chat shows). Without the installation's brand at the relay, the
fallback tokens in the view are what people see.

The kit's layouts draw these keys of the result (an app's own view draws what
it likes):

| Layout | Keys |
|---|---|
| `card` | `title` or `name`, `state` (a badge), the other fields (a label is the app's word `field_<key>`, else the key) |
| `table` | `rows`, else the first list of objects; at most 8 columns and 200 rows; a row's `href` opens it in the app |
| `state` | the state's `summary`, `counts` and `attention` |
| `job` | a job tool's answer or `job_status`'s; it calls `job_status` through the chat until the job ends |
| `media` | `media` or `image`: a `data:image/png\|jpeg\|webp\|gif;base64,` address, or `{src, alt, caption}`; `title`, `text` |

Every layout also shows `used` (a list: what the result was made from) and
`check` (a text: what the person should check), UX rule A2.

## Files from and to a sandbox

An agent's sandbox hands files to an app, or takes them from it, by a
one-use slot, never through the model (infra plan 054, D382). The kit's
`nexpatch_app.handoff` provides the two tools; the app lists them in
`[[provides]]` and needs `volume`:

```toml
[[provides]]
name = "receive_file"
description = "A one-use slot to upload one file from your sandbox"
effect = "change"

[[provides]]
name = "send_file"
description = "A one-use slot to download one of this app's files"
effect = "read"
```

```python
from nexpatch_app import handoff

handoff.receive(take, types=("image/*", "video/mp4"), max_bytes=300 * 1024 * 1024)
handoff.send(give)
```

`receive_file` (`{purpose, types?, max_bytes?}`) answers `{slot, url,
expires, max_bytes, types, how}`; `send_file` (`{ref}`) answers `{slot, url,
expires, name, bytes, sha256, how}`. `how` is the command for the sandbox:
`curl -fsS -T <file> "<url>?name=<file name>"` or `curl -fsS -o <file> <url>`.
`url` is `HANDOFF_URL` (default `http://handoff:8092`) and the slot
`<app>.<token>`. apphost's bridge and relay stream the file to
`/_app/handoff/<token>` (they ask `.../slot` first). A slot lasts 15
minutes, carries one file and is used once; at most 512 MiB. The kit
checks the size while the file streams in and the type from its first
bytes, never from its name; `take(file)` gets a `handoff.Received` (path,
name, bytes, sha256, type, purpose, who asked) and moves the file out of
`file.path`; a dict it returns goes back to the agent as `ref`.

## The agent window

Every container app with the need `database` (plan 057, D405–D410; it
replaces plan 051's panel beside the work, D368), once the installation
grants it an agent; `[agent] window = false` turns it off, `[agent] panel =
true` changes nothing. The app's lead agent is on every page as AgenticOS's
own assistant draws it: a round launcher at the bottom right with the
agent's face opens a chat window, drawn by the kit's `base.html`; the window
as a page is `/_kit/agent`. Each person has their own conversations (D406);
the answer comes as it is written (D407). The faces are AgenticOS's: the
blob from the agent's handle and colour, or its uploaded picture through
the relay (`GET /agents` lists `slug`, `avatar_color`, `has_avatar`; `GET
/agents/<name>/avatar`). The window makes its tables (`jobs.migrate`) and
runs its jobs itself on its first request.

**Who** is the installation's (D367): apphost passes the agents the app runs
(its `[[apps.app]] agents` grant, lead first) with their public view from
plan 050's manifest as `NEXPATCH_AGENTS`:

```json
[{"slug": "iris", "name": "Iris", "role": "Marketing director",
  "portrait": "/_brand/agents/iris.png", "lead": true}]
```

`name` is required; `slug` (`a-z 0-9 -`), `role` and `portrait` (a path of
the app's host, or `null`: the initials) are optional; the first entry with
`"lead": true` leads, else the first. At most 10. Without the variable, or
with a broken one, nothing is drawn and a message answers that no agent
works in the app. An app never names an installation's agent: its words say
`{agent}`.

**The start** (D408): `[[agent.start]]` in app.toml, at most 4, each
`label` and `ask` (keys of the app's `WORDS`, in `de` and `en`; `{agent}` and
`{page}` are filled in) and an optional `icon` (a Lucide name of the kit);
then the kit's tile "What am I looking at?" with the page's title and path.

**The routes** (the kit's, for people behind the gate; a person reaches
their own conversations only, anything else is 404; errors are pages, or
JSON `{"error", "text"}` when the request accepts JSON):

| Route | What |
|---|---|
| `POST /_kit/agent/send` | a form: `text` (1 to 2,000 characters), optional `conversation` (the person's; none: a new one), `about` (`<kind>:<id>`, resolved by the app's `@platform.agent_about`), `page_title`, `page_path`, `back`. Queues the message as the kit's job `agent_ask`. JSON: `{"message", "conversation", "events", "html"}`; otherwise 303 to `/_kit/agent?c=<id>`. Problems: `empty`, `long`, `busy` (three open per person), `gone`, `none` |
| `POST /_kit/agent/answer` | a form: `message` (one whose answer asked back), `q-<n>` (the chosen labels), `t-<n>` (an own answer): a new message in the same conversation that answers the parked run |
| `POST /_kit/agent/cancel` | a form: `message`; only the person who asked; again, or after the answer: nothing changes |
| `GET /_kit/agent/conversations` | the person's conversations, newest first (HTML, or JSON) |
| `GET /_kit/agent/c/<id>` | a conversation's messages, oldest first (HTML, or JSON with `pending`) |
| `GET /_kit/agent/m/<id>` | one message as the window draws it; header `X-NP-State` |
| `GET /_kit/agent/m/<id>/events` | the message's stream (`text/event-stream`): `text` `{"delta"}`, `rewind` `{"length"}`, `step` `{"id", "name", "state"}` while the agent works, then `done` `{"state", "html"}` (the kept answer), or `wait` when the stream ends before (poll `/_kit/agent/m/<id>` every 5 s) |
| `GET /_kit/agent` | the window as a page: `?c=<id>`, `?new=1`, `?back=<path>` |
| `GET /_kit/agent/face/<handle>` | an agent's face: its uploaded picture through the relay (an hour in the cache), else the blob as SVG |
| `POST /_kit/agent/ask` | plan 051's: as `send` without `conversation` (a new one) |
| `GET /_kit/agent/thread?about=` | plan 051's shared thread, read only |

**The message's run** goes through the relay (plan 032) as the app's
non-person account (D222): `platform.start_agent`, then the run's events
(`GET /agents/requests/<handle>/events`, plan 057) or, where there are none,
the poll. The prompt names the person who asks, the item and the page, and
`user` is the person, until the relay knows the person (D362). It continues
the person's conversation (the AgenticOS conversation's handle is kept with
it, D226). Anything the agent changes goes through the app's tools (D345).
The answer is Markdown made safe on the app's server (D409).

**The tables** in the app's database (the kit's migrations, applied by
`jobs.migrate`): `kit_agent_conversations` (`0005`: whose, which agent, the
title, the AgenticOS conversation's handle) and `kit_agent_messages` (`0003`,
`0005`: who asked, when, the text, the agent, the item, the page, the
answer, the steps, what the agent asked back, the job, the run's handles).
A conversation is its person's (D406); rows without one are plan 051's
shared thread.

`nexpatch-app check` warns when an app needs `agents` but not `database`
(the window needs the database), and A6.

## Roles

Contract 3, container apps, optional (NexPatch/infra plan 059, D425–D433).
The app **declares** its roles and what each may do; the installation
**grants** them to groups and agents in site.toml (`[[apps.app.access]]`). An
app without `[[role]]` behaves as if this section did not exist (D433).

| Key | Rule |
|---|---|
| `id` | `^[a-z][a-z0-9-]{1,31}$`, unique, at most 6 roles |
| `title`, `description` | tables with `de` and `en`, each one line of up to 60 and 200 characters |
| `includes` | roles of this app whose rights it has too; no circle |
| `tools` | names of `[[provides]]`, or the kit's `job_cancel` |
| `people_only` | `true`: no agent ever gets it (default `false`). A role that includes such a role is `people_only` itself |

With roles, every `[[provides]]` tool is named by at least one role, else
app.toml is refused. The kit's `state`, `guide` and `job_status` are open to a
caller with any role; `job_cancel` needs a role that names it.

**Who has a role**: apphost passes the grant as `NEXPATCH_ACCESS`, one line of
JSON:

```json
{"people": "log", "agents": "enforce",
 "access": [{"role": "maker", "groups": ["staff"], "agents": ["Iris"], "alone": false}]}
```

- `people` and `agents` are each `enforce` (refuse) or `log`: log what would
  be refused and let it through.
- **Missing or broken** (not JSON, another mode, a role twice, a wrong type):
  nobody has a role and both enforce; the app starts and logs it. A role in it
  that app.toml does not have stops the start.
- A person's roles come from their groups (`X-Auth-Request-Groups`), an
  agent's from `X-NexPatch-Roles`.

**Tool calls**: the relay refuses first; the app refuses again (403
`{"error"}`) a tool that none of the caller's roles names. Another app (a
caller that is an app id) carries no roles: its grant `uses` is the tool
itself. Any other caller needs a role, also one that is not named. A role for
people only never counts for an agent, whatever the header says. An unknown
tool (404) and a body that is not JSON (400) are answered before the roles
are looked at.

**What a job made** (`job_status`, open to every role): `result` is null for
an agent none of whose roles names a tool that starts such jobs (`job` in
`[[provides]]`; for a kind no tool names, a role that names `job_cancel`).
State, steps and failure are told to all. A hook that knows its `viewer`
(`@platform.job_result def f(job, viewer)`) is asked in every case, and what
it returns is told, without the file names. `log` mode keeps nothing back.
`@platform.state` and `@platform.state_extra` may take `viewer` too: the
`ToolCall`, the signed-in `User` whose window it is, or none for
`GET /_app/state` (apphost asks, nobody is signed in).

**The kit's own pages and routes** for people:

| What | Who, in an app with roles |
|---|---|
| Cancel, Start again and Dismiss on the job page (the buttons), `POST /_kit/jobs/<id>/dismiss` | a role that names `job_cancel`; without such a role nobody |
| The agent window: launcher, `ask_button`, `ask_form` and every route under `/_kit/agent` (but the faces) | `[agent] role`, a role of the app; without it nobody |
| An agent's face, `/_kit/`, `/_brand/` | as without roles |

The window is closed without a declared role because the agent works with its
own roles: a person who may ask it could do through it what they may not do
themselves. `check` warns when nobody may use the window or act on a job. The
app's own routes behind Cancel and Start again (`cancel_url`, `retry_url`)
need the app's own `require_role`.

**`check --live`** calls the tools of an app with roles as an agent with the
first role that is not `people_only`, and once without a role: that must be
403. With agents on `log` it is let through, which the check only notes; it is
an error when `NEXPATCH_ACCESS` is set for the check too, with the value the
app has, and says `enforce`.

**The log line** of a refusal, or of what `log` let through, has these keys;
`who` is the username or `agent:<name>`, never an address, and `path` the
route's pattern:

```json
{"event": "access", "decision": "would_refuse", "who": "anna", "role": "approver", "path": "/posts/{id}/approve"}
```

`decision` is `refused` or `would_refuse`; a tool call and a job action have
`tool` in place of `role`. The Python names are in
[docs/roles.md](../docs/roles.md).

## Data rules

Contract 3 (D258): `[data]` is required.

| Key | Rule |
|---|---|
| `personal` | required, `true` if the app stores personal data |
| `owns` | the data this app is the source of truth for: at most 10 one-line texts |
| `reads_from` | shared data it reads from its source instead of copying: each `nexana:<thing>`, `keycloak:people`, `drive` or `app:<app>` |

Shared company data has **one source**: customers and projects in Nexana,
people in Keycloak, documents in Drive. An app reads them through a provided
tool or a connection and keeps at most a cache.

An app with `personal = true` answers `GET /_app/data/export?user=<email>`
(every record it keeps about that person) and `POST
/_app/data/delete?user=<email>` (deletes or anonymises them; the number in
`deleted`). apphost calls them for a data request across all apps (`app_data`;
a delete needs a person's approval). In Python:
`platform.data_export(fn)` and `platform.data_delete(fn)`, each `fn(email)`
returning a list of dicts and an int. `check --live` calls both for an
address that belongs to nobody; apphost refuses the deploy without them.

## Owner, tier and review

Contract 3 (D255).

- `owner` answers for the app. A person, never a group.
- `tier = "internal"` (default): for the team. `tier = "showcase"`: may be
  shown to or installed for customers; needs `[data]` with `owns` filled in
  and, with `personal = true`, the data endpoints. Beyond the kit's checks a
  showcase app also needs a passing `grace / review` and a person's approval on
  every change, the design check, an Uptime Kuma monitor and a page in the
  team guide.
- `review_by`: the day the owner confirms the app is still needed, at most 183
  days ahead when checked. After it passes, apphost tells #ops (and the owner's
  department lead) on that day and 7, 14 and 21 days later; after 30 days it
  stops the app (containers down, data and volume kept). Deploying a version
  with a new future `review_by` starts it again. A leaver as owner is
  reported the same way by the nightly drift check.

## Static apps

`kind = "static"`, `template = "page"`: an AgenticOS page with a send button,
never run by apphost. Keys: `audience` (`members` or `public`), `recipient`
(`mail:<address>`, `matrix:#<room>` or `nexana:<project>`; the send workflow
takes it from its registry, never from the page) and `fields` (the path of a
JSON Schema of what the button delivers). The page loads nothing from
elsewhere and its form's `data-app` is the app's id. Contract 3's `tier`,
`review_by` and `[data]` apply; `[[provides]]` does not.

## Checks

| Check | What it refuses |
|---|---|
| `nexpatch-app check [DIR]` | an app.toml that breaks the schema; missing files; a Dockerfile without the labels or the build check; contract 1 after 2027-03-31; a `review_by` that has passed or is more than 183 days ahead; `personal = true` without the data handlers in `app/`; for contract 3 an app that breaks [the style kit](#the-style-kit); a missing or too long agent.md or view template, or one the image does not get. Warns on contracts 1 and 2 (and on their style), and on a provided tool without `effect` |
| `nexpatch-app check --live URL [DIR]` | a running app whose endpoints, metrics or well-known break the contract; for contract 3 also a `/_app/tools` that names other tools than app.toml (DIR's, else the current folder's, else well-known's `provides`), a tool without object schemas, an unknown tool not answered 404, a body that is not JSON not answered 400, and missing or wrong data endpoints when `personal = true`; from plan 049 also a `/_app/agent` that differs from app.toml, a state that breaks its shape, a missing reserved tool, and a tool whose `effect` or `view` differs from app.toml |
| app-kit's canary (D254) | a kit release that breaks the templates or the canary apps: `v1` moves only when all pass |
| apphost `deploy_app` | an image without the contract labels, a digest not from the `image` check run, an app not in `[[apps.app]]`, a contract it no longer accepts, missing data endpoints |
| Nightly drift check | an app not on `app.yml@v1`, an owner who left, a passed `review_by`, a grant to a tool nobody provides |

## Migrate

**Contract 2 → 3**

1. app.toml: `contract = 3`; add `tier = "internal"`, `review_by = "<a day
   within 183 days>"` and a `[data]` table (`personal`, `owns`,
   `reads_from`); `[[provides]]` for each tool the app offers.
2. pyproject.toml: the kit's wheel 1.5.0 or newer, `uv lock`.
3. Dockerfile: add `APP_TIER APP_REVIEW_BY APP_PERSONAL APP_PROVIDES` to
   both `ARG` lines and the labels `ai.nexpatch.app.tier="$APP_TIER"`,
   `ai.nexpatch.app.review_by="$APP_REVIEW_BY"`,
   `ai.nexpatch.app.personal="$APP_PERSONAL"`,
   `ai.nexpatch.app.provides="$APP_PROVIDES"` (copy from a new app's
   Dockerfile).
4. With `personal = true`: `platform.data_export` and `platform.data_delete`.
5. `uv run nexpatch-app check`, `uv run pytest`, then run the app and
   `nexpatch-app check --live http://127.0.0.1:8000 .`.

**Contract 1 → 2**, then the steps above:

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

## Changelog

### Neutral without a brand (infra plan 061, D445)

- Without an installation's brand kit an app looks neutral: grey, the device's
  fonts, its title instead of a logo, its first letter as the icon. Before, the
  kit fell back to NexPatch's look.
- `NEXPATCH_HOME_URL` and `NEXPATCH_DOCS_URL` have no NexPatch address as their
  default: Home is `/`, Docs is left out. apphost sets both.
- `nexpatch-app bundle --brand <folder>` (or `NEXPATCH_BRAND_DIR`) puts the
  installation's brand into a static page; without it the page is neutral.
- No new contract: an app changes nothing.

### Roles (plan 059, D425–D433, additive)

- [Roles](#roles): optional `[[role]]` in contract 3, the label `roles`,
  `GET /_app/roles`, `NEXPATCH_ACCESS` and `X-NexPatch-Roles`; the app
  refuses an agent a tool none of its roles names. No new contract: an app
  without roles is as before.
- `[agent] role` (optional): who may use the agent window in an app with
  roles; the kit's job actions need a role that names `job_cancel`.
- The hooks `@platform.state`, `state_extra` and `job_result` may take
  `viewer`; `job_status` keeps a job's result from an agent that may not
  start such jobs.
- app.yml's pictures of an app with roles are taken with every role.

### Only the window talks (Studio 2026-12-20, additive)

- `[agent] waits = false` (optional): the window leaves out "Waits for you"
  on every page; the launcher's dot still says something waits.
- `ask_button(..., send=False)`: a page's button fills the window's composer
  (a new conversation about the item) instead of sending, so the person
  finishes the sentence in the window.
- `{% block agent_note %}` on an item's page: plain text the window shows
  under its header as the lead agent's note on that item.

### The agent window (plan 057, D405–D410, additive)

- [The agent window](#the-agent-window) replaces the agent panel: AgenticOS's
  launcher and window on every page of a container app with a database,
  with AgenticOS's faces; each person's own conversations; answers as they
  are written. `[agent] window = false` turns it off; `panel` changes
  nothing; S9 (the panel needs the state) is retired.
- `[[agent.start]]` (optional): the window's start tiles.
- New routes under `/_kit/agent`; the table `kit_agent_conversations` and
  more columns in `kit_agent_messages` (migration `0005`). No new contract:
  all of it is optional in 3.

### Files from and to a sandbox (plan 054, D382, additive)

- [Files from and to a sandbox](#files-from-and-to-a-sandbox): the tools
  `receive_file` and `send_file` from `nexpatch_app.handoff`, and
  `/_app/handoff/<token>`, which apphost keeps private like every `/_app/`
  path. Needs apphost with the handoff (bridge `:8092`, relay `/handoff/`).

### Layouts and the agent in the app (plan 051, D366–D370, additive)

- [Pages and navigation](#pages-and-navigation): the layouts `gallery` and
  `workspace`, and `icon` on `[[pages]]`.
- [The agent's face](#the-agents-face): `[agent] panel`; [The agent
  panel](#the-agent-window): `NEXPATCH_AGENTS`, `POST /_kit/agent/ask`,
  `POST /_kit/agent/cancel`, `GET /_kit/agent/thread`, the table
  `kit_agent_messages`.
- The checks S8–S10 warn; errors for contract 3 from 2027-02-01. No new
  contract: all of it is optional in 3.

### The look (plan 051, D365, D367, additive)

- [The look](#the-look): optional `[look]` (`artwork`, `density`) in
  contract 3; the label `look`, only for an app with `[look]`;
  `NEXPATCH_LOOK` from apphost.
- No new contract: all of it is optional in 3.

### Apps for agents (plan 049, D345–D351, additive)

- [The agent's face](#the-agents-face): optional `[agent]` (`state`,
  `guide`) and `[[views]]`; `effect`, `job` and `view` in `[[provides]]`.
- `GET /_app/agent`, `GET /_app/state`, `GET /_app/views`,
  `GET /_app/views/<name>`; the reserved tools `state`, `guide`, `job_status`
  and `job_cancel`; `effect`, `view`, `visibility` and `reserved` in the
  listing of `/_app/tools`.
- The labels `agent` and `views`, only for an app with an agent's face.
- `check` and `check --live` cover them; a provided tool without `effect` is
  a warning. No new contract: all of it is optional in 3.

### One header (plan 064, D477, D478, D481, additive)

- `/_kit/bar.js`, loaded by `base.html`: a search in the Apps menu (Ctrl K or
  ⌘K), and the menus close with Escape and a press elsewhere. Without it the
  bar works as before.
- `NEXPATCH_APPS`: an entry may have `group` (its heading, instead of its
  section's) and `description` (its title, read by the search).
- `shell.html`: `top(shell, page, row)` draws a second row for a page's own
  controls; `page.person_url` lets `bar.js` fill in the person on a page
  whose HTML is the same for everyone; `page.own_search` leaves the page its
  own Ctrl K. `shell_version` stays 2: nothing around the bar has to change.

### One frame (app-kit 1.14.0, plan 045, D309–D316, additive)

- The shell is one macro file, `nexpatch/shell.html` (`top`, `side`, `foot`,
  `login`; `shell_version = 1`), with `shell.css` and `shell-words.toml`;
  infra renders the platform's pages from the same file.
- [Pages and navigation](#pages-and-navigation): optional `[[pages]]` and
  `[nav]` in contract 3; the kit's five layouts; `nav_children`;
  `page add`; `front_end`. `app_nav` still works and is warned about.
- The labels `kit` and `warnings` (app.yml).
- The checks S1–S5 warn; errors for contract 3 from 2027-02-01.

### Style kit (app-kit 1.7.0, plan 035, additive)

- [The style kit](#the-style-kit): `check` holds apps to it (contract 3:
  error; 1 and 2: warning).
- The kit's CSS follows the company style guide; `base.html` loads
  `/_brand/fonts.css` (fonts in the fallback brand, the kit's own Inter copy
  is gone) and the skin (`NEXPATCH_SKIN`).
- The plan 035 tokens in the fallback brand.
- One header and one navigation: the shell as the platform's (app as the
  current item, style guide in the footer, `NEXPATCH_LANGUAGE`), the side
  bar `app_nav`; `check` refuses a page with a `<header>` of its own.
- The person's menu behind the initials, with Sign out (app-kit 1.8.0).

### v3 (app-kit 1.5.0, plan 037, D253–D258)

- This document and `app.schema.json` are the contract's only home (D253);
  the kit's releases are tested by a canary before `v1` moves (D254).
- New keys `tier`, `review_by` (required) and the labels
  `ai.nexpatch.app.tier`, `.review_by`, `.personal`, `.provides` (D255;
  `.provides` from app-kit 1.5.1).
- `[[provides]]`, `GET /_app/tools`, `POST /_app/tools/<name>`, the relay's
  `/tools/` and `/mcp/` routes, grants `uses` and `tools_for_agents` (D256,
  D257).
- `[data]` (required) with `personal`, `owns`, `reads_from`;
  `/_app/data/export` and `/_app/data/delete` for personal data (D258).
- well-known adds `tier`, `review_by`, `personal`, `provides`.
- `nexpatch-app check` warns on contract 2.
- `volume` also brings `DATA_KEY_FILE` (apphost 0.11.0); app-kit 1.6.0 adds
  `platform.encrypt`, `decrypt`, `write_encrypted`, `read_encrypted` with the
  `crypto` extra. Additive: no app has to use it.

### v2 (app-kit 1.4.0, plan 036, D248–D252)

- `template` (required): `page`, `web` or `jobs`.
- Fixed endpoints `/_app/health/live`, `/_app/health/ready`, `/_app/metrics`
  replace the `health` key; the `app_*` metrics, JSON logs and request ids.
- The label `ai.nexpatch.app.template`; well-known adds `template`.

### v1 (app-kit 1.0.0, plan 030, D203–D213)

- `contract`, `id`, `kind`, `owner`, `title`, `description`, `design`; static
  apps with `audience`, `recipient`, `fields`.
- The labels `ai.nexpatch.app.*`, the build check, `/.well-known/nexpatch-app`.
- The design kit: `--np-*` tokens only, `/_kit/`, `/_brand/`.
