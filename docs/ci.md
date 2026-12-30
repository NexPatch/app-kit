# CI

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
| `pages` (check run) | container apps, pull requests and runs by hand, inside `app / checks` | **report only, never red.** The built image runs as apphost runs it, signed in through the gate's headers; Playwright takes a desktop (1440 px) and a phone (390 px) picture, dark, of every `[[pages]]` path without a `{parameter}` (else `/`). The pictures are the workflow artifact **`pages`** (14 days); the check run's table lists each page and what to look at: not one `<h1>`, wider than the phone, a page that uses less than half the frame's width on a 1920 px screen (plan 051, D370: from the left-most to the right-most thing it draws; not a `form` or an empty state), a frame (`<iframe>`) inside the page, console errors, failed requests. `neutral` when there is something to look at. The reviewer looks at the pictures against [UX.md](../contract/UX.md) (D292); the log says only how many pages, so a private app's pages stay in its artifact |

The image is one plain manifest (`provenance: false`), so apphost resolves
and pulls it by digest. Static apps get `app / checks` only (their `image` job
skips).

**release-please stays a workflow of its own** in each app
(`release-please.yml`, written by `nexpatch-app new`): it needs
`contents: write` and `pull-requests: write`, which the one entry point must
not have. When it releases, its job `release-image` calls `app.yml@v1` with `release: v1.2.3`, which
adds `:1.2.3` on the digest of that commit's `sha-` image. The pull-request
title check moved into `app / checks`; after editing a title, re-run the job.

## Where the contract is enforced

No single place has to hold (plan 030, B4):

| Where | What it refuses |
|---|---|
| `nexpatch-app check` (locally, pre-push hook, sandbox, CI; `--live` against a running app) | an app.toml that breaks the schema; missing files; a Dockerfile without the labels; with `--site`, an id or owner that differs from `[[apps.app]]` or an id another app has |
| Org ruleset on `app-*` | a merge without `app / checks`, `grace / review` and a person's approval |
| apphost `deploy_app` | an image without the contract labels, a digest not from the `image` check run, an app not in `[[apps.app]]`, an id that differs from the listed one |
| site-nexpatch CI | an `[[apps.app]]` without a repository, or whose app.toml has another id or owner (`nexpatch-app check --site`) |
| Nightly drift check in infra | an `app-*` repository not on `app.yml@v1`, an owner who has left, a listed app never deployed |
