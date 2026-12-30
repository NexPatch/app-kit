# Jobs

`nexpatch_app.jobs` is the job queue of every app with work that takes
longer than a page load (template `jobs`): the table `jobs` in the app's
Postgres, a worker in the app's lifespan, local and remote executors, and the
page `nexpatch/job.html`. An app keeps only its kinds of job.

```python
from nexpatch_app import db, jobs, platform

KINDS = {"offer": jobs.Kind("Offer", (jobs.Step("draft", run=draft),), review=True)}
jobs.register(KINDS)


@asynccontextmanager
async def lifespan(_: FastAPI):
    with platform.connect() as conn:
        jobs.migrate(conn)  # the table jobs, before the app's own migrations
        db.migrate(conn, HERE.parent / "migrations")
    worker = jobs.Worker()
    worker.start()
    platform.add_check("jobs", platform.heartbeat_check(worker.last_beat, max_age=60))
    yield
    await worker.stop()
```

| Call | What |
|---|---|
| `jobs.create(kind, input, created_by, conn=None)` | queue a job; its id. Give `conn` to write the app's own row for the job in the same transaction: no worker claims the job before the row is there |
| `jobs.retry(job_id, created_by)` | a failed job again (same kind and input); the new id, or None |
| `jobs.get`, `recent(kinds=None)`, `files`, `approve(job_id, conn=None)`, `counts` | read and approve; `recent` lists the jobs that need a person first (`kinds`: only those, filtered in the database); `approve` with `conn` inside the app's own transaction |
| `jobs.cancel(job_id)` | a person stops a job: `"cancelled"` at once when queued or parked by `jobs.Wait`; `"stopping"` when running (it ends `cancelled` before its next step, and its result is not offered for review); None otherwise |
| `jobs.supersede(job_id, conn=None)` | a person asked for a new version: a job waiting for review, or failed, ends `cancelled` and no longer waits for anyone (with `conn` inside the transaction that starts the new one); False otherwise |
| `jobs.typical(kind)` | how long the kind usually runs, `(low, high)` seconds from its last runs; None with fewer than three |
| `raise jobs.Failure("offer_too_long", detail)` | in a step: the job's page says the word in the person's language; `detail` goes to the log |
| `raise jobs.Wait(10, "render 2 of 3")` | in a step that waits for something outside the app (a render): the job stays running but gives its worker back, and the same step runs again in 10 s; the steps before it are not run again |
| `jobs.RemoteExecutor(render=fn)` | a step with `executor="remote"` and `render` is drawn by the platform's render service through `fn(html, width, height, format) -> bytes` |

A failed job keeps `error` (technical, in the log) apart from `failure` (the
word a person reads; none: the kit's general text). The page: `{% extends
"nexpatch/job.html" %}` with the blocks `job_head`, `result` and `decision`; it
shows the state in words, "Step 2 of 3" while it works (reloading every 10 s
only then), the failure with *Start again* (`POST /jobs/<id>/retry`), the steps
(an app's word `step_<name>` if it has one), the files and the log. While it
works it also names the step that runs now ("Now: Check the offer."). Two
things the app passes when it offers them (UX rule F2): `typical=jobs.typical(job.kind)`
("This usually takes 2–4 minutes", the `|span` filter) and `cancel_url` (a
POST route calling `jobs.cancel`: the secondary button *Cancel job*). An app
that made the table itself (the template's `0001_tables.sql`) keeps it:
`jobs.migrate` only adds what is missing, and `0002_jobs_cancel.sql` adds the
state `cancelled`; `0003_jobs_agent_messages.sql` adds the agent panel's
thread and `0005_jobs_agent_conversations.sql` the agent window's
conversations (plan 057). `jobs.Step(..., agent=True)` marks a step the app's lead agent does
(the agent panel's "now"). The kit's own kinds (`agent_ask`) share the table
but stay out of `recent`, `counts` and the state, and a worker runs them in a
loop of their own; `jobs.register` refuses their names.
