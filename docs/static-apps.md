# Static apps and the send button

`nexpatch-app new <name> --owner <user> --template page` writes `app.toml`,
`index.html` and `fields.json`. The page's form carries `data-np-send` and
`data-app="<id>"`; `send.js`:

| Page | Sends with | Who confirms |
|---|---|---|
| AgenticOS page, `audience = "members"` | `agenticos.run("Senden", {app: "<id>", data: "<JSON>"})` (the page bridge AgenticOS puts into every page): the shared workflow **App-Ergebnis senden** finds the app by the page in its table **Apps**, checks `data` against `fields` and delivers to the registered recipient | the viewer, in AgenticOS' dialog |
| public page, `audience = "public"` (form with `data-audience="public"`, published with `form=`) | `agenticos.submit({app, data: "<JSON>"})` to **App-Ergebnis senden (öffentlich)** | the visitor, by pressing the button |
| neither can send (or AgenticOS refuses with `unavailable`), form with `data-form-url` | opens that Form trigger link with each value as a query parameter of the same name, plus `app` (our fork's `from_link`) | the visitor, on the form page |

Links are limited to 4000 characters. The workflow and the table are built
on the AgenticOS side. Static apps' sources live in `NexPatch/static-apps`, one
folder per app under `apps/`. `app.yml` checks every `*/app.toml` at the
root, or in the folders its input `folders` names (one id per app across
all of them), and bundles each page:

```yaml
jobs:
  app:
    uses: NexPatch/app-kit/.github/workflows/app.yml@v1
    with: {folders: apps}
    permissions: {contents: read, packages: write, checks: write}
```
