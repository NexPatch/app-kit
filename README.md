# app-kit

The **contract**, the **bootstrap package**, the **design kit** and the **one
CI workflow** of every NexPatch app, hosted (a container apphost runs) or
static (a page with a send button). Why:
[NexPatch/infra plan 030](https://github.com/NexPatch/infra/blob/develop/planning/030-app-contract-and-static-apps.md)
(D203, D205, D206, D213), building on plan 023 (hosted apps).

| Part | Where | Replaces (before plan 030, copied into every app) |
|---|---|---|
| The contract v1 of `app.toml` | [contract/app.schema.json](contract/app.schema.json) | the rules inside each `app/appconfig.py` |
| Python package `nexpatch-app` | [src/nexpatch_app/](src/nexpatch_app/) | `app/appconfig.py`, `app/platform.py`, `app/db.py`, `templates/base.html`, `static/style.css` |
| CLI `nexpatch-app` | `new`, `id`, `check`, `labels`, `kind`, `bundle` | `python -m app.appconfig`, the manual "Use this template" steps |
| Reusable workflow | [.github/workflows/app.yml](.github/workflows/app.yml) | `checks.yml`, `image.yml`, `pr-title.yml` |
| GitHub App "NexPatch Review" | [review-app/](review-app/) | (new: Grace's check run, D207) |

This repository is public (D205), so CI, Docker builds and the offline
sandbox install the kit without a token. It holds no secrets.

## The contract: declare in app.toml, grant in site.toml

An app **declares** what it is in `app.toml`. A person **grants** what it
may do in the installation's `site.toml` `[[apps.app]]` (NexPatch/site-nexpatch
for ours): who may open it, public paths, its needs, limits. Neither replaces
the other.

```toml
contract = 1                      # contract version, checked by every tool
id = "app_7kq2m9x4tc"             # set once at creation, never changes
name = "angebote"                 # address and repository; may be renamed
kind = "container"                # or "static"
owner = "fabian"                  # a person's Keycloak username, accountable
title = "Angebote"
description = "Track offers"
design = "nexpatch/1"             # version 1 of the --np-* token contract
port = 8000                       # container only
health = "/healthz"               # container only
needs = ["database"]              # container only: database, volume, model, agents
```

| Key | Kind | Rule |
|---|---|---|
| `contract` | all | `1` |
| `id` | all | `app_` and 10 characters of Crockford's base32 (`0-9 a-z` without `i l o u`); `nexpatch-app id` makes one. Unique in the installation. app-template's own id (`app_284zmvtnxm`) is refused for any other name |
| `name` | all | `^[a-z][a-z0-9-]{1,29}$`; not `www`, `api`, `mcp`, `oauth2`, `admin`, `apps`, `bridge`, `preview` |
| `kind` | all | `container` or `static` |
| `owner` | all | `^[a-z][a-z0-9._-]{1,62}$`, a person, never a group |
| `title`, `description` | all | one line, up to 60 and 200 characters |
| `design` | all | `nexpatch/1` |
| `port`, `health`, `needs` | container | 1024–65535 (8000); a path (`/healthz`); any of `database`, `volume`, `model`, `agents` |
| `audience` | static | `members` or `public` |
| `recipient` | static | `mail:<address>`, `matrix:#<room>` or `nexana:<project>` |
| `fields` | static | the path of a JSON Schema of what the send button delivers |

Unknown keys are refused. `nexpatch_app.config` implements the schema; the
tests check that both accept and refuse the same files.

### The image's labels

A container app's image carries app.toml as labels; apphost reads them.

| Label | From |
|---|---|
| `ai.nexpatch.app.name`, `.port`, `.health`, `.needs` | as before plan 030 (`needs` comma-separated, fixed order) |
| `ai.nexpatch.app.contract`, `.id`, `.owner`, `.kind`, `.design` | contract v1 |
| `org.opencontainers.image.revision` | the full commit the image was built from |

`nexpatch-app labels` prints them; `--build-args` and `--docker-args` give the
Dockerfile's `APP_*` arguments, and `python -m nexpatch_app.config --check` in
the Dockerfile fails the build when an argument differs from app.toml.

## Enforced in five places

No single place has to hold (plan 030, B4):

| Where | What it refuses | State |
|---|---|---|
| `nexpatch-app check` (locally, pre-push hook, sandbox, CI) | an app.toml that breaks the schema; missing files; a Dockerfile without the labels; with `--site`, an id or owner that differs from `[[apps.app]]` or an id another app has | this repository |
| Org ruleset on `app-*` | a merge without `app / checks`, `grace / review` and a person's approval | plan 030 step 3 |
| apphost `deploy_app` | an image without the contract labels, a digest not from the `image` check run, an app not in `[[apps.app]]`, an id that differs from the listed one | apphost, plan 030 step 3 |
| site-nexpatch CI | an `[[apps.app]]` without a repository, or whose app.toml has another id or owner (`nexpatch-app check --site`) | plan 030 step 5 |
| Nightly drift check in infra | an `app-*` repository not on `app.yml@v1`, an owner who has left, a listed app never deployed | plan 030 step 5 |

## Start an app

```bash
uvx --from git+https://github.com/NexPatch/app-kit@v1 nexpatch-app new offers --owner fabian
cd app-offers && uv lock && git init
```

`new` writes the whole repository (the skeleton in
[src/nexpatch_app/skeleton/](src/nexpatch_app/skeleton/)) with a fresh id,
except `uv.lock`. `--kind static` writes a static app instead, `--briefing` a
briefing app ([Briefing apps](#briefing-apps)). NexPatch/app-template
is exactly this output (name `template`), plus its `uv.lock`, and checks
itself against it. An agent works from app-template in its sandbox and hands
the folder to the app bridge (app-template's AGENTS.md); it must set a new
`id` with `nexpatch-app id` first, which `check` enforces.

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
httpx for `platform` and `design`; `config`, `send` and the CLI need only the
standard library.

**The AgenticOS `appdev` sandbox is offline**, so its image must have the kit
installed (NexPatch/infra `stacks/agenticos`, done there):

```bash
uv pip install --system "nexpatch-app[web] @ https://github.com/NexPatch/app-kit/releases/download/v1.0.0/nexpatch_app-1.0.0-py3-none-any.whl"
```

## The package

| Module | What | Needs |
|---|---|---|
| `config` | read and check app.toml, the labels | standard library |
| `platform` | `setup(app)` (health path, `/.well-known/nexpatch-app`, `/_kit/`, `/_brand/`, security headers); the signed-in person from the gate; database, volume, model relay, AgenticOS agents through the relay; forms | `[web]` |
| `db` | the app's SQL migrations, in order, once each | psycopg (the app's) |
| `design` | `templates(dir)` with `nexpatch/base.html`; `bundle()` for static pages | `[web]` for `templates` |
| `send` | the send button's link format (`send.js` is the button) | standard library |
| `testing` | pytest fixtures: `signed_in`, `database_url`, `model_env`, a clean environment | pytest |
| `briefing` | briefing apps (infra plan 031): `week.toml`, the agents' answers as cards, the Today page; see [Briefing apps](#briefing-apps) | `[web]` for `mount`, psycopg for `PostgresStore` |
| `cli` | `nexpatch-app` | standard library |

`/.well-known/nexpatch-app` answers `{"contract", "id", "name", "owner",
"kind", "design", "version", "revision"}`; version and revision come from the
image (`APP_VERSION`, `APP_REVISION`, set by the Dockerfile).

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
| `/_brand/tokens.css`, `/_brand/logo.svg`, `logo-dark.svg`, `icon.svg` | apphost, from the installation's brand kit; the app's own copy is the fallback | the colours and marks |
| `/_kit/shell.css`, `app.css`, `inter.woff2`, `send.js` | the app (`platform.setup`) | the kit |

A container page loads `/_brand/tokens.css` **first**, then the kit's CSS,
then its own. A client installation gets its own brand without changing the
app.

The fallback `src/nexpatch_app/brand/tokens.css` is **generated**, never
edited: `scripts/gen_tokens.py` renders `brand/tokens.css.j2` (a copy of
infra's `ansible/roles/stack/templates/brand/tokens.css.j2`) with
`brand/brand.toml` (site-nexpatch's `site.toml` `[brand]` values), as infra's
stack role does. CI and a test fail when it is stale. To take a new brand:
`uv run python scripts/gen_tokens.py --from <infra clone> <site-nexpatch clone>`.

**Static apps** (AgenticOS pages: sandboxed, no outside CSS) get the
generated tokens **inlined at build time**: `nexpatch-app bundle <dir>`
turns the page's `<link href="/_brand/tokens.css">`, `/_kit/*.css`,
`/_kit/send.js` and `/_brand/*.svg` into inline `<style>`, `<script>` and
`data:` URLs (without the font).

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

`nexpatch-app new <name> --owner <user> --kind static` writes `app.toml`,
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

That is the container skeleton with `needs = ["database"]`, an example
`week.toml`, an `app/main.py` that calls `briefing.mount` and a Dockerfile
that copies `week.toml` into the image. The engine is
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
another origin is refused) that redirects back. The page is German.

**Storage**: `PostgresStore` with the app's database; its tables start with
`briefing_` and come from `briefing.migrate(conn)`, recorded in the app's
`schema_migrations` next to the app's own files. Without a database
(`DATABASE_URL_FILE` unset) `mount` keeps everything in memory, for tests
and a laptop.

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
attached. The **major tag `v1`** moves with every v1 release: the release
workflow tags the release's commit `v1` and force-pushes that tag, so every
app's `app.yml@v1` runs the newest v1. A breaking change to the contract, the
check names or the labels is `v2`, a new major tag, never a move of `v1`.
Apps pin the package itself to an exact version (the wheel URL and `uv.lock`)
and move it in a pull request.

## Develop

[CONTRIBUTING.md](CONTRIBUTING.md); for coding agents, [AGENTS.md](AGENTS.md).

| Path | What |
|---|---|
| `contract/app.schema.json` | the contract v1, the published definition |
| `src/nexpatch_app/` | the package; `kit/` the kit's files, `brand/` the generated fallback brand, `templates/nexpatch/` the base layout, `skeleton/` what `new` writes |
| `brand/`, `scripts/gen_tokens.py` | the sources of the fallback tokens and their generator |
| `.github/workflows/app.yml` | the apps' one CI entry point |
| `review-app/` | the GitHub App "NexPatch Review" |
| `tests/` | pytest |
