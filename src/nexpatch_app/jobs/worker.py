"""The worker: claims queued jobs and runs their steps, inside the app.

Started in the app's lifespan, next to the web server: one container, no
second process to deploy. ``JOBS_CONCURRENCY`` loops (default 1: the app has
1 CPU and 1 GiB) each take one job at a time; a step runs in a thread so the
web pages stay quick. With the kit's own kinds registered (the agent panel's
questions, infra plan 051) one more loop takes only those: they mostly wait
for an agent, and never queue behind a long job. The heartbeat proves the loops are alive (the ready
check ``jobs``), keeps the running jobs' ``beat_at`` fresh and updates
``app_jobs``.

A step that raises ``Wait`` parks its job (``queue.park``): the loop is
free for the next job, and when the time comes a loop claims the job again
and goes on at that step; the steps already done are not run again.

A failed job keeps two things apart: ``error`` (technical, for the log) and
``failure`` (a word a person reads, from ``Failure`` or ``StepResult``;
none: the kit's general text).
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
import weakref
from collections.abc import Mapping
from uuid import UUID

from nexpatch_app import platform
from nexpatch_app.jobs import queue
from nexpatch_app.jobs.executors import Executor, KitExecutor, LocalExecutor, RemoteExecutor
from nexpatch_app.jobs.steps import Failure, Kind, Wait

log = logging.getLogger("app.jobs")
METRICS = platform.metrics.jobs()
POLL_SECONDS = 2.0
HEARTBEAT_SECONDS = 10.0
MAX_CONCURRENCY = 4
# infra#1396: after a deploy's switch apphost asks the old slot to drain
# (``drain``): its loops claim no new job, the step running finishes, and the
# heartbeat keeps it from being swept as cut off. The new slot takes the rest.
_DRAINING = threading.Event()
_WORKERS: weakref.WeakSet[Worker] = weakref.WeakSet()


def drain() -> int:
    """Claim no new job in this process from now on; the jobs still running."""
    if not _DRAINING.is_set():
        log.info("worker: draining, no new jobs are claimed")
    _DRAINING.set()
    return running()


def draining() -> bool:
    return _DRAINING.is_set()


def running() -> int:
    """The jobs running in this process, over all its workers."""
    return sum(len(w.running) for w in list(_WORKERS))


# The loops that run the kit's own kinds in this process: one is enough,
# started by the app's Worker or, in an app without one, by the agent window
# (nexpatch_app.panel, plan 057).
_KIT_LOOPS: list[asyncio.Task] = []


def kit_loop_running() -> bool:
    return any(not task.done() for task in _KIT_LOOPS)


def start_kit_loop(worker: Worker | None = None) -> asyncio.Task | None:
    """Run the kit's own kinds in this process's event loop, once."""
    if kit_loop_running():
        return None
    task = asyncio.get_running_loop().create_task((worker or Worker())._loop(kit=True))
    _KIT_LOOPS.append(task)
    return task


def concurrency() -> int:
    """JOBS_CONCURRENCY, 1 to 4 (default 1)."""
    try:
        return min(max(int(os.environ.get("JOBS_CONCURRENCY") or 1), 1), MAX_CONCURRENCY)
    except ValueError:
        return 1


def _seconds_since(started) -> float:
    if started is None:
        return 0.0
    return max(time.time() - started.timestamp(), 0.0)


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
        _WORKERS.add(self)

    @property
    def kinds(self) -> Mapping[str, Kind]:
        from nexpatch_app import jobs

        return self._kinds if self._kinds is not None else jobs.kinds()

    def last_beat(self) -> float | None:
        return self._beat

    def run_one(self, kit: bool = False) -> queue.Job | None:
        """Claim one job and run its steps (blocking) until it ends or a step
        waits (``Wait``); None if none was queued or due. ``kit=True``: one of
        the kit's own kinds."""
        from nexpatch_app import jobs

        if _DRAINING.is_set():  # the old slot after a deploy: the new one claims
            return None
        job = queue.claim(kit=True) if kit else queue.claim()
        if job is None:
            return None
        self.running.add(job.id)
        state, error, failure = "done", None, None
        current, resumed, parked = None, False, False
        try:
            kind = (jobs.kit_kinds() if kit else self.kinds).get(job.kind)
            if kind is None:
                raise ValueError(f"unknown kind of job {job.kind!r}")
            if kind.files:
                job.folder.mkdir(parents=True, exist_ok=True)
            for step in kind.steps:
                current = next(s for s in job.steps if s["name"] == step.name)
                if current.get("state") == "done":  # done before the job was parked
                    continue
                if queue.cancel_requested(job.id):
                    state = "cancelled"
                    queue.progress(job.id, job.steps, "cancelled by a person")
                    break
                # A step that waited goes on: its start stays, its log has its first line.
                resumed = current.get("state") == "waiting"
                current.update(state="running", started=current.get("started") or queue.now())
                if not resumed:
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
        except Wait as e:  # the step waits for something outside: give the loop back
            parked = True
            current.update(state="waiting")
            note = None if resumed else f"{current['name']}: {e.note or 'waits'}"
            queue.park(job.id, job.steps, e.seconds, note)
        except Failure as e:  # the step said why, in words for people
            log.warning("job %s failed: %s", job.id, e.word)
            state, error, failure = "failed", (e.detail or e.word)[: queue.LOG_LINE_MAX], e.word
            self._fail_step(job, current, error)
        except Exception as e:  # a step's bug fails its job, never the worker
            log.exception("job %s failed", job.id)
            state, error = "failed", f"{type(e).__name__}: {e}"[: queue.LOG_LINE_MAX]
            self._fail_step(job, current, error)
        finally:
            self.running.discard(job.id)
            if not parked:
                queue.finish(job.id, state, error, failure)
                # From its first start: a parked job's time includes its waits.
                METRICS.observe(job.kind, state, _seconds_since(job.started_at))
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
            started = start_kit_loop(self)
            if started is not None:
                self._loops.append(started)
        self._tasks = [*self._loops, asyncio.create_task(self._heartbeat())]

    async def stop(self) -> None:
        """Stop taking jobs. A step already running finishes in its thread or,
        if the process ends first, its job fails as cut off (queue.beat)."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
