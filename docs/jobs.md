# Jobs

Use a job for work that takes longer than a page load. The kit brings the
queue (a table in the app's Postgres), the worker and the job's page; the app
only describes its kinds of job. The template `jobs` has all of this set up.

```python
from nexpatch_app import db, jobs, platform

KINDS = {"offer": jobs.Kind("Offer", (jobs.Step("draft", run=draft),), review=True)}
jobs.register(KINDS)


@asynccontextmanager
async def lifespan(_: FastAPI):
    with platform.connect() as conn:
        jobs.migrate(conn)  # before the app's own migrations
        db.migrate(conn, HERE.parent / "migrations")
    worker = jobs.Worker()
    worker.start()
    platform.add_check("jobs", platform.heartbeat_check(worker.last_beat, max_age=60))
    yield
    await worker.stop()
```

## Start, read and end jobs

| Call | What |
|---|---|
| `jobs.create(kind, input, created_by, conn=None)` | queue a job; returns its id |
| `jobs.get`, `jobs.files` | read a job and its files |
| `jobs.recent(kinds=None)` | the latest jobs, those that need a person first |
| `jobs.counts` | how many jobs are in each state |
| `jobs.typical(kind)` | how long the kind usually takes, `(low, high)` seconds; None with fewer than three runs |
| `jobs.approve(job_id, conn=None)` | approve a job that waits for review |
| `jobs.retry(job_id, created_by)` | start a failed job again; returns the new id, or None |
| `jobs.cancel(job_id)` | stop a job: `"cancelled"` when it was queued or paused by `jobs.Wait`, `"stopping"` when it runs (it ends before its next step), else None |
| `jobs.supersede(job_id, conn=None)` | end a job that failed or waits for review, because a new version was asked for; else False |

Pass `conn` to do it in the app's own transaction. With `create`, no worker can
then claim the job before the app's own row for it exists.

## Inside a step

| Write | What happens |
|---|---|
| `raise jobs.Failure("offer_too_long", detail)` | the job fails; its page shows that word in the person's language, `detail` goes to the log |
| `raise jobs.Wait(10, "render 2 of 3")` | the job frees its worker and runs this step again in 10 s; earlier steps are not repeated |
| `jobs.Step(..., agent=True)` | the app's lead agent does the step, and the agent window says so |
| `executor="remote"` with `render` | the render service draws the step, through `jobs.RemoteExecutor(render=fn)` and `fn(html, width, height, format) -> bytes` |

## The job's page

`{% extends "nexpatch/job.html" %}` and fill the blocks `job_head`, `result`
and `decision`. The page shows the state, the steps, the files and the log. It
reloads every 10 s while the job works, and offers *Start again*
(`POST /jobs/<id>/retry`) after a failure.

- The word `step_<name>` names a step.
- Pass `typical=jobs.typical(job.kind)` to show "This usually takes 2–4
  minutes".
- Pass `cancel_url`, a POST route that calls `jobs.cancel`, to show
  *Cancel job*.

A failed job keeps `error` (technical, for the log) apart from `failure` (the
word a person reads).

## Good to know

- `jobs.migrate` only adds what is missing, so an app that made the table
  `jobs` itself keeps it.
- The agent window's messages (`agent_ask`) use the same table but stay out of
  `recent`, `counts` and the app's state. `jobs.register` refuses the kit's names.
