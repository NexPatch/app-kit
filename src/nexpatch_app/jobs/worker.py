"""The worker: claims queued jobs and runs their steps, inside the app.

Started in the app's lifespan, next to the web server: one container, no
second process to deploy. ``JOBS_CONCURRENCY`` loops (default 1: the app has
1 CPU and 1 GiB) each take one job at a time; a step runs in a thread so the
web pages stay quick. With the kit's own kinds registered (the agent panel's
questions, infra plan 051) one more loop takes only those: they mostly wait
for an agent, and never queue behind a long job. The heartbeat proves the loops are alive (the ready
check ``jobs``), keeps the running jobs' ``beat_at`` fresh and updates
``app_jobs``.

A failed job keeps two things apart: ``error`` (technical, for the log) and
``failure`` (a word a person reads, from ``Failure`` or ``StepResult``;
none: the kit's general text).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Mapping
from uuid import UUID

from nexpatch_app import platform
from nexpatch_app.jobs import queue
from nexpatch_app.jobs.executors import Executor, KitExecutor, LocalExecutor, RemoteExecutor
from nexpatch_app.jobs.steps import Failure, Kind

log = logging.getLogger("app.jobs")
METRICS = platform.metrics.jobs()
POLL_SECONDS = 2.0
HEARTBEAT_SECONDS = 10.0
MAX_CONCURRENCY = 4


def concurrency() -> int:
    """JOBS_CONCURRENCY, 1 to 4 (default 1)."""
    try:
        return min(max(int(os.environ.get("JOBS_CONCURRENCY") or 1), 1), MAX_CONCURRENCY)
    except ValueError:
        return 1


class Worker:
    """Runs the jobs of ``kinds`` (default: the registered ones, ``jobs.register``)
    and the kit's own kinds registered in the app. ``executors`` replace the
    defaults of the same name (``local``, ``remote``, ``kit``)."""

    def __init__(
        self,
        executors: dict[str, Executor] | None = None,
        kinds: Mapping[str, Kind] | None = None,
    ) -> None:
        self.executors = {
            "local": LocalExecutor(),
            "remote": RemoteExecutor(),
            "kit": KitExecutor(),
            **(executors or {}),
        }
        self._kinds = kinds
        self.running: set[UUID] = set()
        self._beat: float | None = None
        self._loops: list[asyncio.Task] = []
        self._tasks: list[asyncio.Task] = []

    @property
    def kinds(self) -> Mapping[str, Kind]:
        from nexpatch_app import jobs

        return self._kinds if self._kinds is not None else jobs.kinds()

    def last_beat(self) -> float | None:
        return self._beat

    def run_one(self, kit: bool = False) -> queue.Job | None:
        """Claim one job and run all its steps (blocking); None if none was
        queued. ``kit=True``: one of the kit's own kinds."""
        from nexpatch_app import jobs

        job = queue.claim(kit=True) if kit else queue.claim()
        if job is None:
            return None
        self.running.add(job.id)
        started = time.monotonic()
        state, error, failure = "done", None, None
        current = None
        try:
            kind = (jobs.kit_kinds() if kit else self.kinds).get(job.kind)
            if kind is None:
                raise ValueError(f"unknown kind of job {job.kind!r}")
            if kind.files:
                job.folder.mkdir(parents=True, exist_ok=True)
            for step in kind.steps:
                if queue.cancel_requested(job.id):
                    state = "cancelled"
                    queue.progress(job.id, job.steps, "cancelled by a person")
                    break
                current = next(s for s in job.steps if s["name"] == step.name)
                current.update(state="running", started=queue.now())
                queue.progress(job.id, job.steps, f"{step.name}: started")
                result = self.executors[step.executor].run(job, step)
                current.update(state="done" if result.ok else "failed", finished=queue.now())
                queue.progress(job.id, job.steps, f"{step.name}: {result.log or 'done'}")
                if not result.ok:
                    state, error = "failed", f"{step.name}: {result.log or 'failed'}"
                    failure = result.failure
                    break
            else:
                # Asked to stop during the last step: nothing to review or keep.
                if queue.cancel_requested(job.id):
                    state = "cancelled"
                    queue.progress(job.id, job.steps, "cancelled by a person")
                else:
                    state = "needs_review" if kind.review else "done"
        except Failure as e:  # the step said why, in words for people
            log.warning("job %s failed: %s", job.id, e.word)
            state, error, failure = "failed", (e.detail or e.word)[: queue.LOG_LINE_MAX], e.word
            self._fail_step(job, current, error)
        except Exception as e:  # a step's bug fails its job, never the worker
            log.exception("job %s failed", job.id)
            state, error = "failed", f"{type(e).__name__}: {e}"[: queue.LOG_LINE_MAX]
            self._fail_step(job, current, error)
        finally:
            queue.finish(job.id, state, error, failure)
            self.running.discard(job.id)
            METRICS.observe(job.kind, state, time.monotonic() - started)
            log.info("job %s (%s): %s", job.id, job.kind, state)
        return job

    @staticmethod
    def _fail_step(job: queue.Job, current: dict | None, error: str) -> None:
        if current is not None:
            current.update(state="failed", finished=queue.now())
            queue.progress(job.id, job.steps, error)

    async def _loop(self, kit: bool = False) -> None:
        while True:
            try:
                job = await asyncio.to_thread(self.run_one, kit)
            except Exception as e:  # the database is away: try again later
                log.warning("worker: cannot claim a job (%s)", type(e).__name__)
                job = None
            if job is None:
                await asyncio.sleep(POLL_SECONDS)

    def _tick(self) -> None:
        queue.beat(list(self.running))
        METRICS.set_counts(queue.counts())

    async def _heartbeat(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self._tick)
                if all(not loop.done() for loop in self._loops):
                    self._beat = time.time()
            except Exception as e:
                log.warning("worker heartbeat failed (%s)", type(e).__name__)
            await asyncio.sleep(HEARTBEAT_SECONDS)

    def start(self) -> None:
        """Start the loops and the heartbeat (in the app's lifespan)."""
        from nexpatch_app import jobs

        self._loops = [asyncio.create_task(self._loop()) for _ in range(concurrency())]
        if jobs.kit_kinds():
            self._loops.append(asyncio.create_task(self._loop(kit=True)))
        self._tasks = [*self._loops, asyncio.create_task(self._heartbeat())]

    async def stop(self) -> None:
        """Stop taking jobs. A step already running finishes in its thread or,
        if the process ends first, its job fails as cut off (queue.beat)."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
