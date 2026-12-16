# Security

Report a vulnerability by mail to `info@nexpatch.ai` with the subject
"Security", never as a public issue.

This app runs on NexPatch's apps host behind apphost (NexPatch/infra plan 023):
as uid 10001 with a read-only root file system, no capabilities, on an
internal network without internet, behind the Keycloak sign-in. Who may open
it and which paths are public is set in the installation's `site.toml`, not
here.

**Secrets:** the app has none of its own in this repository. apphost gives it
its database address (with password) and its relay key (model, agents) as files under
`/run/apphost/`, generated on the host; they are never in git, an issue, a
test, a log line or the image. The app reads them only through
`app/platform.py` and never prints them.

**Who is signed in** comes only from the gate's headers
(`X-Auth-Request-User`, `-Email`, `-Groups`), which Traefik strips from what
the browser sends. Nothing else (a form field, a cookie, a query parameter)
says who someone is.
