"""The job queue: the table ``jobs`` in the app's own Postgres.

A worker claims the oldest queued job with ``FOR UPDATE SKIP LOCKED``: two
workers (or the two copies of the app apphost runs during a deploy) never
take the same job, and neither waits for the other. No Redis: at an app's
size Postgres is enough, and it is already there.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from nexpatch_app import platform

STATES = ("queued", "running", "needs_review", "done", "failed")
STALE_SECONDS = 120
LOG_LINE_MAX = 1000
# The word a person reads for a job the app's restart cut off.
CUT_OFF = "job_cut_off"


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


def insert(kind: str, input: dict, step_names: list[str], created_by: str) -> UUID:
    steps = [{"name": n, "state": "queued", "started": None, "finished": None} for n in step_names]
    with platform.connect() as conn:
        row = conn.execute(
            "INSERT INTO jobs (kind, input, steps, created_by)"
            " VALUES (%s, %s, %s, %s) RETURNING id",
            (kind, Jsonb(input), Jsonb(steps), created_by),
        ).fetchone()
    return row[0]


def claim() -> Job | None:
    """Take the oldest queued job and mark it running (None if there is none)."""
    return _one(
        "UPDATE jobs SET state = 'running', started_at = now(), beat_at = now()"
        " WHERE id = (SELECT id FROM jobs WHERE state = 'queued' ORDER BY created_at"
        "             FOR UPDATE SKIP LOCKED LIMIT 1)"
        " RETURNING *"
    )


def progress(job_id: UUID, steps: list[dict], line: str) -> None:
    """Save the steps' states and add a line to the job's log."""
    line = f"{now()} {line[:LOG_LINE_MAX]}\n"
    with platform.connect() as conn:
        conn.execute(
            "UPDATE jobs SET steps = %s, log = log || %s, beat_at = now() WHERE id = %s",
            (Jsonb(steps), line, job_id),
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
            " WHERE state = 'running' AND beat_at < now() - make_interval(secs => %s)",
            (CUT_OFF, STALE_SECONDS),
        )


def counts() -> dict[str, int]:
    with platform.connect() as conn:
        rows = conn.execute("SELECT state, count(*) FROM jobs GROUP BY state").fetchall()
    return {state: n for state, n in rows}


def get(job_id: UUID) -> Job | None:
    return _one("SELECT * FROM jobs WHERE id = %s", (job_id,))


def recent(limit: int = 50) -> list[Job]:
    """The newest jobs, the ones that need a person first (UX F3)."""
    with platform.connect() as conn:
        rows = (
            conn.cursor(row_factory=dict_row)
            .execute(
                "SELECT * FROM jobs ORDER BY (state = 'needs_review') DESC, created_at DESC"
                " LIMIT %s",
                (limit,),
            )
            .fetchall()
        )
    return [Job.from_row(row) for row in rows]


def approve(job_id: UUID) -> bool:
    """A person accepted a job that waited for review."""
    with platform.connect() as conn:
        done = conn.execute(
            "UPDATE jobs SET state = 'done' WHERE id = %s AND state = 'needs_review'", (job_id,)
        )
        return done.rowcount == 1


def files(job: Job) -> list[str]:
    """The names of the job's files (only files directly in its folder)."""
    if not job.folder.is_dir():
        return []
    return sorted(p.name for p in job.folder.iterdir() if p.is_file())
