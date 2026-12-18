"""Jobs: work that takes longer than a page load (infra plans 036 and 042, D248, D288).

The kit's one job queue, so no app carries its own copy. An app describes
its kinds of job and registers them; a route starts a job; the worker
(started in the app's lifespan) runs its steps and writes the files into
``job.folder`` (``platform.data_dir() / "jobs" / <id>``). Needs psycopg (the
app's, ``needs = ["database", "volume"]``).

| Call | What |
|---|---|
| ``migrate(conn)`` | the table ``jobs`` (before the app's own migrations, which may refer to it) |
| ``register(KINDS)`` | the app's kinds: ``{"post": Kind("Post", (Step("direct", run=fn),), review=True)}`` |
| ``create(kind, input, created_by)`` | queue a job; its id |
| ``retry(job_id, created_by)`` | a failed job again, same kind and input; the new id, or None |
| ``get(id)``, ``recent()``, ``files(job)``, ``approve(id)``, ``counts()`` | read and approve; ``recent`` lists the ones that need a person first |
| ``cancel(id)`` | a person stops a job: "cancelled" at once when queued, "stopping" when running (it ends ``cancelled`` before its next step, its result not offered), None otherwise |
| ``cancel_requested(id)`` | for a long step that can stop in between |
| ``typical(kind)`` | how long the kind usually runs, ``(low, high)`` seconds from its last runs, or None: the job page's time range |
| ``Worker(executors=None, kinds=None)`` | ``start()`` and ``await stop()`` in the lifespan; ``last_beat`` for the ready check |
| ``Step``, ``Kind``, ``StepResult``, ``RenderRequest`` | what a kind is made of (``steps.py``) |
| ``Failure(word, detail)`` | raised in a step: the job fails with ``word`` (a key of the app's or the kit's words) on its page, ``detail`` in the log |
| ``LocalExecutor``, ``RemoteExecutor(render=fn)`` | where a step runs (``executors.py``) |
| ``Step(..., agent=True)`` | the app's lead agent does the step: the agent panel shows it under "now" (infra plan 051, ``nexpatch_app.panel``) |

The kit has kinds of its own (``agent_ask``, the agent panel's questions):
they share the table, stay out of ``recent``, ``counts`` and the app's state,
and the worker runs them in a loop of their own.

The page: ``{% extends "nexpatch/job.html" %}`` (state, steps, failure in
words with *Start again*, files, log; blocks ``result`` and ``decision``).
Pass ``typical=jobs.typical(job.kind)`` for the time range and
``cancel_url`` for *Cancel* (a POST route calling ``jobs.cancel``); without
them the page shows neither.

    from nexpatch_app import jobs

    jobs.register(KINDS)
    with platform.connect() as conn:
        jobs.migrate(conn)
        db.migrate(conn, HERE.parent / "migrations")
    worker = jobs.Worker()
    worker.start()
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from nexpatch_app.jobs import queue
from nexpatch_app.jobs.executors import Executor, KitExecutor, LocalExecutor, RemoteExecutor
from nexpatch_app.jobs.queue import (
    Job,
    approve,
    cancel,
    cancel_requested,
    counts,
    files,
    get,
    recent,
    typical,
)
from nexpatch_app.jobs.steps import Failure, Kind, RenderRequest, Step, StepResult
from nexpatch_app.jobs.worker import Worker

if TYPE_CHECKING:
    import psycopg

__all__ = [
    "Executor",
    "Failure",
    "Job",
    "Kind",
    "KitExecutor",
    "LocalExecutor",
    "RemoteExecutor",
    "RenderRequest",
    "Step",
    "StepResult",
    "Worker",
    "approve",
    "cancel",
    "cancel_requested",
    "counts",
    "create",
    "files",
    "get",
    "kinds",
    "migrate",
    "recent",
    "register",
    "retry",
    "typical",
]

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
_KINDS: dict[str, Kind] = {}
# The kit's own kinds (queue.KIT_KINDS), registered by the part that runs them.
_KIT_KINDS: dict[str, Kind] = {}


def migrate(conn: psycopg.Connection) -> list[str]:
    """Apply the queue's migrations (names ``NNNN_jobs_*.sql``) through the
    kit's ``db.migrate``: recorded in the app's ``schema_migrations`` next to
    its own, under the same advisory lock. Also fits an app that made the
    table itself (every statement only adds what is missing)."""
    from nexpatch_app import db

    return db.migrate(conn, MIGRATIONS_DIR)


def register(kinds: Mapping[str, Kind]) -> None:
    """Make ``kinds`` the app's kinds of job (replaces any registered before).
    The kit's own names (``agent_ask``) are refused."""
    taken = sorted(set(kinds) & set(queue.KIT_KINDS))
    if taken:
        raise ValueError(f"the kinds {taken} are the kit's own; name yours differently")
    _KINDS.clear()
    _KINDS.update(kinds)


def kinds() -> Mapping[str, Kind]:
    """The app's registered kinds of job."""
    return _KINDS


def register_kit(name: str, kind: Kind) -> None:
    """One of the kit's own kinds (``queue.KIT_KINDS``), for the worker."""
    if name not in queue.KIT_KINDS:
        raise ValueError(f"{name!r} is not one of the kit's kinds {queue.KIT_KINDS}")
    _KIT_KINDS[name] = kind


def kit_kinds() -> Mapping[str, Kind]:
    """The kit's own kinds registered in this app (none without the agent panel)."""
    return _KIT_KINDS


def create(kind: str, input: dict, created_by: str) -> UUID:
    """Queue a job of ``kind`` (a registered kind); return its id."""
    if kind not in _KINDS:
        raise ValueError(f"unknown kind of job {kind!r}")
    return queue.insert(kind, input, [s.name for s in _KINDS[kind].steps], created_by)


def retry(job_id: UUID, created_by: str) -> UUID | None:
    """A failed job again: a new job of the same kind and input, queued now.
    None when there is no such job, it did not fail, or it is the kit's own."""
    job = queue.get(job_id)
    if job is None or job.state != "failed" or job.kind in queue.KIT_KINDS:
        return None
    kind = _KINDS.get(job.kind)
    names = [s.name for s in kind.steps] if kind else [s["name"] for s in job.steps]
    return queue.insert(job.kind, job.input, names, created_by)
