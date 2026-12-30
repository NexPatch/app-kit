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
release ([Versions and the canary](#versions-and-the-canary)).

### Versions and the canary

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

A breaking change to the contract, the check names or the labels is `v2`, a new major tag, never a move of `v1`.
Apps pin the package itself to an exact version (the wheel URL and `uv.lock`)
and move it in a pull request.

## Where things are

| Path | What |
|---|---|
| `contract/CONTRACT.md`, `contract/app.schema.json` | the contract (v3, v2, v1): the whole document with its changelog, and the app.toml schema |
| `src/nexpatch_app/` | the package; `kit/` the kit's files, `brand/` the generated fallback brand, `templates/nexpatch/` the base layout |
| `tests/fixtures/app-template/` | a small tree in app-template's layout (`template.toml` format 1) the tests build apps from |
| `brand/`, `scripts/gen_tokens.py` | the sources of the fallback tokens and their generator |
| `.github/workflows/app.yml` | the apps' one CI entry point |
| `.github/workflows/canary.yml` | the canary before `v1` moves (D254) |
| `review-app/` | the GitHub App "NexPatch Review" |
| `docs/` | the guides for people who build an app |
| `tests/` | pytest |
