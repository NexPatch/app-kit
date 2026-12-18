"""Where a step runs: one interface, ``Executor.run(job, step) -> StepResult``.

``local`` runs it inside the app, within the app's limits (1 CPU, 1 GiB, no
internet): Python, or a program such as FFmpeg if the image has it.
``remote`` is for rendering, which never runs inside an app: the step's
``render`` is drawn by the platform's render service (infra plan 038, D263)
through the function the app gives (``RemoteExecutor(render=...)``, which
takes ``html, width, height, format`` and returns the bytes); without one
the step fails, so a kind can already name it. ``kit`` runs the kit's own
steps (the agent panel's ``agent_ask``, infra plan 051): Python without a
folder, so an app without a volume can answer them.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

from nexpatch_app.jobs.steps import Step, StepResult

if TYPE_CHECKING:
    from nexpatch_app.jobs.queue import Job

LOCAL_TIMEOUT_SECONDS = 15 * 60
OUTPUT_TAIL = 1000


class Executor(Protocol):
    def run(self, job: Job, step: Step) -> StepResult: ...


class LocalExecutor:
    """Runs a step in the app's own container (the worker's thread)."""

    def run(self, job: Job, step: Step) -> StepResult:
        folder = job.folder
        if step.run is not None:
            return StepResult(True, step.run(job, folder) or "")
        if step.command is None:
            return StepResult(False, f"step {step.name} has neither run nor command")
        argv = step.command(job, folder)
        if not argv or shutil.which(argv[0]) is None:
            return StepResult(False, f"{argv[0] if argv else 'the program'} is not in the image")
        try:
            # A list, never a shell: the arguments may hold what people typed.
            done = subprocess.run(  # noqa: S603
                argv, cwd=folder, capture_output=True, text=True, timeout=LOCAL_TIMEOUT_SECONDS
            )
        except subprocess.TimeoutExpired:
            return StepResult(False, f"{argv[0]} ran longer than {LOCAL_TIMEOUT_SECONDS} s")
        output = (done.stderr or done.stdout).strip()[-OUTPUT_TAIL:]
        return StepResult(done.returncode == 0, output or f"{argv[0]} exited {done.returncode}")


class RemoteExecutor:
    """Hands a step's ``render`` to the platform's render service through
    ``render(html, width, height, format) -> bytes``, and writes the result
    into the job's folder."""

    def __init__(self, render: Callable[[str, int, int, str], bytes] | None = None) -> None:
        self.render = render

    def run(self, job: Job, step: Step) -> StepResult:
        if self.render is None:
            return StepResult(
                False,
                f"step {step.name}: no render service is given to the remote executor",
                failure="job_no_render",
            )
        if step.render is None:
            return StepResult(False, f"step {step.name} has no render for the remote executor")
        request = step.render(job, job.folder)
        if "/" in request.output or request.output.startswith("."):
            return StepResult(False, f"step {step.name}: {request.output!r} is not a file name")
        try:
            data = self.render(request.html, request.width, request.height, request.format)
        except Exception as e:  # the service's own error type is the app's
            return StepResult(False, f"{type(e).__name__}: {e}", failure="job_no_render")
        (job.folder / request.output).write_bytes(data)
        return StepResult(True, f"rendered {request.output}")


class KitExecutor:
    """Runs one of the kit's own steps: ``run(job, None)`` in the worker's
    thread, without a folder on the volume."""

    def run(self, job: Job, step: Step) -> StepResult:
        if step.run is None:
            return StepResult(False, f"step {step.name} has no run for the kit executor")
        return StepResult(True, step.run(job, None) or "")
