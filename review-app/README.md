# The GitHub App "NexPatch Review"

Grace, the read-only reviewer agent, posts her verdict on an app's pull
request as the check run **`grace / review`** on its head commit, with her
findings in the check's text (infra plan 030, A2, D207). An org ruleset on
`app-*` then requires that check. She posts through this GitHub App, not
through a repository's own `GITHUB_TOKEN`, so the check cannot come from the
pull request's own CI.

| | |
|---|---|
| Manifest | [manifest.json](manifest.json) |
| Permissions | checks: write; contents: read; pull requests: read; metadata: read |
| Events | none (no webhook) |
| Visibility | private to NexPatch (`public: false`) |
| Installed on | the repositories `app-*` (and `static-apps` when it exists) |
| Private key | the bridge's secrets, see NexPatch/apphost README |

## Create it (an owner of the NexPatch organization)

1. Open [create.html](create.html) from a local clone in the browser where you
   are signed in to GitHub, and press **Create the app on GitHub**. GitHub
   shows the app it will create from the manifest; confirm it.

## After creating

GitHub then opens this page with `?code=<code>` in the address bar.

1. The code works once, for one hour. Turn it into the app's credentials
   straight into a file, never into a chat or a terminal log:

   ```bash
   umask 077
   gh api -X POST /app-manifests/<code>/conversions > nexpatch-review.json
   jq -r .pem nexpatch-review.json > nexpatch-review.private-key.pem
   jq '{id, slug, client_id}' nexpatch-review.json   # not secret: the app id for the bridge
   ```

2. Put `nexpatch-review.private-key.pem` and the app id where the bridge
   reads them: the bridge's secrets, as NexPatch/apphost's README
   describes. Then delete both local files (`rm nexpatch-review.*`).

## Install it

On the app's page (Settings → Developer settings → GitHub Apps → NexPatch
Review → Install App), install it on **NexPatch** with **Only select
repositories**: every `app-*` repository. Add each new `app-*` repository
there too (the bridge does it once it holds the key).

The editable manifest page is
`https://github.com/organizations/NexPatch/settings/apps/nexpatch-review`.
Rotate the private key there (Generate a private key), replace it in the
bridge's secrets, then delete the old key.
