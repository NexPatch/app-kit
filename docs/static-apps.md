# Static apps

A static app is one AgenticOS page with a form and a send button. apphost never
runs it.

```bash
nexpatch-app new <name> --owner <user> --template page
```

This writes `app.toml`, `index.html` and `fields.json`. The form carries
`data-np-send` and `data-app="<id>"`; the kit's `send.js` does the rest.

## Where the button sends

| Page | Sends through | Who confirms |
|---|---|---|
| for members: `audience = "members"` | `agenticos.run` to the workflow **App-Ergebnis senden** | the viewer, in AgenticOS' dialog |
| public: `audience = "public"`, the form with `data-audience="public"`, published with `form=` | `agenticos.submit` to **App-Ergebnis senden (öffentlich)** | the visitor, by pressing the button |
| neither works, and the form has `data-form-url` | opens that form's link, with `app` and each value as a query parameter | the visitor, on the form page |

The workflow finds the app in its table **Apps**, checks the data against
`fields.json` and delivers it to the registered recipient. A link can hold
4000 characters.

## Where they live

Our static apps are in `NexPatch/static-apps`, one folder per app under
`apps/`. `app.yml` checks and bundles every folder with an `app.toml`; name the
parent folder in `folders`:

```yaml
jobs:
  app:
    uses: NexPatch/app-kit/.github/workflows/app.yml@v1
    with: {folders: apps}
    permissions: {contents: read, packages: write, checks: write}
```

Each app needs its own id. For the page's colours and logo see
[Design](design.md#static-pages).
