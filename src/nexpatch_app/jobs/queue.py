"""The job queue: the table ``jobs`` in the app's own Postgres.

A worker claims the oldest queued job with ``FOR UPDATE SKIP LOCKED``: two
workers (or the two copies of the app apphost runs during a deploy) never
take the same job, and neither waits for the other. No Redis: at an app's
size Postgres is enough, and it is already there.

A step that waits for something outside the app raises ``jobs.Wait``: the
job stays ``running`` but is *parked* (``wake_at``) and gives its worker
back; at ``wake_at`` a worker claims it again and goes on at that step. A
parked job has no worker, so the heartbeat never takes it for cut off.

The kit's own kinds (``KIT_KINDS``: the agent panel's questions, infra plan
051) share the table but stay out of what an app lists and counts
(``recent``, ``counts``, ``attention``, ``running``); a worker claims them in
a loop of their own, so a question never waits behind a long job.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from nexpatch_app import platform

STATES = ("queued", "running", "needs_review", "done", "failed", "cancelled")
# How many finished runs of a kind ``typical`` reads, and how many it needs.
TYPICAL_RUNS = 20
TYPICAL_MIN_RUNS = 3
STALE_SECONDS = 120
LOG_LINE_MAX = 1000
# The word a person reads for a job the app's restart cut off.
CUT_OFF = "job_cut_off"
# The kit's own kinds of job: never an app's, never in its lists or counts.
KIT_KINDS = ("agent_ask",)


@dataclass
class Job:
    id: UUID
    kind: str
    state: str
    input: dict
    steps: list[dict]
    log: str
    created_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    beat_at: datetime | None
    error: str | None
    failure: str | None = None
    cancel_requested_at: datetime | None = None
    wake_at: datetime | None = None
    dismissed_at: datetime | None = None
    dismissed_by: str | None = None

    @classmethod
    def from_row(cls, row: dict) -> Job:
        """A job from a row; columns an app added to ``jobs`` are left out."""
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in row.items() if k in known})

    @property
    def folder(self) -> Path:
        """Where the job's files go: on the volume, so they outlive a restart."""
        return platform.data_dir() / "jobs" / str(self.id)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _one(sql: str, params: tuple = ()) -> Job | None:
    with platform.connect() as conn:
        row = conn.cursor(row_factory=dict_row).execute(sql, params).fetchone()
    return Job.from_row(row) if row else None


def insert(kind: str, input: dict, step_names: list[str], created_by: str, conn=None) -> UUID:
    """Queue a job; ``conn``: within that connection's transaction (the job
    is claimed only once it commits), else in its own."""
    steps = [{"name": n, "state": "queued", "started": None, "finished": None} for n in step_names]
    sql = "INSERT INTO jobs (kind, input, steps, created_by) VALUES (%s, %s, %s, %s) RETURNING id"
    params = (kind, Jsonb(input), Jsonb(steps), created_by)
    if conn is not None:
        return conn.execute(sql, params).fetchone()[0]
    with platform.connect() as own:
        return own.execute(sql, params).fetchone()[0]


def claim(kit: bool = False) -> Job | None:
    """Take the oldest queued job, or a parked one whose time has come, and
    mark it running (None if there is none): one of the app's kinds, or with
    ``kit=True`` one of the kit's own. A parked job keeps its first start."""
    return _one(
        "UPDATE jobs SET state = 'running', started_at = coalesce(started_at, now()),"
        " beat_at = now(), wake_at = NULL"
        " WHERE id = (SELECT id FROM jobs"
        "             WHERE (state = 'queued' OR (state = 'running' AND wake_at <= now()))"
        "             AND (kind = ANY(%s)) = %s ORDER BY coalesce(wake_at, created_at)"
        "             FOR UPDATE SKIP LOCKED LIMIT 1)"
        " RETURNING *",
        (list(KIT_KINDS), kit),
    )


def progress(job_id: UUID, steps: list[dict], line: str) -> None:
    """Save the steps' states and add a line to the job's log."""
    line = f"{now()} {line[:LOG_LINE_MAX]}\n"
    with platform.connect() as conn:
        conn.execute(
            "UPDATE jobs SET steps = %s, log = log || %s, beat_at = now() WHERE id = %s",
            (Jsonb(steps), line, job_id),
        )


def park(job_id: UUID, steps: list[dict], seconds: float, line: str | None) -> None:
    """A step waits (``jobs.Wait``): the job stays running, without a worker,
    until ``seconds`` from now; ``line``, if any, goes to its log."""
    log_line = f"{now()} {line[:LOG_LINE_MAX]}\n" if line else ""
    with platform.connect() as conn:
        conn.execute(
            "UPDATE jobs SET steps = %s, log = log || %s, beat_at = now(),"
            " wake_at = now() + make_interval(secs => %s) WHERE id = %s",
            (Jsonb(steps), log_line, seconds, job_id),
        )


def finish(job_id: UUID, state: str, error: str | None, failure: str | None = None) -> None:
    """End a job: ``error`` for the log, ``failure`` the word a person reads."""
    with platform.connect() as conn:
        conn.execute(
            "UPDATE jobs SET state = %s, error = %s, failure = %s, finished_at = now()"
            " WHERE id = %s",
            (state, error, failure, job_id),
        )


def beat(job_ids: list[UUID]) -> None:
    """The running jobs' worker is alive; and fail the ones whose worker is gone."""
    with platform.connect() as conn:
        if job_ids:
            conn.execute("UPDATE jobs SET beat_at = now() WHERE id = ANY(%s)", (job_ids,))
        conn.execute(
            "UPDATE jobs SET state = 'failed', finished_at = now(), failure = %s,"
            " error = 'cut off: the app restarted while it ran'"
            " WHERE state = 'running' AND wake_at IS NULL"
            " AND beat_at < now() - make_interval(secs => %s)",
            (CUT_OFF, STALE_SECONDS),
        )


def cancel(job_id: UUID) -> str | None:
    """A person cancels a job: a queued or parked one is ``cancelled`` at once
    (returns "cancelled"); a running one stops before its next step, and what
    it made is not offered for review (returns "stopping"). None: the job is
    neither. (Every expression of the SET reads the row as it was.)"""
    with platform.connect() as conn:
        row = conn.execute(
            "UPDATE jobs SET cancel_requested_at = now(),"
            " state = CASE WHEN state = 'queued' OR wake_at IS NOT NULL"
            "         THEN 'cancelled' ELSE state END,"
            " finished_at = CASE WHEN state = 'queued' OR wake_at IS NOT NULL"
            "               THEN now() ELSE finished_at END,"
            " wake_at = NULL"
            " WHERE id = %s AND state IN ('queued', 'running') AND cancel_requested_at IS NULL"
            " RETURNING state",
            (job_id,),
        ).fetchone()
    if row is None:
        return None
    return "cancelled" if row[0] == "cancelled" else "stopping"


def cancel_requested(job_id: UUID) -> bool:
    """Whether a person asked to stop the job (a long step may ask in between)."""
    with platform.connect() as conn:
        row = conn.execute(
            "SELECT cancel_requested_at IS NOT NULL FROM jobs WHERE id = %s", (job_id,)
        ).fetchone()
    return bool(row and row[0])


def typical(kind: str) -> tuple[float, float] | None:
    """How long a job of ``kind`` usually runs, in seconds: the 20th and 80th
    percentile of its last finished runs (done or waiting for review). None
    with fewer than three: the page then promises nothing (UX rule F2)."""
    with platform.connect() as conn:
        row = conn.execute(
            "SELECT count(*), percentile_cont(0.2) WITHIN GROUP (ORDER BY s),"
            " percentile_cont(0.8) WITHIN GROUP (ORDER BY s) FROM ("
            "  SELECT extract(epoch FROM finished_at - started_at) AS s FROM jobs"
            "  WHERE kind = %s AND state IN ('done', 'needs_review')"
            "    AND started_at IS NOT NULL AND finished_at IS NOT NULL"
            "  ORDER BY finished_at DESC LIMIT %s) AS runs",
            (kind, TYPICAL_RUNS),
        ).fetchone()
    if row is None or row[0] < TYPICAL_MIN_RUNS:
        return None
    return float(row[1]), float(row[2])


def counts() -> dict[str, int]:
    """The app's jobs by state (the kit's own kinds left out)."""
    with platform.connect() as conn:
        rows = conn.execute(
            "SELECT state, count(*) FROM jobs WHERE kind <> ALL(%s) GROUP BY state",
            (list(KIT_KINDS),),
        ).fetchall()
    return {state: n for state, n in rows}


def attention(failed_within_hours: int, limit: int) -> tuple[dict[str, int], list[Job]]:
    """For the app's state (infra plan 049, D346): the numbers of queued,
    running and waiting jobs and of those that failed within the hours given,
    and the jobs that need a person (waiting for review, failed within those
    hours and not dismissed), oldest first, at most ``limit``."""
    kit = list(KIT_KINDS)
    with platform.connect() as conn:
        rows = conn.execute(
            "SELECT state, count(*) FROM jobs WHERE kind <> ALL(%s)"
            " AND (state IN ('queued', 'running', 'needs_review')"
            "    OR (state = 'failed' AND dismissed_at IS NULL"
            "        AND finished_at > now() - make_interval(hours => %s)))"
            " GROUP BY state",
            (kit, failed_within_hours),
        ).fetchall()
        needing = (
            conn.cursor(row_factory=dict_row)
            .execute(
                "SELECT * FROM jobs WHERE kind <> ALL(%s) AND (state = 'needs_review'"
                "    OR (state = 'failed' AND dismissed_at IS NULL"
                "        AND finished_at > now() - make_interval(hours => %s)))"
                " ORDER BY created_at LIMIT %s",
                (kit, failed_within_hours, limit),
            )
            .fetchall()
        )
    return {state: n for state, n in rows}, [Job.from_row(row) for row in needing]


def get(job_id: UUID) -> Job | None:
    return _one("SELECT * FROM jobs WHERE id = %s", (job_id,))


def recent(limit: int = 50, kinds: list[str] | None = None) -> list[Job]:
    """The newest jobs, the ones that need a person first (UX F3); the kit's
    own kinds left out. ``kinds``: only jobs of these kinds (filtered in the
    database, so a list of one kind is never crowded out by the others)."""
    only = list(kinds) if kinds is not None else None
    with platform.connect() as conn:
        rows = (
            conn.cursor(row_factory=dict_row)
            .execute(
                "SELECT * FROM jobs WHERE kind <> ALL(%s)"
                " AND (%s::text[] IS NULL OR kind = ANY(%s::text[]))"
                " ORDER BY (state = 'needs_review') DESC, created_at DESC LIMIT %s",
                (list(KIT_KINDS), only, only, limit),
            )
            .fetchall()
        )
    return [Job.from_row(row) for row in rows]


def running(limit: int = 20) -> list[Job]:
    """The app's jobs that run now, the latest started first (the kit's own
    kinds left out): what the agent panel shows under "now"."""
    with platform.connect() as conn:
        rows = (
            conn.cursor(row_factory=dict_row)
            .execute(
                "SELECT * FROM jobs WHERE state = 'running' AND kind <> ALL(%s)"
                " ORDER BY started_at DESC NULLS LAST LIMIT %s",
                (list(KIT_KINDS), limit),
            )
            .fetchall()
        )
    return [Job.from_row(row) for row in rows]


def approve(job_id: UUID, conn=None) -> bool:
    """A person accepted a job that waited for review. ``conn``: within that
    connection's transaction (with what the app writes about the approval),
    else in its own. False: it did not wait for review (already approved)."""
    sql = "UPDATE jobs SET state = 'done' WHERE id = %s AND state = 'needs_review'"
    if conn is not None:
        return conn.execute(sql, (job_id,)).rowcount == 1
    with platform.connect() as own:
        return own.execute(sql, (job_id,)).rowcount == 1


def supersede(job_id: UUID, conn=None) -> bool:
    """A person asked for a new version of a job that waits for review or
    failed (the app starts the new one): it ends ``cancelled`` and no longer
    waits for anyone. ``conn``: within the app's transaction that starts the
    new version. False: it was in no such state (approved, running, ended)."""
    sql = (
        "UPDATE jobs SET state = 'cancelled', finished_at = coalesce(finished_at, now())"
        " WHERE id = %s AND state IN ('needs_review', 'failed')"
    )
    if conn is not None:
        return conn.execute(sql, (job_id,)).rowcount == 1
    with platform.connect() as own:
        return own.execute(sql, (job_id,)).rowcount == 1


def dismiss(job_id: UUID, by: str, conn=None) -> bool:
    """A person dismisses a failed job they will not start again: it stays
    ``failed`` (its page and the lists still say so) but no longer waits for
    anyone (``attention``: the agent's "Waits for you", the app's state).
    ``by``: who (``user.display``). False: it did not fail, or someone
    dismissed it already (a second click changes nothing, N5)."""
    sql = (
        "UPDATE jobs SET dismissed_at = now(), dismissed_by = %s"
        " WHERE id = %s AND state = 'failed' AND dismissed_at IS NULL"
    )
    if conn is not None:
        return conn.execute(sql, (by, job_id)).rowcount == 1
    with platform.connect() as own:
        return own.execute(sql, (by, job_id)).rowcount == 1


def files(job: Job) -> list[str]:
    """The names of the job's files (only files directly in its folder)."""
    if not job.folder.is_dir():
        return []
    return sorted(p.name for p in job.folder.iterdir() if p.is_file())
