"""What a kind of job is made of: steps, their results and failures in words.

An app describes its kinds with these and registers them
(``jobs.register(KINDS)``); the worker runs them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from nexpatch_app.jobs.queue import Job


@dataclass(frozen=True)
class RenderRequest:
    """A page for the platform's render service: the HTML, its size, ``png``
    or ``pdf``, and the file name the result gets in the job's folder."""

    html: str
    width: int
    height: int
    format: str
    output: str


@dataclass(frozen=True)
class Step:
    """One step of a kind of job. Give ``run`` (Python: ``run(job, folder)``
    returns a line for the log), ``command`` (``command(job, folder)`` returns
    a program's arguments, run in the job's folder) or, with
    ``executor="remote"``, ``render`` (``render(job, folder)`` returns a
    ``RenderRequest``). ``agent=True``: the app's lead agent does this step
    (infra plan 051, D368), so the agent panel shows it under "now" while it
    runs, in the words ``step_<name>`` (``{agent}`` in them is the agent's
    name)."""

    name: str
    run: Callable[[Job, Path], str | None] | None = None
    command: Callable[[Job, Path], list[str]] | None = None
    render: Callable[[Job, Path], RenderRequest] | None = None
    executor: str = "local"
    agent: bool = False


@dataclass(frozen=True)
class Kind:
    """A kind of job: its title and steps, run in order. ``review=True`` stops
    a finished job at ``needs_review`` until a person approves it.
    ``files=False``: the job writes no files, so it needs no folder on the
    volume (the kit's own kinds)."""

    title: str
    steps: tuple[Step, ...]
    review: bool = False
    files: bool = True


@dataclass(frozen=True)
class StepResult:
    """How a step ended. ``failure`` is the word a person reads when it did
    not work (a key of the app's or the kit's words); ``log`` is for the log."""

    ok: bool
    log: str = ""
    failure: str | None = None


class Failure(Exception):  # noqa: N818 - it is what the person reads: "a failure"
    """Raised by a step that knows why it failed in words a person
    understands: ``word`` is the key of the text on the job's page, ``detail``
    goes to the log. Any other exception fails the job with the kit's general
    text and keeps its technical message for the log only."""

    def __init__(self, word: str, detail: str = ""):
        super().__init__(detail or word)
        self.word = word
        self.detail = detail
