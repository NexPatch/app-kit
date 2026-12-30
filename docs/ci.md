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
| `app / checks` | pull requests, pushes to main | the app is correct ([below](#app--checks)) |
| `pages` | container apps, pull requests and runs by hand | pictures of the pages; **never red** ([below](#pages)) |
| `app / image` | pushes to main, releases | builds and pushes the image ([below](#the-image)) |
| `image` | with `app / image` | says which image was built |

## app / checks

- **All apps:** the pull request title is a Conventional Commit. After editing a
  title, re-run the job.
- **Container apps:** `nexpatch-app check`, ruff, shellcheck, pytest with a
  throwaway Postgres, and an image build without a push.
- **Static apps:** `nexpatch-app check` (the contract, `fields.json`, nothing
  loaded from elsewhere, `data-app` is the app's id), and each page bundles.

## pages

The built image runs as apphost runs it, with a signed-in person. Playwright
takes a dark picture of every `[[pages]]` path without a `{parameter}`, on a
desktop (1440 px) and a phone (390 px). The pictures are in the workflow
artifact `pages` for 14 days.

The check is `neutral` when a page has something to look at:

- not exactly one `<h1>`
- wider than the phone
- less than half of a 1920 px screen used (not for a `form` or an empty state)
- an `<iframe>`
- console errors or failed requests

The reviewer compares the pictures with [UX.md](../contract/UX.md).

## The image

- The tag is `ghcr.io/nexpatch/<repository>:sha-<full commit>`, never `latest`.
- A tag already built from the same commit is reused; one built from another
  commit fails the job.
- The check run `image` holds `{"image", "digest", "revision"}`, plus
  `"release"` for a release.
- It is one plain manifest (`provenance: false`), so apphost can pull it by
  digest.

Static apps have no image.

## Releases

Releases have their own workflow, `release-please.yml`, written by
`nexpatch-app new`, because it needs write permissions that `app.yml` must not
have. On a release it calls `app.yml@v1` with `release: v1.2.3`, which adds the
tag `:1.2.3` to the image of that commit.

## Where the contract is enforced

| Where | What it refuses |
|---|---|
| `nexpatch-app check` (locally, pre-push hook, sandbox, CI) | a broken app.toml, missing files, a Dockerfile without the labels; with `--site`, an id or owner that differs from site.toml, or an id another app has |
| Org ruleset on `app-*` | a merge without `app / checks`, `grace / review` and a person's approval |
| apphost `deploy_app` | an image without the labels, a digest not from the `image` check run, an app not in site.toml or with another id |
| site-nexpatch CI | an `[[apps.app]]` without a repository, or whose app.toml has another id or owner |
| Nightly drift check in infra | a repository not on `app.yml@v1`, an owner who has left, a listed app never deployed |
