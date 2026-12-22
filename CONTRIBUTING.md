# Contributing

The process (branches, pull requests, commits, releases, secrets) is the one
every NexPatch repository follows:
[NexPatch/infra docs/way-of-working](https://github.com/NexPatch/infra/tree/develop/docs/way-of-working).
Work branches start from `develop`; pull requests go into `develop`.

## Setup

```bash
git config core.hooksPath .githooks   # refuses pushes to main and develop
uv sync --extra web --extra crypto     # Python 3.12, the extras and the dev tools
```

Claude Code offers NexPatch's skills for coding agents when you open this
repository (`.claude/settings.json`): the plugins `nexpatch-development` and
`nexpatch-ui` from the marketplace `NexPatch/skills`, for example
`refactoring-ui` for the kit's CSS and `release-it` for the readiness checks.
That repository is private to NexPatch; without access, Claude Code can't
fetch it and you can ignore the prompt.

## Checks

What CI runs (`.github/workflows/checks.yml`):

```bash
uv run ruff check .
uv run ruff format --check .
shellcheck .githooks/pre-push tests/fixtures/app-template/base/dot-githooks/pre-push
uv run python scripts/gen_tokens.py --check   # the fallback tokens are current
uv run pytest                                 # database tests skipped without TEST_DATABASE_URL
uv build --wheel
```

`tests/test_skeleton.py` writes new apps with `nexpatch-app new` from the
fixture template tree `tests/fixtures/app-template/` and runs their
own tests and lint against this checkout of the kit.

## The brand tokens

The kit has no colour values (D213). The fallback `/_brand/tokens.css` is
generated: `brand/tokens.css.j2` and `brand/tokens-motion.css.j2` (the
motion tokens, infra plan 048) are copies of NexPatch/infra's
`ansible/roles/stack/templates/brand/`, `brand/brand.toml` holds
the `[brand]` values of NexPatch/brand-template's `brand.toml`: neutral,
never a company's brand, since the kit is public and in every client's apps
(infra plan 061, D445). To take a new template, with a fresh infra clone and a
brand-template clone at the release you want:

```bash
git -C ../brand-template checkout v0.1.0
uv run python scripts/gen_tokens.py --from ../infra ../brand-template
```

It copies the two templates and the values (with `[brand.motion]`), then writes
`src/nexpatch_app/brand/tokens.css`. Commit all of them in one pull request.

## Releases

release-please releases from `main` (`develop` → `main` with a merge commit
titled `chore: release develop to main`, then the release pull request). The
release workflow attaches the wheel and moves the major tag `v1` to the
release (README.md, "Versions").
