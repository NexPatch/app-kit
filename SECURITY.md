# Security

Report a vulnerability by mail to `info@nexpatch.ai` with the subject
"Security", never as a public issue.

This repository is **public**. It holds no secrets and must never hold one:
no token, password, key, internal address or customer data, in code, tests,
examples or the history. What it contains runs in every NexPatch app and in
every app's CI, so a change here is reviewed like a change to all of them:

- `nexpatch_app.platform` trusts the gate's `X-Auth-Request-*` headers, which
  only apphost's Traefik sets; it reads the database URL and the model key
  from files and never logs them.
- `app.yml` runs on our self-hosted build runners in the calling app's
  repository, with that repository's `GITHUB_TOKEN` (`packages: write`,
  `checks: write`). Third-party actions are pinned by commit.
- This repository's own CI runs on GitHub's runners, never on ours.
