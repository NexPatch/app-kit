# Roles

An app that lets not everybody do everything declares its roles in app.toml;
who has them is granted in site.toml. Optional; the rules are in
[CONTRACT.md, "Roles"](../contract/CONTRACT.md#roles).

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

| In the package | What |
|---|---|
| `platform.require_role("approver")` | a FastAPI dependency returning the `User`: 401 without sign-in, 403 without the role; in `log` mode it logs and lets through |
| `platform.may(user, "approver")` | show or hide a button; every template has it: `{% if may(user, "approver") %}`. True in `log` mode. It protects nothing: the route needs `require_role` |
| `platform.may(call, "maker")` | the same for a `ToolCall`, to tell an agent less: true with the role, while agents are on `log`, and for another app (its grant is the tool; never for a `people_only` role) |
| `platform.need_role(call, "maker")` | in a tool, for a part that needs more than calling it: `ToolError` 403, or only a log line in `log` mode |
| `platform.role_info("approver")` | `RoleInfo(id, title, description, groups)` for a sentence on a page: the texts in the installation's language, the groups that have the role, also through one that includes it; every template has it |
| `platform.roles_of(user)` | the person's roles, includes expanded; the truth in both modes |
| `ToolCall.roles` | the calling agent's roles. The kit has already refused a tool none of them names |

```python
@app.post("/posts/{id}/approve")
def approve(id: int, user: platform.User = Depends(platform.require_role("approver"))): ...
```

**The kit's own parts**: say who may use the agent window with `[agent] role =
"maker"`; without it nobody gets the window in an app with roles. Cancel, Start
again and Dismiss on the job page are for a role that names `job_cancel`; the
app's own routes behind the first two still need `require_role`.

**Hooks that know who looks**: `@platform.state`, `@platform.state_extra` and
`@platform.job_result` may take a parameter `viewer` (a `ToolCall`, a `User`
or None) and leave out what `platform.may(viewer, "maker")` does not allow. A
`job_result` hook without it is not called for an agent that may not start
such jobs: its `job_status` has no `result`.

```python
@platform.job_result
def job_result(job, viewer) -> dict:
    if job.state != "done" and not platform.may(viewer, "maker"):
        return {}
    ...
```

A misspelt role is an error where the route is declared. The Dockerfile takes
`APP_ROLES` in both `ARG` lines and sets the label
`ai.nexpatch.app.roles="$APP_ROLES"`. Without `NEXPATCH_ACCESS` nobody has a
role, so a **local run** sets it:

```bash
NEXPATCH_ACCESS='{"people":"enforce","agents":"enforce","access":[{"role":"approver","groups":["staff"]}]}'
```

`nexpatch-app check --live` with the same variable set also checks that an
agent without a role is refused every tool.

In tests, the fixture `access` gives every role a group of its own:
`access.person("approver")` and `access.person()` are the headers of a person
with and without the role, `access.agent("maker")` those of an agent's tool
call, `access.set(people="log")` changes the mode.
