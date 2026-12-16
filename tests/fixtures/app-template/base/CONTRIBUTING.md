# Contributing

The process (branches, pull requests, commits, releases, secrets) is the one
every NexPatch repository follows:
[NexPatch/infra docs/way-of-working](https://github.com/NexPatch/infra/tree/develop/docs/way-of-working),
with one difference: **here `main` is the integration branch.** Work branches
start from `main` and pull requests go into `main`; the pull requests the app
bridge opens for an agent do too. release-please releases from `main`.

## Setup

```bash
git config core.hooksPath .githooks   # refuses pushes to main and develop
uv sync                               # Python 3.12, the kit, the app's packages and the dev tools
```

## Checks

What CI runs (the kit's `app.yml`, job `checks`):

```bash
uv run nexpatch-app check                         # app.toml follows the contract
uv run ruff check .
uv run ruff format --check .
shellcheck .githooks/pre-push
uv run pytest                                     # database tests skipped without TEST_DATABASE_URL
docker build $(uv run nexpatch-app labels --docker-args) -t app:local .
```

The database tests run against a throwaway Postgres:

```bash
docker run -d --rm --name app-pg -e POSTGRES_HOST_AUTH_METHOD=trust -p 127.0.0.1:5432:5432 postgres:17-alpine
TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/postgres uv run pytest
docker rm -f app-pg
```

## A newer kit

The kit is pinned in `pyproject.toml` (the wheel of a release) and `uv.lock`.
To move to a newer release, change the version in the URL in `pyproject.toml`,
then `uv lock`, and open a pull request. The CI workflow follows `app.yml@v1`
by itself.

## What a review looks at here

The pull request is the step that lets code into an image (D164): a person
reads every change before merging, agent-written or not. In particular:

- no new package (`pyproject.toml`, `uv.lock`): an app uses the fixed stack;
- no outside address in the code or the pages (no CDN, no fonts, no API but
  the model and the agents through the relay, `LLM_BASE_URL` and `AGENTS_URL`);
- SQL only with parameters (`%s`), never with values pasted into the string;
- no `|safe` on anything a person typed;
- nobody's identity from anything but `platform.current_user`;
- `app.toml`: `id` and `owner` unchanged unless that is the point;
  `needs` asks only for what the app uses; a need is granted in `site.toml`,
  in a reviewed pull request of its own;
- tests for what changed.
