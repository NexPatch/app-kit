# Agents

You are building a **NexPatch hosted app**: a small web app at
`https://<name>.apps.nexpatch.ai` that people open in the browser after
signing in. Read this file to the end before you write code. What the app is:
[README.md](README.md). Why it works this way: NexPatch/infra plan 023
(D155–D164) and plan 030 (the app contract and the kit, D203–D206).

## The stack is fixed

Python 3.12 with exactly the packages in `pyproject.toml` and `uv.lock`:

| Package | For |
|---|---|
| nexpatch-app (the kit, NexPatch/app-kit) | the contract check, the platform's helpers, the design, test fixtures |
| FastAPI, uvicorn | routes and the server |
| Jinja2 | HTML pages, rendered on the server (`app/templates/`) |
| psycopg 3 | Postgres (`needs = ["database"]`) |
| httpx | the model (`needs = ["model"]`), and the tests |
| pytest, ruff | tests and lint (not in the image) |

**You cannot install anything else**, and you must not add a package to
`pyproject.toml`: the sandbox has no internet, and a reviewer refuses new
packages. The Python standard library is fine. Some things that follow:

- Forms: use `await platform.read_form(request)`. FastAPI's `Form(...)` needs
  python-multipart, which is not in the stack.
- No CDN, no web fonts, no JavaScript framework. Plain HTML and CSS: every
  page extends the kit's `nexpatch/base.html`, which brings the NexPatch look
  (`/_kit/tokens.css`, `shell.css`, `app.css`: headings, `.card`, `.muted`,
  `.error`, `.small`, forms, buttons, `ul.list`, tables). Put only what the
  app adds in `app/static/style.css`, with the brand's tokens
  (`var(--np-accent)`, `var(--np-card)`, ...), and a little vanilla JavaScript
  in `app/static/` where it really helps. The page's
  Content-Security-Policy allows only the app's own files: inline `<script>`
  and `style="..."` attributes do not work. Put them in `app/static/`.
- Async tests: `@pytest.mark.anyio` (the kit sets `anyio_backend`).

## Start

1. **Describe the app** in `app.toml` (contract v2):
   - `name = "offers"`: lowercase letters, digits and `-`, 2 to 30
     characters, starting with a letter; not `www`, `api`, `mcp`, `oauth2`,
     `admin`, `apps`, `bridge` or `preview`. The app will be at
     `offers.apps.nexpatch.ai` and its repository `NexPatch/app-offers`. The
     name must be the one you pass to `propose_app`.
   - `id`: a new app needs **its own id**. If `id` is app-template's
     (`app_284zmvtnxm`), replace it with the output of `uv run nexpatch-app id`.
     Never change the id of an app that has one.
   - `owner`: the Keycloak username of the **person who asked** for the app
     (a person, not a group). They are accountable for it.
   - `title` and `description`: one line each, for people (home tile, page title).
2. **Say what it needs** in `app.toml`, and only that:

   | `needs` | The app gets | Read it with |
   |---|---|---|
   | `"database"` | a Postgres database of its own | `platform.connect()` |
   | `"volume"` | a persistent folder `/data` | `platform.data_dir()` |
   | `"model"` | the company model through the platform's relay | `await platform.llm_chat(messages)` |
   | `"agents"` | AgenticOS agents a person named in site.toml (`agents = [...]`), through the relay | `await platform.run_agent(name, prompt)` |

   **A person must grant each need** in the installation's `site.toml`
   before the app can be deployed. An app an agent built starts narrow:
   signed-in staff only, no public paths and no model. If the app needs the
   model or a public page, say so in the summary of your proposal; a person
   decides.
3. Leave `contract`, `kind`, `template`, `design` and `port` as they are.

## What the platform gives the app

Use the kit's helpers (`from nexpatch_app import platform`); don't read
headers, files or variables yourself. `platform.setup(app)` in `app/main.py`
already gives the app `/_app/health/live`, `/_app/health/ready`, `/_app/metrics`, `/.well-known/nexpatch-app` and `/_kit/`.

- **Who is signed in:** `platform.current_user(request)` returns a `User`
  (`name`, `email`, `groups`) or `None`. It comes from the headers
  `X-Auth-Request-User`, `X-Auth-Request-Email` and `X-Auth-Request-Groups`,
  which the platform's gate sets after Traefik has removed any the browser
  sent. Trust them and nothing else: never take a person's identity from a
  form field, a query parameter or a cookie. On public paths (only those
  `site.toml` lists, such as `/i/`) the headers are absent and the user is
  `None`. `platform.require_user` is a dependency that answers 401 instead.
- **The database:** `with platform.connect() as conn:`. Leaving the block
  commits. Write routes that use the database as `def`, not `async def`
  (FastAPI runs them in a thread). Always pass values as parameters:
  `conn.execute("SELECT * FROM notes WHERE id = %s", (note_id,))`, never an
  f-string.
- **Tables:** add `migrations/0001_<what>.sql`, `0002_...` and so on. They run
  in order when the app starts and each runs once (the kit's `nexpatch_app.db`). Never change
  a migration that was released: add a new one.
- **The model:** `await platform.llm_chat([{"role": "user", "content": "..."}])`
  returns the answer as text, or raises `platform.ModelError`; show a short
  message to the person then. Keep prompts short; the model is shared.
- **Agents:** `await platform.run_agent("Nora", question, user=user.display)`
  asks an AgenticOS agent and waits for its answer (`answer.output`), with
  the agent's own knowledge and tools; it raises `platform.AgentError`
  (`.status` 403: that agent is not granted to this app). Pass `user` from
  `platform.current_user`, and `conversation=answer.conversation` to go on
  in the same chat. Use an agent when the app needs what the agent knows or
  can do; use the model for plain text work.
- **Files:** the root file system is read-only. Write only to `/tmp`
  (lost on restart) and, with `volume`, to `platform.data_dir()`.

## Rules

- **No network at run time** except the model and the agents through the
  platform's relay (`LLM_BASE_URL`, `AGENTS_URL`). The app
  has no internet: no outside APIs, no downloads, no links to scripts,
  styles or fonts elsewhere.
- **No secrets in code**, tests, templates or log lines. The database
  password and the model key arrive as files; never print them.
- **Escape what people type.** Jinja escapes by default: never use `|safe` or
  `Markup` on it.
- **Forms post to the app itself** with `method="post"`, and the handler uses
  `platform.read_form`, which refuses posts from other sites. After a
  successful post, redirect (303) to a page.
- **Write tests** for every route and every rule you add (`tests/`). Use the
  `client` fixture in `tests/conftest.py` and the kit's `signed_in`; fake the
  model with `httpx.MockTransport` and the kit's `model_env` fixture (pass
  `transport=` to `platform.llm_chat`), and the agents with the kit's
  `agents_env` fixture and `FakeAgents` (pass its `transport` to
  `platform.run_agent`); database tests take the kit's
  `database_url` fixture (they are skipped where no test database
  exists, as in your sandbox, so keep the logic you can test without one in
  plain functions).
- **Keep it small.** A few routes, a few templates, one stylesheet. A person
  reviews every line; a small app is reviewed and merged sooner.
- **Don't change** the Dockerfile, `.github/`, `.githooks/` or
  `pyproject.toml` unless the person asked you to, and never the kit's files.
  Change `app.toml`, `app/main.py`, `app/templates/`, `app/static/`,
  `migrations/`, `tests/` and the README's first lines (what this app is).

Before you hand it in, all of these pass:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run nexpatch-app check
```

## Hand it in

In the sandbox, the app's folder is `/workspace/<name>`. Stage it with the
app bridge (it is the only address the sandbox reaches), leaving out what is
built locally and `.github/` (CI is not the agent's to change):

```bash
tar czf - -C /workspace/<name> \
    --exclude=./.github --exclude=.git --exclude=.venv --exclude=__pycache__ \
    --exclude=.pytest_cache --exclude=.ruff_cache . \
  | curl -sS --data-binary @- -H 'Content-Type: application/gzip' http://bridge:8090/stage
```

It answers `{"stage_id": "...", "files": n}`. The bridge refuses more than
20 MiB or 2000 files, a file over 2 MiB, links, `.git/` and `.github/`. It
lays what you stage on top of the repository's `main`: a file you leave out
stays, a file you stage replaces it. Then call the
tool **`propose_app(app, stage_id, title, summary)`**: `app` is the name in
`app.toml`, `title` a Conventional Commit (`feat: track our offers`),
`summary` what the app does, for whom, which needs it asks for and why. The
bridge creates `NexPatch/app-<name>` from NexPatch/app-template if it does not exist
and opens a pull request into `main`; give the person its address.

What happens next is up to people:

1. A person reviews the pull request and merges it, or asks for changes
   (you then propose again: a new pull request on the same repository).
2. CI builds the image; a release gives it a version.
3. A person adds the app to `site.toml`. **The first deploy is staff only**,
   without public paths or the model.
4. A person asks the ops agent to deploy it; every deploy needs their
   approval.

## People and coding agents working in this repository

The process is NexPatch's
[way of working](https://github.com/NexPatch/infra/tree/develop/docs/way-of-working),
in particular its Coding agents rules, with `main` as the integration
branch here: branch from `main`, open a pull request into `main`, never push
to `main` ([CONTRIBUTING.md](CONTRIBUTING.md)).
