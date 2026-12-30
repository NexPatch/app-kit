# Roles

Use roles when not everybody may do everything. The app declares them in
app.toml; site.toml grants them to groups and agents. The rules are in the
contract, [Roles](../contract/CONTRACT.md#roles).

```toml
[[role]]
id = "maker"
title = { de = "Macht Beiträge", en = "Makes posts" }
description = { de = "Erstellt und ändert Beiträge", en = "Creates and changes posts" }
tools = ["make_post", "job_cancel"]   # every [[provides]] tool is named by a role

[[role]]
id = "approver"
title = { de = "Gibt frei", en = "Approves" }
description = { de = "Gibt Beiträge frei", en = "Approves posts" }
includes = ["maker"]
people_only = true                    # no agent ever gets it
```

```python
@app.post("/posts/{id}/approve")
def approve(id: int, user: platform.User = Depends(platform.require_role("approver"))): ...
```

A misspelt role is an error where the route is declared. The Dockerfile takes
`APP_ROLES` in both `ARG` lines and sets the label
`ai.nexpatch.app.roles="$APP_ROLES"`.

## Check a role

| Call | Use it to |
|---|---|
| `platform.require_role("approver")` | protect a route: 401 without sign-in, 403 without the role; returns the `User` |
| `platform.may(user, "approver")` | show or hide a button, also in templates: `{% if may(user, "approver") %}`. **It protects nothing** |
| `platform.need_role(call, "maker")` | protect a part of a tool: `ToolError` 403 |
| `platform.may(call, "maker")` | tell an agent less. True for another app, except for a `people_only` role |
| `platform.role_info("approver")` | name a role on a page: `RoleInfo(id, title, description, groups)`, also in templates |
| `platform.roles_of(user)` | get a person's roles, with the included ones |
| `ToolCall.roles` | get the calling agent's roles. The kit has already refused a tool none of them names |

The installation can set people or agents to `log` instead of `enforce`. Then
`require_role` and `need_role` only log, and `may` is true; `roles_of` still
tells the truth.

## The kit's own parts

- **The agent window** opens only for the role in `[agent] role = "maker"`.
  Without that key nobody gets it in an app with roles.
- **Cancel, Start again and Dismiss** on the job page need a role that names
  `job_cancel`. Your own routes behind the first two still need `require_role`.

## Show each person only their part

`@platform.state`, `@platform.state_extra` and `@platform.job_result` may take
a parameter `viewer` (a `ToolCall`, a `User` or None):

```python
@platform.job_result
def job_result(job, viewer) -> dict:
    if job.state != "done" and not platform.may(viewer, "maker"):
        return {}
    ...
```

Without `viewer`, `job_result` is not called for an agent that may not start
such jobs, and its `job_status` has no `result`.

## Run and test it locally

Without `NEXPATCH_ACCESS` nobody has a role, so set it:

```bash
NEXPATCH_ACCESS='{"people":"enforce","agents":"enforce","access":[{"role":"approver","groups":["staff"]}]}'
```

With the same variable set, `nexpatch-app check --live` also checks that an
agent without a role is refused every tool.

In tests, use the fixture `access`:

| Call | Gives |
|---|---|
| `access.person("approver")`, `access.person()` | the headers of a person with and without the role |
| `access.agent("maker")` | the headers of an agent's tool call |
| `access.set(people="log")` | another mode |
