"""The agent's face of an app (NexPatch/infra plan 049, D345-D351): what an
app gives the agents that use it, besides its tools. ``platform`` re-exports
the helpers.

| In app.toml | The app serves | In the code |
|---|---|---|
| ``[agent] state = true`` | ``GET /_app/state`` and the tool ``state``: what waits, what runs, what needs a person | ``@platform.state``; a ``jobs`` app gets it from its jobs without code |
| ``[agent] guide = "agent.md"`` | the short part as the MCP server's instructions (``GET /_app/agent``), the long part as the tool ``guide`` | nothing: the file is read at start |
| ``[[provides]] job = "<kind>"`` | a tool that queues a job and answers at once, plus ``job_status`` and ``job_cancel`` | ``platform.job_tool(name, description, InputModel)``; ``platform.job_page("/posts/{id}")``, ``@platform.job_result`` |
| ``[[provides]] effect``, ``view`` | the same in ``/_app/tools``; the relay turns them into MCP annotations and the view the chat draws | nothing |

``GET /_app/agent`` answers ``{"contract": 3, "app", "instructions", "guide",
"state", "views"}`` for every contract 3 container app: apphost reads it at
deploy. The tools ``state``, ``guide``, ``job_status`` and ``job_cancel`` are
the kit's (``reserved: true`` in the listing), served only when they apply.

While the relay cannot tell which person an agent's call is for (D350), the
state holds no personal data: titles of work, never details about people.

Needs the ``web`` extra; the job helpers also the app's database.
"""

from __future__ import annotations

import datetime as dt
import inspect
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool

from nexpatch_app import config as appconfig
from nexpatch_app import roles as _roles
from nexpatch_app import tools as _tools

if TYPE_CHECKING:
    from nexpatch_app.jobs.queue import Job

log = logging.getLogger("nexpatch_app.agent")

STATE_PATH = appconfig.STATE_PATH
AGENT_PATH = appconfig.AGENT_PATH
DEFAULT_JOB_PAGE = "/jobs/{id}"
# The jobs a jobs app's default state names: waiting for review, and failed
# within this many hours.
FAILED_WITHIN_HOURS = 24
_COUNT_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_HREF_RE = re.compile(r"^(/[^\s]*)?$")


class StateMissing(RuntimeError):
    """``[agent] state = true``, but nothing answers it."""


# --- the state (D346) ---------------------------------------------------------------


class Attention(BaseModel):
    """One thing that needs a person: what, why, where in the app, since when,
    and its kind: ``needs`` (a review, a decision; the default) or ``failed``
    (something went wrong and a person starts it again). The panel and the
    chat's state view draw a failed item in the failed colour, never as
    "Needs you" (app-kit#145)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=appconfig.STATE_TEXT_MAX)
    why: str = Field(default="", max_length=appconfig.STATE_TEXT_MAX)
    href: str = Field(default="", max_length=200)
    since: dt.datetime | None = None
    kind: Literal["needs", "failed"] = "needs"

    @field_validator("title", "why")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("one line")
        return value

    @field_validator("href")
    @classmethod
    def _a_path(cls, value: str) -> str:
        if not _HREF_RE.match(value) or value.startswith("//"):
            raise ValueError("a path of the app, such as /posts/42")
        return value


class State(BaseModel):
    """What ``GET /_app/state`` and the tool ``state`` answer (D346)."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1, max_length=appconfig.STATE_SUMMARY_MAX)
    attention: list[Attention] = Field(
        default_factory=list, max_length=appconfig.STATE_ATTENTION_MAX
    )
    counts: dict[str, int] = Field(default_factory=dict)
    updated: dt.datetime | None = None

    @field_validator("summary")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("one line")
        return value

    @field_validator("counts")
    @classmethod
    def _counts(cls, value: dict[str, int]) -> dict[str, int]:
        if len(value) > appconfig.STATE_COUNTS_MAX:
            raise ValueError(f"at most {appconfig.STATE_COUNTS_MAX} counts")
        for key, number in value.items():
            if not _COUNT_KEY_RE.match(key):
                raise ValueError(f"count {key!r}: a-z 0-9 _, starting with a letter")
            if number < 0:
                raise ValueError(f"count {key}: not below 0")
        return value


_registry: dict[str, Any] = {}


def viewer_argument(fn: Callable[..., Any], viewer: Any) -> dict[str, Any]:
    """``{"viewer": viewer}`` for a hook with a parameter of that name (plan
    059), else nothing: a hook without it is called as before."""
    return {"viewer": viewer} if "viewer" in inspect.signature(fn).parameters else {}


def state(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Register what ``GET /_app/state`` and the tool ``state`` answer
    (``[agent] state = true``): ``fn()`` returns a ``State`` or a dict of its
    keys (sync or async); the kit adds ``updated`` and refuses an answer
    beyond the limits. Usable as a decorator. A ``jobs`` app without one
    answers from its jobs.

    With a parameter ``viewer`` it learns who looks (plan 059): the
    ``ToolCall`` of an agent or app, the ``User`` whose page shows what waits,
    or None (``GET /_app/state``: apphost, and nobody signed in). Leave out
    what ``platform.may(viewer, "<role>")`` does not allow."""
    _registry["state"] = fn
    return fn


class Extra(BaseModel):
    """What an ``@platform.state_extra`` function adds to the app's state:
    more attention items, more counts and one more phrase for the summary."""

    model_config = ConfigDict(extra="forbid")

    attention: list[Attention] = Field(
        default_factory=list, max_length=appconfig.STATE_ATTENTION_MAX
    )
    counts: dict[str, int] = Field(default_factory=dict)
    summary: str = Field(default="", max_length=appconfig.STATE_SUMMARY_MAX)

    @field_validator("summary")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value or "\r" in value:
            raise ValueError("one line")
        return value


def state_extra(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Register what the app adds to its state without replacing it
    (app-kit#145): ``fn()`` returns a list of ``Attention`` (or dicts of its
    keys), or a dict with ``attention``, ``counts`` and ``summary`` (one
    phrase), sync or async. The items join the state ``GET /_app/state``, the
    tool ``state`` and the agent panel answer: a ``jobs`` app's default (its
    jobs waiting for review and failed), or the app's own ``@platform.state``.
    Items that need a person come first, failed ones after; at most 20 in
    all. Usable as a decorator. An optional parameter ``viewer`` as for
    ``@platform.state``."""
    _registry["state_extra"] = fn
    return fn


def _as_extra(result: Any) -> Extra:
    if isinstance(result, Extra):
        return result
    if isinstance(result, list | tuple):
        return Extra(attention=list(result))
    return Extra.model_validate(result)


def with_extra(found: State, extra: Extra, nothing: str = "") -> State:
    """``found`` with ``extra`` added: attention needs-first then failed, cut at
    the limit; counts merged (the same key adds up); the summary with the
    extra phrase (instead of ``nothing``, the "nothing waits" words)."""
    if not (extra.attention or extra.counts or extra.summary):
        return found
    items = list(found.attention) + list(extra.attention)
    ordered = [a for a in items if a.kind != "failed"] + [a for a in items if a.kind == "failed"]
    counts = dict(found.counts)
    for key, number in extra.counts.items():
        counts[key] = counts.get(key, 0) + number
    summary = found.summary
    if extra.summary:
        summary = extra.summary if summary == nothing else f"{summary} · {extra.summary}"
    return State(
        summary=summary[: appconfig.STATE_SUMMARY_MAX],
        attention=ordered[: appconfig.STATE_ATTENTION_MAX],
        counts=counts,
        updated=found.updated,
    )


async def read_extra(viewer: Any = None) -> Extra | None:
    """The app's ``@platform.state_extra``, or None without one."""
    fn = _registry.get("state_extra")
    if fn is None:
        return None
    return _as_extra(await _tools._call(fn, **viewer_argument(fn, viewer)))


def job_page(path: str) -> None:
    """Where a person opens a job in the app, with ``{id}``: ``"/posts/{id}"``
    (default ``/jobs/{id}``). The answer of a job tool and ``job_status`` link
    it, and the view's "Open in <app>" goes there."""
    if not isinstance(path, str) or not path.startswith("/") or "{id}" not in path:
        raise ValueError(f"job_page {path!r}: a path of the app with {{id}}, such as /posts/{{id}}")
    _registry["job_page"] = path


def job_result(fn: Callable[..., dict]) -> Callable[..., dict]:
    """Register what ``job_status`` adds to a finished job's ``result``:
    ``fn(job)`` returns a dict of JSON values (sync), for example the text and
    the picture's file name a view draws. Usable as a decorator.

    In an app with roles the kit keeps a job's result from an agent none of
    whose roles names a tool that starts such jobs, and does not call
    ``fn(job)`` for it. ``fn(job, viewer)`` is always called, with the
    ``ToolCall``, and decides itself: return ``{}`` for what
    ``platform.may(viewer, "<role>")`` does not allow (plan 059)."""
    _registry["job_result"] = fn
    return fn


def job_href(job_id: UUID | str) -> str:
    """The path of a job's page in the app."""
    return _registry.get("job_page", DEFAULT_JOB_PAGE).replace("{id}", str(job_id))


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(microsecond=0)


async def read_state(config: appconfig.AppConfig, viewer: Any = None) -> State:
    """The app's state now: its ``@platform.state``, else a ``jobs`` app's
    jobs; ``viewer`` goes to the hooks that ask for it."""
    fn = _registry.get("state")
    if fn is not None:
        result = await _tools._call(fn, **viewer_argument(fn, viewer))
        found = result if isinstance(result, State) else State.model_validate(result)
    elif config.template == "jobs":
        found = await run_in_threadpool(jobs_state)
    else:
        raise StateMissing(
            "[agent] state = true, but no @platform.state function (only a jobs app has one "
            "without code)"
        )
    extra = await read_extra(viewer)
    if extra is not None:
        from nexpatch_app import pages

        found = with_extra(found, extra, nothing=pages.Words()["agent_state_nothing"])
    if found.updated is None:
        found = found.model_copy(update={"updated": _now()})
    return found


def jobs_state() -> State:
    """A ``jobs`` app's state from its queue (needs the database)."""
    from nexpatch_app.jobs import queue

    counts, attention = queue.attention(FAILED_WITHIN_HOURS, appconfig.STATE_ATTENTION_MAX)
    return summarise_jobs(counts, attention)


def summarise_jobs(counts: dict[str, int], attention: list[Job]) -> State:
    """The state of a jobs app, from the queue's counts (queued, running,
    needs_review, and failed within the last 24 hours) and the jobs that need
    a person, oldest first. Words in the installation's language."""
    from nexpatch_app import jobs, pages

    say = pages.Words()
    numbers = {
        "waiting": counts.get("needs_review", 0),
        "running": counts.get("running", 0),
        "queued": counts.get("queued", 0),
        "failed": counts.get("failed", 0),
    }
    parts = [say[f"agent_state_{key}"].format(n=n) for key, n in numbers.items() if n]
    summary = " · ".join(parts) if parts else say["agent_state_nothing"]
    items = []
    for job in attention[: appconfig.STATE_ATTENTION_MAX]:
        kind = jobs.kinds().get(job.kind)
        title = f"{kind.title if kind else job.kind}, {pages.when(job.created_at)}"
        failed = job.state == "failed"
        items.append(
            Attention(
                title=title[: appconfig.STATE_TEXT_MAX],
                why=say["agent_why_failed" if failed else "agent_why_review"],
                href=job_href(job.id),
                since=job.finished_at or job.created_at,
                kind="failed" if failed else "needs",
            )
        )
    return State(summary=summary[: appconfig.STATE_SUMMARY_MAX], attention=items, counts=numbers)


# --- the guide (D348) ---------------------------------------------------------------


def app_root() -> Path:
    """The app's folder: where app.toml is (``NEXPATCH_APP_TOML`` or the
    current folder)."""
    return appconfig.app_toml_path().resolve().parent


def load_guide(config: appconfig.AppConfig, root: Path | None = None) -> tuple[str, str]:
    """agent.md's short and long part, cut to their limits; ("", "") without
    ``[agent] guide`` or when the file is missing (logged: ``check`` refuses it)."""
    if config.agent is None or not config.agent.guide:
        return "", ""
    path = (root or app_root()) / config.agent.guide
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        log.warning("agent guide %s is missing: agents get no instructions", config.agent.guide)
        return "", ""
    short, long = appconfig.split_guide(text)
    return short[: appconfig.GUIDE_SHORT_MAX], long[: appconfig.GUIDE_LONG_MAX]


def describe(config: appconfig.AppConfig, root: Path | None = None) -> dict[str, Any]:
    """What ``GET /_app/agent`` answers."""
    short, long = load_guide(config, root)
    return {
        "contract": 3,
        "app": config.id,
        "instructions": short,
        "guide": bool(long),
        "state": bool(config.agent and config.agent.state),
        "views": list(config.view_names),
    }


# --- jobs started by a tool (D347) ---------------------------------------------------


class JobStarted(BaseModel):
    """A job tool's answer: the job, its state, its page in the app."""

    job: UUID
    state: str
    href: str


class JobIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job: UUID


class JobStep(BaseModel):
    name: str
    state: str


class JobStatus(BaseModel):
    """What ``job_status`` answers: the job's kind and title, its state, the
    step that runs, all steps, how long such a job usually takes (seconds,
    low and high), its result once finished, its page, when this was read."""

    job: UUID
    kind: str
    title: str
    state: str
    step: str | None
    steps: list[JobStep]
    typical: list[float] | None
    result: dict[str, Any] | None
    href: str
    updated: dt.datetime


class JobCancelled(BaseModel):
    job: UUID
    state: str


def _created_by(call: _tools.ToolCall) -> str:
    return call.email or call.user or call.caller or "agent"


async def start_job(
    data: BaseModel,
    call: _tools.ToolCall,
    *,
    config: appconfig.AppConfig,
    tool: _tools.Tool,
) -> JobStarted:
    """Run a ``job_tool``: queue a job of the kind app.toml names."""
    declared = config.provided(tool.name)
    kind = declared.job if declared else ""
    if not kind:
        raise _tools.ToolError(
            f'tool {tool.name}: its [[provides]] entry names no job (job = "<kind>")', 500
        )
    from nexpatch_app import jobs

    if kind not in jobs.kinds():
        raise _tools.ToolError(f"the kind of job {kind!r} is not registered (jobs.register)", 500)
    if tool.prepare is not None:
        job_input = await _tools._call(tool.prepare, data, call)
        if not isinstance(job_input, dict):
            raise _tools.ToolError(f"tool {tool.name}: prepare did not return a dict", 500)
    else:
        job_input = data.model_dump(mode="json")
    job_id = await run_in_threadpool(jobs.create, kind, job_input, _created_by(call))
    log.info("tool %s queued a job of kind %s", tool.name, kind)
    return JobStarted(job=job_id, state="queued", href=job_href(job_id))


def _made(job: Job, viewer: _tools.ToolCall | None, whole: bool) -> dict[str, Any] | None:
    """A finished job's result: its files and what ``@platform.job_result``
    adds. Not ``whole`` (the caller's roles do not start such jobs): only what
    a hook that knows the viewer still gives, else None."""
    from nexpatch_app import jobs

    extra = _registry.get("job_result")
    more = None
    if extra is not None:
        argument = viewer_argument(extra, viewer)
        if whole or argument:
            more = extra(job, **argument)
    more = more if isinstance(more, dict) else {}
    return {"files": jobs.files(job)} | more if whole else more or None


def job_status(
    job: Job, viewer: _tools.ToolCall | None = None, config: appconfig.AppConfig | None = None
) -> JobStatus:
    """A job as ``job_status`` tells it (no input, no log: those may hold
    personal data). With ``viewer`` and the ``config`` of an app with roles,
    what the job made only to those who may see it (``roles.sees_result``)."""
    from nexpatch_app import jobs, pages

    kind = jobs.kinds().get(job.kind)
    steps = [JobStep(name=s.get("name", ""), state=s.get("state", "")) for s in job.steps]
    step = next((s.name for s in steps if s.state == "running"), None)
    typical = jobs.typical(job.kind)
    result: dict[str, Any] | None = None
    if job.state in ("done", "needs_review"):
        whole = (
            viewer is None
            or config is None
            or _roles.sees_result(config, job.kind, viewer.caller, viewer.roles)
        )
        result = _made(job, viewer, whole)
    elif job.state == "failed":
        say = pages.Words()
        word = job.failure if job.failure and job.failure in say else "job_failed_text"
        result = {"failure": say[word]}
    return JobStatus(
        job=job.id,
        kind=job.kind,
        title=kind.title if kind else job.kind,
        state=job.state,
        step=step,
        steps=steps,
        typical=list(typical) if typical else None,
        result=result,
        href=job_href(job.id),
        updated=_now(),
    )


# --- the reserved tools and the routes ----------------------------------------------


class NoInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GuideOut(BaseModel):
    guide: str


def reserved_tools(config: appconfig.AppConfig, root: Path | None = None) -> list[_tools.Tool]:
    """The kit's tools that apply to this app (``reserved: true`` in the listing)."""
    found: list[_tools.Tool] = []
    if config.agent is not None and config.agent.state:

        async def state_tool(data: NoInput, call: _tools.ToolCall) -> State:
            try:
                return await read_state(config, call)
            except StateMissing as e:
                raise _tools.ToolError(str(e), 501) from None

        found.append(
            _tools.Tool(
                "state",
                "What waits in the app, what runs and what needs a person, now",
                state_tool,
                NoInput,
                State,
                "call",
                effect="read",
                # Drawn in the chat when the app declares a view named "state".
                view=STATE_VIEW if STATE_VIEW in config.view_names else "",
                reserved=True,
            )
        )
    _, long = load_guide(config, root)
    if long:

        def guide_tool(data: NoInput) -> GuideOut:
            return GuideOut(guide=long)

        found.append(
            _tools.Tool(
                "guide",
                "How to use the app well: its procedures and examples",
                guide_tool,
                NoInput,
                GuideOut,
                None,
                effect="read",
                reserved=True,
            )
        )
    if config.jobs_offered:
        found += _job_tools(config)
    return found


# The view the tool `state` names, when the app declares it.
STATE_VIEW = "state"
# The view that follows a job. A page may call job_status only when that
# tool's view is the page's own (the relay and AgenticOS hold it so), so
# job_status names this view, and only when the app declares it.
JOB_VIEW = "job"


def _job_tools(config: appconfig.AppConfig) -> list[_tools.Tool]:
    from nexpatch_app import jobs

    with_view = JOB_VIEW in config.view_names

    def status_tool(data: JobIn, call: _tools.ToolCall) -> JobStatus:
        job = jobs.get(data.job)
        if job is None:
            raise _tools.ToolError("no such job", 404)
        return job_status(job, call, config)

    def cancel_tool(data: JobIn) -> JobCancelled:
        if jobs.get(data.job) is None:
            raise _tools.ToolError("no such job", 404)
        result = jobs.cancel(data.job)
        if result is None:
            raise _tools.ToolError("the job is neither queued nor running", 409)
        return JobCancelled(job=data.job, state=result)

    return [
        _tools.Tool(
            "job_status",
            "A job's state, steps and result, to follow it until it ends",
            status_tool,
            JobIn,
            JobStatus,
            "call",
            effect="read",
            # With the view the job's page calls it and the model does not;
            # without one the model may ask, as the job's only follower.
            view=JOB_VIEW if with_view else "",
            visibility=("app",) if with_view else (),
            reserved=True,
        ),
        _tools.Tool(
            "job_cancel",
            "Stop a job that is queued or running",
            cancel_tool,
            JobIn,
            JobCancelled,
            None,
            effect="change",
            reserved=True,
        ),
    ]


def mount(app: FastAPI, config: appconfig.AppConfig) -> list[_tools.Tool]:
    """Add ``GET /_app/agent`` and, with ``[agent] state``, ``GET /_app/state``;
    return the reserved tools for ``/_app/tools``. ``tools.mount`` calls it."""
    root = app_root()

    async def agent_face() -> dict[str, Any]:
        return describe(config, root)

    async def app_state() -> JSONResponse:
        if config.agent is None or not config.agent.state:
            return _tools._error(404, "this app tells no state ([agent] state = true)")
        try:
            found = await read_state(config)
        except StateMissing as e:
            return _tools._error(501, str(e))
        except ValidationError as e:
            log.warning("the app's state breaks the contract: %s", _tools._validation_text(e))
            return _tools._error(500, "the app's state does not fit the contract")
        return JSONResponse(found.model_dump(mode="json"))

    app.add_api_route(AGENT_PATH, agent_face, methods=["GET"], include_in_schema=False)
    app.add_api_route(STATE_PATH, app_state, methods=["GET"], include_in_schema=False)
    return reserved_tools(config, root)
