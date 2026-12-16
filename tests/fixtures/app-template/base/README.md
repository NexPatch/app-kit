# app-@@NAME@@

**@@TITLE@@**: @@DESCRIPTION@@

A NexPatch **hosted app** at `https://@@NAME@@.apps.nexpatch.ai`, behind the
Keycloak sign-in, without internet. apphost runs it
([NexPatch/infra plan 023](https://github.com/NexPatch/infra/blob/develop/planning/023-hosted-apps.md));
it follows the app contract v2 (template `@@TEMPLATE@@`) and uses the kit
[NexPatch/app-kit](https://github.com/NexPatch/app-kit) (plan 030).
[AGENTS.md](AGENTS.md) is what a coding agent reads before changing it.

| | |
|---|---|
| Id | `@@ID@@` |
| Owner | `@@OWNER@@` |
| Kind | container |

## app.toml

What the app **declares**: its id, name, owner, title, description, design,
port and needs ([app.toml](app.toml); the contract is the kit's
`contract/app.schema.json`). What a person **grants** (who may open it, public
paths, the needs, limits) is in the installation's `site.toml`
(`[[apps.app]]` in NexPatch/site-nexpatch), else apphost refuses the deploy.

```bash
uv run nexpatch-app check     # app.toml and the files the contract asks for
```

`needs` are any of `database`, `volume`, `model` and `agents`. With
`agents`, the app asks AgenticOS agents through the platform's relay, with
their knowledge and tools and without a key of its own. The agents must be
named in the app's `[[apps.app]] agents = ["Nora"]` in site.toml:

```python
answer = await platform.run_agent("Nora", question, user=user.display)
return answer.output  # answer.conversation continues the chat
```

## Run it locally

```bash
git config core.hooksPath .githooks
uv sync
uv run uvicorn app.main:app --reload       # http://127.0.0.1:8000
```

Locally nobody is signed in: the gate's headers are missing. To see a page as
a signed-in person: `curl -H 'X-Auth-Request-Email: you@nexpatch.ai' http://127.0.0.1:8000/`.
An app with `needs` starts only with their variables set
([.env.example](.env.example)).

## Test

```bash
uv run ruff check . && uv run ruff format --check .
uv run pytest
```

The database tests run only with `TEST_DATABASE_URL` (a throwaway Postgres,
[CONTRIBUTING.md](CONTRIBUTING.md)); the model tests use a fake model.

## CI and the image

One workflow, [.github/workflows/app.yml](.github/workflows/app.yml), calls
the kit's `app.yml@v1`:

| When | Check | What |
|---|---|---|
| pull request, push to main | `app / checks` | `nexpatch-app check`, ruff, shellcheck, pytest with a throwaway Postgres, the PR title, an image build without push |
| push to main | `app / image` | pushes `ghcr.io/nexpatch/app-@@NAME@@:sha-<full commit>` (never overwritten, never `latest`) and posts the check run `image` with the digest |
| release | `app / image` | adds `:<version>` on the same digest ([release-please.yml](.github/workflows/release-please.yml)) |

The image's labels `ai.nexpatch.app.*` come from app.toml
(`uv run nexpatch-app labels`); the Dockerfile refuses build arguments that
differ from it:

```bash
docker build $(uv run nexpatch-app labels --docker-args) -t app:local .
```

## Deploy

1. A person reviews and merges the pull request into `main`; CI pushes
   `:sha-<commit>` and records its digest in the check run `image`.
2. A new app is added once to the installation's `site.toml`
   (`[[apps.app]]`, in a reviewed pull request): group `staff`, no public
   paths, only the needs it was granted. **An app's first deploy is staff only.**
3. A person asks the ops agent to deploy; every deploy and rollback needs
   their approval in the chat.

## Layout

| Path | What |
|---|---|
| `app.toml` | the contract: id, name, owner, title, template, port, needs |
| `app/main.py` | routes and start-up; `platform.setup(app)` adds `/_app/health/live`, `/_app/health/ready`, `/_app/metrics`, `/.well-known/nexpatch-app`, `/_kit/` |
| `app/templates/` | the pages; each extends the kit's `nexpatch/base.html` |
| `app/static/` | the app's own CSS and JavaScript, after the kit's |
| `migrations/` | the SQL migrations, `NNNN_what.sql` |
| `tests/` | pytest, with the kit's fixtures |
| `Dockerfile` | the image; labels from app.toml |
| `.github/workflows/` | `app.yml` (the kit's CI) and `release-please.yml` |
| `.githooks/pre-push` | refuses pushes to `main` and `develop`, and a broken contract |
