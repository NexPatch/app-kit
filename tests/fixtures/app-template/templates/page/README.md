# @@NAME@@

**@@TITLE@@**: @@DESCRIPTION@@

A **static** NexPatch app (contract v2, `kind = "static"`, `template = "page"`; infra plan 030,
part C): one page with a send button, no container. Owner `@@OWNER@@`, id
`@@ID@@`.

| File | What |
|---|---|
| `app.toml` | the contract: id, owner, audience, recipient, fields |
| `index.html` | the page; it links the kit's files under `/_kit/` |
| `fields.json` | the JSON Schema of what the send button delivers |

```bash
nexpatch-app check .                 # the contract, fields.json, the page
nexpatch-app bundle . -o page.html   # one HTML file for an AgenticOS page
```

The send button (`/_kit/send.js`) calls `AO.run("Senden", {app, data})` on an
AgenticOS page for members, and opens the app's Form trigger link with the
values as prefilled fields on a public page (`data-form-url`). The recipient
comes from the send workflow's registry, never from the page.
