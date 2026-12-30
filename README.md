# app-kit

Everything a NexPatch app shares: the contract it follows, the Python package
`nexpatch-app`, the page design and one CI workflow. An app is either a
container that apphost runs or a static AgenticOS page.

## Start an app

```bash
uvx --from git+https://github.com/NexPatch/app-kit@v1 nexpatch-app new offers --owner fabian
cd app-offers && git init
uv run nexpatch-app check
```

| Template | For |
|---|---|
| `web` (default) | internal tools, records, dashboards |
| `jobs` | slow or multi-step work, with a queue and a worker |
| `page` | static forms and landing pages |

Choose one with `--template`; more in [Templates](docs/templates.md).

## How it works

- The app **declares** what it is in `app.toml`.
- A person **grants** what it may do in the installation's `site.toml`.
- `nexpatch-app check` tests the app against the contract, locally and in CI.

The rules are in [the contract](contract/CONTRACT.md) and
[the UX standard](contract/UX.md).

## Guides

| I want to | Read |
|---|---|
| add pages and navigation | [Pages](docs/pages.md) |
| use the company look | [Design](docs/design.md) |
| offer tools, add health checks, encrypt files | [Platform](docs/platform.md) |
| run slow work | [Jobs](docs/jobs.md) |
| limit who may do what | [Roles](docs/roles.md) |
| work with agents | [Agent](docs/agent.md) |
| build a static page | [Static apps](docs/static-apps.md) |
| build a briefing app | [Briefing apps](docs/briefing.md) |
| understand the checks and the image | [CI](docs/ci.md) |
| move an app to a newer contract | [Migrate](contract/CONTRACT.md#migrate) |

## Versions

Apps pin an exact package version. Their CI uses `@v1`, which moves to a new
release once the canary passes. See the [changelog](CHANGELOG.md).

This repository is public, so nothing internal goes in. To work on the kit
itself: [CONTRIBUTING.md](CONTRIBUTING.md).
