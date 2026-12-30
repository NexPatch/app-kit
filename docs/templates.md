# Templates

```
nexpatch-app new <name> --owner <user> [--template page|web|jobs] [--frontend] [--briefing]
                 [--title T] [--description D] [--into DIR] [--source DIR_OR_TARBALL] [--ref vX.Y.Z]
```

`new` writes the whole repository (a fresh id, an `app.toml` of the contract
the release's `template.toml` names: contract 3 from app-template 1.1.0 on,
with `tier = "internal"`, `review_by` 180 days from today and an empty
`[data]`; contract 2 from a release that names none) from a release of
[NexPatch/app-template](https://github.com/NexPatch/app-template) (D248):

| Template | For | Kind, needs |
|---|---|---|
| `page` | forms, landing and info pages | static (an AgenticOS page, never apphost) |
| `web` (the default) | internal tools, records, lists, dashboards | container, `database` |
| `jobs` | slow and multi-step work: files, pipelines | container, `database` and `volume`; a job queue in Postgres and a worker |

`--frontend` adds a Vite + React front end to `web` or `jobs`; `--briefing`
makes a web briefing app ([Briefing apps](briefing.md)). `--kind static`
still means `--template page`, `--kind container` means `web`.

**Where the templates come from**, the first found: `--source` (an
app-template folder or a release tarball); `$NEXPATCH_APP_TEMPLATES` (the
same); `/opt/nexpatch/app-template` (the AgenticOS `appdev` sandbox, which is
offline); else the release `--ref` (default: the newest, from GitHub's
`releases/latest`) downloaded from
`https://github.com/NexPatch/app-template/releases/download/<ref>/app-template-<version>.tar.gz`
and checked against its `.sha256`, without a token.

app-template's `template.toml` (format 1) names each template's layers and
the overlays; `new` lays `base/`, then the template's folders, then the
overlays (in `template.toml`'s order), a later file replacing an earlier one
of the same path. A part `dot-x` becomes `.x`; `@@NAME@@`, `@@ID@@`,
`@@OWNER@@`, `@@TITLE@@`, `@@DESCRIPTION@@`, `@@KIT_VERSION@@` and
`@@TEMPLATE@@` are filled in. `app.toml` is always written by `new`, never
taken from a layer; a layer's or overlay's `pages.toml` (`[nav]` and
`[[pages]]`, plan 045) goes into it instead, a later page with the same path
replacing an earlier one. The agent's face of a template (plan 049: `[agent]`,
`[[views]]` and `[[provides]]` with `effect`, `job` and `view`) is in
`pages.toml` too; each is taken whole from the last layer that names it, and
an empty one (`views = []`) removes it. An agent works the same way in its sandbox and hands the
folder to the app bridge (app-template's AGENTS.md); a copy of another app
must get a new `id` with `nexpatch-app id`, which `check` enforces.
