# Templates

```bash
nexpatch-app new offers --owner fabian --template jobs
```

`new` writes a whole repository from a release of
[NexPatch/app-template](https://github.com/NexPatch/app-template).

| Template | For | Kind, needs |
|---|---|---|
| `web` (the default) | internal tools, records, lists, dashboards | container, `database` |
| `jobs` | slow and multi-step work: files, pipelines | container, `database` and `volume` |
| `page` | forms, landing and info pages | static |

| Option | What |
|---|---|
| `--frontend` | adds a Vite + React front end to `web` or `jobs` |
| `--briefing` | makes a [briefing app](briefing.md) |
| `--title`, `--description` | the app's texts |
| `--into DIR` | the folder (default `app-<name>`, or `<name>` for `page`) |
| `--ref vX.Y.Z` | the app-template release (default: the newest) |
| `--source` | a local app-template folder or release tarball instead |

The older `--kind static` means `page`, `--kind container` means `web`.

The new app.toml has a fresh id, `tier = "internal"`, a `review_by` in 180 days
and an empty `[data]`. If you copy another app instead, give it a new id with
`nexpatch-app id`; `check` enforces it.

## Where the templates come from

The first one found:

1. `--source`
2. `$NEXPATCH_APP_TEMPLATES`, a folder or tarball
3. `/opt/nexpatch/app-template`, in the offline AgenticOS sandbox
4. the release from GitHub, checked against its `.sha256`; no token needed

## How a template is built

For people who change app-template. Its `template.toml` (format 1) names the
layers. `new` lays `base/`, then the template's folders, then the overlays; a
later file replaces an earlier one with the same path.

- `dot-x` becomes `.x`.
- `@@NAME@@`, `@@ID@@`, `@@OWNER@@`, `@@TITLE@@`, `@@DESCRIPTION@@`,
  `@@KIT_VERSION@@` and `@@TEMPLATE@@` are filled in.
- `new` always writes `app.toml` itself. A layer adds to it with `pages.toml`:
  - `[nav]` and `[[pages]]`: a later page replaces an earlier one with the same
    path.
  - `[agent]`, `[[views]]` and `[[provides]]`: each is taken whole from the last
    layer that names it; an empty one (`views = []`) removes it.
- The contract version is the one `template.toml` names, else 2.
