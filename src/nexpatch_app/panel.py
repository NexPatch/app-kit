"""The agent in the app (NexPatch/infra plan 057, D405–D410; before it plan
051, D368): the app's lead agent on every page as a launcher and a floating
chat window, each person's own conversations, answers as they are written.
``platform`` re-exports the helpers.

| In app.toml | The kit adds | In the app |
|---|---|---|
| nothing: every container app with ``database`` (``[agent] window = false`` turns it off); optional ``[[agent.start]]`` | the window on every page (``base.html``) once ``NEXPATCH_AGENTS`` names an agent; the routes under ``/_kit/agent``; the kit job ``agent_ask`` and a loop for it; the tables ``kit_agent_conversations`` and ``kit_agent_messages`` (``jobs.migrate``, on the first request); the faces (``nexpatch_app.faces``) | ``{% block agent_about %}`` on an item's page; ``@platform.agent_about("post")`` for its items; ``Step(..., agent=True)`` for the steps the agent does |

**Who** is the installation's (D367): apphost passes the agents the app runs
as ``NEXPATCH_AGENTS``, a JSON list, lead first::

    [{"slug": "iris", "name": "Iris", "role": "Marketing director",
      "portrait": "/_brand/agents/iris.png", "lead": true}]

An app never names an installation's agent: its words say ``{agent}``, and the
kit puts in the lead's name ("Ask {agent} for a video" → "Ask Iris for a
video").

**Now** comes from the app's running jobs whose current step has
``agent=True``, in the step's words (``step_<name>``), with the item's title
when the app's ``@platform.agent_about("job")`` names it. **Waits for you**
comes from the app's state (``@platform.state``), else from its jobs: those
waiting for review first, then those that failed in the last 24 hours (F3).

**A message** becomes a kit job ``agent_ask`` in the person's conversation
(D406): the worker starts the run (``platform.start_agent``) through the
relay (plan 032), follows its events (``platform.agent_events``; else it
polls) and keeps the answer, the steps and what the agent asked back. The
browser follows the same run's events only to show them (D407), so a closed
tab loses nothing. The run goes as the app's non-person account (D222), so
the prompt and ``user`` name the person until the relay knows the person
(D362). The item a page names goes into the prompt as context, never as a
shared conversation: each person's conversation continues its own AgenticOS
conversation (D226). Anything the agent changes goes through the app's own
tools (D345). The answer is Markdown made safe here (D409).

Plan 051's shared thread (rows without a conversation) stays readable at
``GET /_kit/agent/thread``; nothing new is added to it.

Needs the ``web`` extra, the app's database and the kit's job worker.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import datetime as dt
import inspect
import json
import logging
import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from nexpatch_app import config as appconfig
from nexpatch_app import roles as _roles
from nexpatch_app import telemetry

if TYPE_CHECKING:
    from fastapi.templating import Jinja2Templates
    from markupsafe import Markup

    from nexpatch_app.jobs.queue import Job
    from nexpatch_app.jobs.steps import Kind

log = logging.getLogger("nexpatch_app.panel")

AGENTS_ENV = "NEXPATCH_AGENTS"
AGENTS_MAX = 10
ASK_PATH = "/_kit/agent/ask"
CANCEL_PATH = "/_kit/agent/cancel"
THREAD_PATH = "/_kit/agent/thread"
# The agent window (plan 057, D405-D409).
PAGE_PATH = "/_kit/agent"
SEND_PATH = "/_kit/agent/send"
# The window's status line and activity, asked again while it is open (2026-12-22).
NOW_PATH = "/_kit/agent/now"
ANSWER_PATH = "/_kit/agent/answer"
CONVERSATIONS_PATH = "/_kit/agent/conversations"
CONVERSATION_PATH = "/_kit/agent/c/{conversation_id}"
MESSAGE_PATH = "/_kit/agent/m/{message_id}"
EVENTS_PATH = "/_kit/agent/m/{message_id}/events"
CONVERSATIONS_LIMIT = 30
MESSAGES_LIMIT = 100
CONVERSATION_TITLE_MAX = 80
# What the window's strip shows of what waits; the rest behind "N more".
WAITS_SHOWN = 3
# The browser's stream of one message: at most this long, then the script
# polls; while it waits for the job, it reads the app's database this often.
STREAM_SECONDS = 900.0
STREAM_WAIT_SECONDS = 1.0
POLL_PAGE_SECONDS = 5.0
# The job follows the run's events (False: it polls, as before plan 057).
STREAM_EVENTS = True
# The browser's stream says it is alive this often while the agent is quiet.
KEEP_ALIVE = 15.0
# A stream that ends this soon without an event did not follow anything.
QUICK_END = 5.0
# The app's WORDS, for the steps' names (mount sets them).
_APP_WORDS: list[Any] = []
# The kit's kind of job for a question, and its one step.
ASK_KIND = "agent_ask"
ASK_STEP = "agent_answer"
TEXT_MAX = 2000
CONTEXT_MAX = 8000
ANSWER_MAX = 20000
TITLE_MAX = 120
# More items one message may be about (the window's chips), besides the first.
ALSO_MAX = 8
# Questions a person may have open at once (the relay allows 30 runs a minute).
OPEN_MAX = 3
THREAD_LIMIT = 20
NOW_LIMIT = 5
ASK_TIMEOUT = 600.0
# The query parameter that brings a problem of the ask back to the page.
ERROR_PARAM = "np-ask"
ERRORS = ("empty", "long", "busy", "gone", "none")
# Where the 303 lands: the thread (on phones it opens the panel).
ANCHOR = "np-agent-thread"
LANGUAGES = {"de": "German", "en": "English"}
_KIND_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
ABOUT_RE = re.compile(r"^([a-z][a-z0-9_-]{0,31}):([A-Za-z0-9._~-]{1,80})$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
# An AgenticOS handle: what a face is drawn from and its route names.
_FACE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
_PATH_RE = re.compile(r"^/(?!/)(?!.*\.\.)[^\s\\]{0,300}$")

# Tests set a fake relay here (``testing.FakeAgents(...).transport``) and the
# poll to 0; ``testing.agent_relay`` does both.
TRANSPORT: httpx.AsyncBaseTransport | None = None
POLL_SECONDS = 2.0


# --- who: the agents the app runs (NEXPATCH_AGENTS) -------------------------------


@dataclass(frozen=True)
class Agent:
    """An agent the app runs, as the installation names it: ``portrait`` is
    a path of the app's host (``/_brand/agents/iris.png``) or None (then
    ``initials``)."""

    slug: str
    name: str
    role: str = ""
    portrait: str | None = None
    lead: bool = False
    # Its face as AgenticOS draws it (plan 057): the handle the blob is drawn
    # from, the colour slot (1..10, None: the handle picks), whether it has an
    # uploaded picture, and its name as the relay lists it.
    face: str = ""
    color: int | None = None
    has_avatar: bool = False
    listed: str = ""

    @property
    def face_seed(self) -> str:
        return self.face or self.slug

    @property
    def initials(self) -> str:
        words = [w for w in re.split(r"[\s._-]+", self.name) if w]
        letters = "".join(w[0] for w in words[:2]) if len(words) > 1 else self.name[:1]
        return letters.upper() or "?"


def _one_line(value: object, limit: int) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _path(value: object) -> str | None:
    """A path of the app (``/posts/42``), or None."""
    return value if isinstance(value, str) and _PATH_RE.match(value) else None


def agents() -> list[Agent]:
    """The agents the app runs (``NEXPATCH_AGENTS``), lead first; [] without
    any. A broken entry is left out and logged, never shown."""
    raw = os.environ.get(AGENTS_ENV, "").strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        log.warning("%s is not JSON: no agent in the app's pages", AGENTS_ENV)
        return []
    if not isinstance(data, list):
        log.warning("%s is not a list: no agent in the app's pages", AGENTS_ENV)
        return []
    found: list[Agent] = []
    for entry in data[:AGENTS_MAX]:
        name = _one_line(entry.get("name"), 60) if isinstance(entry, dict) else ""
        if not name:
            log.warning("%s: an entry without a name is left out", AGENTS_ENV)
            continue
        slug = entry.get("slug")
        if not (isinstance(slug, str) and _SLUG_RE.match(slug)):
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "agent"
        portrait = entry.get("portrait")
        if portrait is not None and _path(portrait) is None:
            log.warning(
                "%s: %s's portrait is not a path of the host; initials instead", AGENTS_ENV, name
            )
        found.append(
            Agent(
                slug=slug,
                name=name,
                role=_one_line(entry.get("role"), 80),
                portrait=_path(portrait),
                lead=entry.get("lead") is True,
            )
        )
    if not found:
        return []
    found = _with_faces(found)
    lead = next((a for a in found if a.lead), found[0])
    return [replace(lead, lead=True), *(replace(a, lead=False) for a in found if a is not lead)]


# The relay's list of the granted agents, for their faces (plan 057): kept
# for PROFILES_SECONDS, a failure for PROFILES_FAILED_SECONDS (pages never wait
# on the relay for long).
PROFILES_SECONDS = 300.0
PROFILES_FAILED_SECONDS = 60.0
_PROFILES: dict[str, Any] = {}
# Uploaded pictures through the relay, by handle: (until, bytes, type) or
# (until, None, None) for none; an hour, as the relay's Cache-Control says.
AVATAR_SECONDS = 3600.0
_AVATARS: dict[str, tuple[float, bytes | None, str | None]] = {}
FACE_PATH = "/_kit/agent/face/{face}"


def _profiles() -> list[dict[str, Any]]:
    import time

    from nexpatch_app import platform

    if not os.environ.get("AGENTS_URL", "").strip():
        return []
    now = time.monotonic()
    if _PROFILES and now < _PROFILES["until"]:
        return _PROFILES["found"]
    try:
        found = _sync(platform.agent_profiles(transport=TRANSPORT))
        until = now + PROFILES_SECONDS
    except Exception as e:  # noqa: BLE001 - a face is never worth a broken page
        log.info("the relay did not list the agents for their faces (%s)", type(e).__name__)
        found, until = [], now + PROFILES_FAILED_SECONDS
    _PROFILES.update(found=found, until=until)
    return found


def _with_faces(found: list[Agent]) -> list[Agent]:
    """The agents with their AgenticOS faces: matched to the relay's list by
    slug, else by name; without a match the blob comes from the
    installation's slug and the handle picks the colour."""
    listed = _profiles()
    by_slug = {p.get("slug"): p for p in listed if isinstance(p.get("slug"), str)}
    by_name = {p["name"].casefold(): p for p in listed}
    out = []
    for a in found:
        p = by_slug.get(a.slug) or by_name.get(a.name.casefold()) or {}
        color = p.get("avatar_color")
        face = p.get("slug") if isinstance(p.get("slug"), str) and p.get("slug") else a.slug
        out.append(
            replace(
                a,
                face=face if _FACE_RE.match(face or "") else a.slug,
                color=color if isinstance(color, int) and not isinstance(color, bool) else None,
                has_avatar=p.get("has_avatar") is True,
                listed=p.get("name") or a.name,
            )
        )
    return out


def lead_agent() -> Agent | None:
    """The app's lead agent (the first of ``agents()``), or None."""
    found = agents()
    return found[0] if found else None


# --- the items a person asks about (the app's hook) --------------------------------


@dataclass(frozen=True)
class About:
    """What a question is about, as the app tells it: ``title`` shows in the
    thread and the prompt; ``context`` (plain text) goes into the prompt after
    the person's words; ``conversation`` continues that item's chat with the
    agent (an opaque handle from ``AgentAnswer.conversation``, plan 032 D226),
    None: the thread the kit keeps for the item; ``href`` is the item's page."""

    title: str
    context: str = ""
    conversation: str | None = None
    href: str | None = None


class AboutGone(LookupError):
    """The item a question is about is unknown or gone (the hook said None)."""


_ABOUT: dict[str, Callable[[str], Any]] = {}


# What happens in a job now, in the app's words (agent_detail, 2026-12-22).
_DETAIL: list[Callable[[UUID], Any]] = []
DETAIL_MAX = 120


def agent_detail(fn: Callable[[UUID], Any]) -> Callable[[UUID], Any]:
    """Register the app's line of what happens in one of its jobs right now
    ("Asks the team", "Renders 9:16, 1 of 2"): ``fn(job_id)`` returns a short
    text or None. The window's activity shows it under the job's title; a
    broken one is left out. Optional: without it the step's words show::

        @platform.agent_detail
        def now(job_id): return activity.now_line(job_id)
    """
    _DETAIL[:] = [fn]
    return fn


def _detail(job: Job) -> str:
    if not _DETAIL:
        return ""
    try:
        found = _sync(_DETAIL[0](job.id))
    except Exception:  # noqa: BLE001 - the window never breaks for a detail
        log.exception("agent_detail failed; the step's words show")
        return ""
    return _one_line(found, DETAIL_MAX) if isinstance(found, str) else ""


# Where the window sends a file a person drops, pastes or attaches
# (agent_attach, 2026-12-22): {"url": ..., "accept": ...}; empty: no files.
_ATTACH: dict[str, str] = {}


def agent_attach(url: str, accept: str = "") -> None:
    """Let people give the agent files in its window: dropped on it, pasted
    or chosen with its paperclip. Each goes to the app at ``url`` (a path of
    its own) as the request's body, with the headers ``X-File-Name`` (its
    name, URL-encoded) and ``X-Np-Attach: 1``; the app keeps it where its
    files live and answers JSON ``{"about": "<kind>:<id>", "title": ...,
    "picture": <its own path or "">, "existing": bool}`` (or ``{"error":
    ...}`` with a 4xx), and the file becomes a chip of the message, an item
    the agent reads as any ``about``. ``accept`` is the file input's
    ``accept`` (".png,.pdf"). The app checks the request as any upload of
    its own (signed in, its role, the type, the size)::

        platform.agent_attach("/materials/attach", ".png,.jpg,.pdf")
    """
    if not url.startswith("/") or url.startswith("//"):
        raise ValueError("agent_attach: the app's own path, such as /files/attach")
    _ATTACH.update({"url": url, "accept": accept})


def agent_about(kind: str) -> Callable[[Callable[[str], Any]], Callable[[str], Any]]:
    """Register how the app resolves ``about = "<kind>:<id>"``: ``fn(id)``
    returns an ``About`` or None when the item is gone (sync or async)::

        @platform.agent_about("post")
        def post_about(post_id: str) -> platform.About | None:
            post = store.get(UUID(post_id))
            if post is None:
                return None
            return platform.About(post.title, context=post.brief,
                                  conversation=post.conversation, href=f"/posts/{post_id}")

    The kind ``job`` also names what the app's running jobs work on, for the
    panel's "now" and "waits for you"."""
    if not _KIND_RE.match(kind):
        raise ValueError(f"agent_about {kind!r}: a-z 0-9 _ -, starting with a letter")

    def register(fn: Callable[[str], Any]) -> Callable[[str], Any]:
        _ABOUT[kind] = fn
        return fn

    return register


async def _awaited(value: Any) -> Any:
    return await value


def _sync(value: Any) -> Any:
    """``value``, or what it gives when awaited (in a loop of its own, so it
    works from a page's render and from the worker's thread)."""
    if not inspect.isawaitable(value):
        return value
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        return pool.submit(asyncio.run, _awaited(value)).result()


def resolve(about: str) -> About:
    """The app's ``About`` of ``"<kind>:<id>"``; ``AboutGone`` when the text
    is not one, no hook is registered for its kind, or the hook says None."""
    match = ABOUT_RE.match(about or "")
    fn = _ABOUT.get(match.group(1)) if match else None
    if fn is None:
        raise AboutGone(about)
    found = _sync(fn(match.group(2)))
    if found is None:
        raise AboutGone(about)
    if not isinstance(found, About):
        raise TypeError(
            f"agent_about {match.group(1)!r} returned {type(found).__name__}, not About"
        )
    return found


# --- now: what the agent does, what waits for a person -----------------------------


@dataclass(frozen=True)
class Work:
    """A job the agent works on right now: the line "Iris writes the script
    for *Agent team teaser*" in three parts (``before``, ``title``,
    ``after``; the title set apart), its page, and since when."""

    job: UUID
    kind: str
    step: str
    before: str
    title: str
    after: str
    href: str
    since: dt.datetime | None
    # The window's activity (2026-12-22): what it is ("Storyboard": the
    # kind's words ``job_<kind>``, else its title), the step in words, and
    # the app's own line of what happens in it now (``agent_detail``).
    # ``subject``: the app's title for it, "" when the app names none (then
    # ``title`` is the kind's, which ``what`` already says).
    what: str = ""
    subject: str = ""
    doing: str = ""
    detail: str = ""

    @property
    def text(self) -> str:
        return f"{self.before}{self.title}{self.after}"


@dataclass(frozen=True)
class Waiting:
    """Something that waits for a person: ``state`` is ``needs`` (a review,
    a decision) or ``failed``."""

    title: str
    why: str
    href: str
    since: dt.datetime | None
    state: str = "needs"


@dataclass(frozen=True)
class AgentNow:
    """What ``agent_now()`` answers: the lead agent, what it works on now,
    what waits for a person (needs-you first, F3)."""

    agent: Agent | None
    working: list[Work]
    waiting: list[Waiting]


def _words(words: Any):
    from nexpatch_app import pages

    return words if isinstance(words, pages.Words) else pages.Words(words)


def _named(text: str, agent: Agent | None) -> str:
    return text.replace("{agent}", agent.name) if agent else text


def _job_item(job: Job) -> tuple[str, str]:
    """What a job works on, from the app's ``agent_about("job")``: (title,
    href); ("", the job's page) without one."""
    from nexpatch_app import agent as face

    href = face.job_href(job.id)
    if "job" not in _ABOUT:
        return "", href
    try:
        found = resolve(f"job:{job.id}")
    except AboutGone:
        return "", href
    return _one_line(found.title, TITLE_MAX), _path(found.href) or href


def _started(step: Mapping[str, Any], job: Job) -> dt.datetime | None:
    value = step.get("started")
    if isinstance(value, str):
        try:
            return dt.datetime.fromisoformat(value)
        except ValueError:
            pass
    return job.started_at


def _working(lead: Agent | None, say, limit: int) -> list[Work]:
    from nexpatch_app import jobs
    from nexpatch_app.jobs import queue

    found: list[Work] = []
    for job in queue.running(limit * 4):
        kind = jobs.kinds().get(job.kind)
        current = next((s for s in job.steps if s.get("state") == "running"), None)
        if kind is None or current is None:
            continue
        step = next((s for s in kind.steps if s.name == current.get("name")), None)
        if step is None or not step.agent:
            continue
        title, href = _job_item(job)
        subject = title
        doing = _named(say.get(f"step_{step.name}", ""), lead)
        if doing:
            line = say["agent_now_for"].replace("{step}", doing) if title else doing
        else:
            title = title or kind.title
            line = _named(say["agent_now_works"], lead)
        before, _, after = line.partition("{title}") if title else (line, "", "")
        what = say.get(f"job_{job.kind}", "") or kind.title
        found.append(
            Work(
                job.id,
                job.kind,
                step.name,
                before,
                title,
                after,
                href,
                _started(current, job),
                what=what,
                subject=subject,
                doing=doing or _named(say["agent_working"], lead),
                detail=_detail(job),
            )
        )
        if len(found) >= limit:
            break
    return found


def _waiting(say, viewer: Any = None) -> list[Waiting]:
    from nexpatch_app import agent as face
    from nexpatch_app import jobs, pages
    from nexpatch_app.jobs import queue

    own = face._registry.get("state")
    if own is not None:
        result = _sync(own(**face.viewer_argument(own, viewer)))
        state = result if isinstance(result, face.State) else face.State.model_validate(result)
        return _with_extra(
            [Waiting(a.title, a.why, a.href, a.since, a.kind) for a in state.attention], viewer
        )
    _, needing = queue.attention(face.FAILED_WITHIN_HOURS, appconfig.STATE_ATTENTION_MAX)
    ordered = [j for j in needing if j.state == "needs_review"]
    ordered += [j for j in needing if j.state != "needs_review"]
    items = []
    for job in ordered:
        kind = jobs.kinds().get(job.kind)
        title, href = _job_item(job)
        failed = job.state == "failed"
        items.append(
            Waiting(
                title=title or f"{kind.title if kind else job.kind}, {pages.when(job.created_at)}",
                why=say["agent_why_failed" if failed else "agent_why_review"],
                href=href,
                since=job.finished_at or job.created_at,
                state="failed" if failed else "needs",
            )
        )
    return _with_extra(items, viewer)


def _with_extra(items: list[Waiting], viewer: Any = None) -> list[Waiting]:
    """``items`` with the app's ``@platform.state_extra`` (app-kit#145):
    needing a person first, failed after, at most the state's limit. A broken
    extra is logged and left out: the panel is part of every page."""
    from nexpatch_app import agent as face

    fn = face._registry.get("state_extra")
    if fn is not None:
        try:
            extra = face._as_extra(_sync(fn(**face.viewer_argument(fn, viewer))))
        except Exception:  # noqa: BLE001 - never break the page for the panel
            log.exception("state_extra failed; the panel shows the state without it")
        else:
            items = items + [
                Waiting(a.title, a.why, a.href, a.since, a.kind) for a in extra.attention
            ]
    ordered = [w for w in items if w.state != "failed"] + [w for w in items if w.state == "failed"]
    return ordered[: appconfig.STATE_ATTENTION_MAX]


def agent_now(*, words: Any = None, limit: int = NOW_LIMIT, viewer: Any = None) -> AgentNow:
    """What the lead agent does right now and what waits for a person.

    ``working``: the app's running jobs whose current step has ``agent=True``,
    at most ``limit``, the latest first, in the step's words (``step_<name>``
    of ``words``, the app's ``WORDS``). ``waiting``: the attention of the
    app's ``@platform.state``, else its jobs waiting for review, then those
    that failed in the last 24 hours; ``viewer``, the signed-in person, goes
    to the app's hooks that ask for it (plan 059). Empty without a database; a database
    error is logged, never raised (the panel is part of every page)."""
    from nexpatch_app import platform

    lead = lead_agent()
    if not platform.has_database():
        return AgentNow(lead, [], [])
    say = _words(words)
    working: list[Work] = []
    waiting: list[Waiting] = []
    # A page may be the first to need the kit's tables (app-kit#207). The app's
    # own state does without them, so each part is read on its own: the panel
    # never breaks the page it sits on, nor one part the other.
    _make_tables()
    try:
        working = _working(lead, say, limit)
    except Exception as e:
        log.warning("the agent panel could not read the jobs (%s)", type(e).__name__)
    try:
        waiting = _waiting(say, viewer)
    except Exception as e:
        log.warning("the agent panel could not read what waits (%s)", type(e).__name__)
    return AgentNow(lead, working, waiting)


# --- the messages ----------------------------------------------------------------------


@dataclass(frozen=True)
class Message:
    """A question to the agent and its answer. ``state``: ``pending`` (the
    agent works on it), ``answered``, ``failed`` (``failure`` is the word a
    person reads) or ``cancelled``. In the window (plan 057) a message
    belongs to one person's conversation (``conversation_id``); without one
    it is a question of plan 051's shared thread."""

    id: UUID
    created_at: dt.datetime
    who: str
    text: str
    agent: str
    about: str | None
    about_title: str | None
    about_href: str | None
    answer: str | None
    answered_at: dt.datetime | None
    job_id: UUID | None
    job_state: str | None
    failure: str | None
    stopping: bool = False
    conversation_id: UUID | None = None
    request: str | None = None
    run: str | None = None
    steps: list[dict[str, Any]] = field(default_factory=list)
    questions: list[dict[str, Any]] = field(default_factory=list)
    reply_to: UUID | None = None
    page_title: str | None = None
    page_path: str | None = None
    # More items the message is about (the window's chips, migration 0007):
    # [{"about", "title", "href"}], after the first in about.
    also: list[dict[str, Any]] = field(default_factory=list)

    @property
    def items(self) -> list[dict[str, Any]]:
        """Every item the message is about, the first first."""
        first = (
            [{"about": self.about, "title": self.about_title, "href": self.about_href}]
            if self.about
            else []
        )
        return first + self.also

    @property
    def state(self) -> str:
        if self.answer is not None:
            return "answered"
        if self.job_state == "cancelled" or self.stopping:
            return "cancelled"
        if self.job_state in ("queued", "running"):
            return "pending"
        return "failed"

    @property
    def asks(self) -> list[Question]:
        """What the agent asked back, one ``Question`` per question."""
        return parked_questions(self.questions)

    def as_json(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "created_at": self.created_at.isoformat(),
            "who": self.who,
            "text": self.text,
            "agent": self.agent,
            "about": self.about,
            "about_title": self.about_title,
            "about_href": self.about_href,
            "state": self.state,
            "answer": self.answer,
            "answered_at": self.answered_at.isoformat() if self.answered_at else None,
            "failure": self.failure,
            "conversation": str(self.conversation_id) if self.conversation_id else None,
            "steps": self.steps,
        }


_MESSAGE_SQL = (
    "SELECT m.id, m.created_at, m.who, m.text, m.agent, m.about, m.about_title,"
    " m.about_href, m.answer, m.answered_at, m.job_id, j.state AS job_state,"
    " j.failure, j.state = 'running' AND j.cancel_requested_at IS NOT NULL AS stopping,"
    " m.conversation_id, m.request, m.run, m.steps, m.questions, m.reply_to,"
    " m.page_title, m.page_path, m.also"
    " FROM kit_agent_messages m LEFT JOIN jobs j ON j.id = m.job_id"
)


def _message(row: Mapping[str, Any]) -> Message:
    return Message(
        **{
            **row,
            "stopping": bool(row.get("stopping")),
            "steps": [s for s in (row.get("steps") or []) if isinstance(s, dict)],
            "questions": [q for q in (row.get("questions") or []) if isinstance(q, dict)],
            "also": [a for a in (row.get("also") or []) if isinstance(a, dict)],
        }
    )


def thread(about: str | None = None, *, limit: int = THREAD_LIMIT) -> list[Message]:
    """Plan 051's shared thread, newest first: the questions asked before
    the window (plan 057), every one of the app or with ``about`` only those
    about that item. A person's conversations are never in it (D406)."""
    from psycopg.rows import dict_row

    from nexpatch_app import platform

    with platform.connect() as conn:
        rows = (
            conn.cursor(row_factory=dict_row)
            .execute(
                _MESSAGE_SQL + " WHERE m.conversation_id IS NULL"
                " AND (%s::text IS NULL OR m.about = %s)"
                " ORDER BY m.created_at DESC LIMIT %s",
                (about, about, limit),
            )
            .fetchall()
        )
    return [_message(row) for row in rows]


def get_message(message_id: UUID) -> Message | None:
    from psycopg.rows import dict_row

    from nexpatch_app import platform

    with platform.connect() as conn:
        row = (
            conn.cursor(row_factory=dict_row)
            .execute(_MESSAGE_SQL + " WHERE m.id = %s", (message_id,))
            .fetchone()
        )
    return _message(row) if row else None


# --- what the agent asks back -------------------------------------------------------------


@dataclass(frozen=True)
class Choice:
    label: str
    description: str = ""


@dataclass(frozen=True)
class Question:
    """One question the agent asked back, as AgenticOS parks it (a call's
    ``questions``): ``call`` is the parked call, ``index`` the question's place
    in it; ``field`` names the form's fields (``q-<n>`` its choices,
    ``t-<n>`` its own answer)."""

    call: str
    index: int
    number: int
    question: str
    header: str
    choices: list[Choice]
    multi: bool
    free: bool

    @property
    def field(self) -> str:
        return str(self.number)


def parked_questions(parked: list[dict[str, Any]]) -> list[Question]:
    """The questions of the parked calls (``AgentAnswer.questions``), in order."""
    found: list[Question] = []
    for call in parked:
        call_id = call.get("tool_call_id")
        items = call.get("questions")
        if not isinstance(call_id, str) or not isinstance(items, list):
            continue
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            text = _one_line(item.get("question"), 500)
            if not text:
                continue
            options = item.get("options") if isinstance(item.get("options"), list) else []
            choices = [
                Choice(_one_line(o.get("label"), 120), _one_line(o.get("description"), 240))
                for o in options
                if isinstance(o, dict) and _one_line(o.get("label"), 120)
            ]
            found.append(
                Question(
                    call=call_id,
                    index=index,
                    number=len(found),
                    question=text,
                    header=_one_line(item.get("header"), 40),
                    choices=choices[:12],
                    multi=item.get("multi_select") is True,
                    free=item.get("allow_custom") is not False or not choices,
                )
            )
    return found


def responses_from(questions: list[Question], form: Mapping[str, Any]) -> tuple[dict, str]:
    """The answers a person gave in the window's question form, as AgenticOS
    takes them (``{call: [{selected, answer, skipped}, ...]}``), and the
    person's words for their message. Raises ``ValueError("empty")`` when
    nothing was answered."""
    responses: dict[str, list[dict[str, Any]]] = {}
    said: list[str] = []
    for q in questions:
        picked = form.get(f"q-{q.field}") or []
        picked = picked if isinstance(picked, list) else [picked]
        allowed = {c.label for c in q.choices}
        selected = [p for p in picked if p in allowed][: (12 if q.multi else 1)]
        own = _one_line(form.get(f"t-{q.field}") or "", TEXT_MAX) if q.free else ""
        answer: dict[str, Any] = {}
        if selected:
            answer["selected"] = selected
        if own:
            answer["answer"] = own
        if not answer:
            answer["skipped"] = True
        else:
            said.append(", ".join([*selected, *([own] if own else [])]))
        calls = responses.setdefault(q.call, [])
        while len(calls) < q.index:
            calls.append({"skipped": True})
        calls.append(answer)
    if not said:
        raise ValueError("empty")
    return responses, "\n".join(said)


# --- a person's conversations (plan 057, D406) ------------------------------------------------


@dataclass(frozen=True)
class Conversation:
    """One person's conversation with the lead agent in the app."""

    id: UUID
    who: str
    agent: str
    title: str
    conversation: str | None
    created_at: dt.datetime
    updated_at: dt.datetime


def conversations(who: str, *, limit: int = CONVERSATIONS_LIMIT) -> list[Conversation]:
    """``who``'s conversations with the app's agents, the latest first."""
    from psycopg.rows import dict_row

    from nexpatch_app import platform

    with platform.connect() as conn:
        rows = (
            conn.cursor(row_factory=dict_row)
            .execute(
                "SELECT id, who, agent, title, conversation, created_at, updated_at"
                " FROM kit_agent_conversations WHERE who = %s"
                " ORDER BY updated_at DESC LIMIT %s",
                (who, limit),
            )
            .fetchall()
        )
    return [Conversation(**row) for row in rows]


def get_conversation(conversation_id: UUID, who: str) -> Conversation | None:
    """The conversation when it is ``who``'s; None for anyone else's (D406)."""
    from psycopg.rows import dict_row

    from nexpatch_app import platform

    with platform.connect() as conn:
        row = (
            conn.cursor(row_factory=dict_row)
            .execute(
                "SELECT id, who, agent, title, conversation, created_at, updated_at"
                " FROM kit_agent_conversations WHERE id = %s AND who = %s",
                (conversation_id, who),
            )
            .fetchone()
        )
    return Conversation(**row) if row else None


def messages(conversation_id: UUID, *, limit: int = MESSAGES_LIMIT) -> list[Message]:
    """A conversation's messages, oldest first (its latest ``limit``)."""
    from psycopg.rows import dict_row

    from nexpatch_app import platform

    with platform.connect() as conn:
        rows = (
            conn.cursor(row_factory=dict_row)
            .execute(
                _MESSAGE_SQL + " WHERE m.conversation_id = %s ORDER BY m.created_at DESC LIMIT %s",
                (conversation_id, limit),
            )
            .fetchall()
        )
    return [_message(row) for row in reversed(rows)]


class NoAgent(RuntimeError):
    """The app runs no agent (``NEXPATCH_AGENTS`` is empty)."""


class TooManyOpen(RuntimeError):
    """The person has ``OPEN_MAX`` questions the agent still works on."""


class ConversationGone(LookupError):
    """The conversation is unknown or another person's."""


@dataclass(frozen=True)
class Sent:
    """What ``send`` queued: the message and its conversation."""

    message: UUID
    conversation: UUID


def page_of(title: object, path: object) -> tuple[str | None, str | None]:
    """The page a person asks from: its title (one line) and its path."""
    found = _path(path) if isinstance(path, str) else None
    if found and found.startswith("/_kit/"):
        found = None
    return (_one_line(title, TITLE_MAX) or None), found


def send(
    text: str,
    who: str,
    *,
    conversation: UUID | None = None,
    about: str | None = None,
    page: tuple[str | None, str | None] = (None, None),
    reply_to: UUID | None = None,
    responses: dict[str, Any] | None = None,
    also: Iterable[str] = (),
) -> Sent:
    """Queue a message to the lead agent from ``who`` (the signed-in person,
    never a form's field) in their ``conversation``, or in a new one; about
    an item or not (``also``: more items, the window's chips, at most
    ALSO_MAX, each resolved as ``about``), from a page or not. Raises ``ValueError`` (empty, too
    long), ``NoAgent``, ``AboutGone``, ``ConversationGone`` and
    ``TooManyOpen``. The message, its conversation and its job are written
    together."""
    from nexpatch_app import platform
    from nexpatch_app.jobs import queue

    lead = lead_agent()
    if lead is None:
        raise NoAgent("NEXPATCH_AGENTS names no agent")
    text = text.strip()
    if not text or len(text) > TEXT_MAX:
        raise ValueError("empty" if not text else "long")
    title = href = None
    if about:
        found = resolve(about)
        title = _one_line(found.title, TITLE_MAX) or about
        href = _path(found.href)
    more: list[dict[str, Any]] = []
    for key in dict.fromkeys(a.strip() for a in also if a and a.strip()):
        if key == about or len(more) >= ALSO_MAX:
            continue
        item = resolve(key)
        more.append(
            {
                "about": key,
                "title": _one_line(item.title, TITLE_MAX) or key,
                "href": _path(item.href),
            }
        )
    page_title, page_path = page
    message_id = uuid4()
    with platform.connect() as conn:
        open_ = conn.execute(
            "SELECT count(*) FROM kit_agent_messages m JOIN jobs j ON j.id = m.job_id"
            " WHERE m.who = %s AND j.state IN ('queued', 'running')",
            (who,),
        ).fetchone()[0]
        if open_ >= OPEN_MAX:
            raise TooManyOpen(who)
        if conversation is None:
            conversation = conn.execute(
                "INSERT INTO kit_agent_conversations (who, agent, title)"
                " VALUES (%s, %s, %s) RETURNING id",
                (who, lead.name, _one_line(text, CONVERSATION_TITLE_MAX)),
            ).fetchone()[0]
        else:
            row = conn.execute(
                "UPDATE kit_agent_conversations SET updated_at = now()"
                " WHERE id = %s AND who = %s RETURNING id",
                (conversation, who),
            ).fetchone()
            if row is None:
                raise ConversationGone(str(conversation))
        job_id = queue.insert(ASK_KIND, {"message": str(message_id)}, [ASK_STEP], who, conn)
        conn.execute(
            "INSERT INTO kit_agent_messages"
            " (id, who, text, agent, about, about_title, about_href, job_id,"
            " conversation_id, page_title, page_path, reply_to, responses, also)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                message_id,
                who,
                text,
                lead.name,
                about,
                title,
                href,
                job_id,
                conversation,
                page_title,
                page_path,
                reply_to,
                json.dumps(responses) if responses is not None else None,
                json.dumps(more),
            ),
        )
    log.info("a message to %s was queued", lead.name)
    return Sent(message_id, conversation)


def ask(text: str, who: str, about: str | None = None) -> UUID:
    """Queue a question to the lead agent in a new conversation of ``who``
    (plan 051's ask, now in the window); the message's id."""
    return send(text, who, about=about).message


def answer(message_id: UUID, who: str, form: Mapping[str, Any]) -> Sent:
    """``who`` answers what the agent asked back in ``message_id``: a new
    message in the same conversation that continues the parked run."""
    asked = get_message(message_id)
    if asked is None or asked.who != who or asked.conversation_id is None:
        raise ConversationGone(str(message_id))
    if not asked.asks or not asked.run:
        raise ValueError("empty")
    responses, said = responses_from(asked.asks, form)
    return send(
        said,
        who,
        conversation=asked.conversation_id,
        about=asked.about,
        page=(asked.page_title, asked.page_path),
        reply_to=asked.id,
        responses=responses,
    )


# --- the kit job that asks the agent -------------------------------------------------


def prompt(message: Message, about: About | None, also: Iterable[About | None] = ()) -> str:
    """What the agent is asked: who asks in which app, about what (one item,
    or several: the window's chips), from which page, their words, what the
    app knows of each item, and how to answer."""
    from nexpatch_app import design, pages

    _, title = pages._identity()
    where = f'the app "{title}"' if title else "the app"
    named = [f"{i['title'] or i['about']} ({i['about']})" for i in message.items]
    on = f", about {named[0]}" if len(named) == 1 else ""
    if len(named) > 1:
        on = ", about these items together: " + "; ".join(named)
    lines = [f"{message.who} asks you in {where}, in its chat window{on}:", "", message.text]
    if message.page_title or message.page_path:
        lines += [
            "",
            f'They are on the page "{message.page_title or message.page_path}"'
            + (f" ({message.page_path})." if message.page_path else "."),
        ]
    known = [(message.about, about), *zip([a["about"] for a in message.also], also, strict=False)]
    for key, found in known:
        if found and found.context.strip():
            head = "What the app knows about it:" if len(named) == 1 else f"About {key}:"
            lines += ["", head, found.context.strip()[: CONTEXT_MAX // max(1, len(known))]]
    language = LANGUAGES.get(design.language(), "English")
    lines += [
        "",
        f"Answer in {language}, short: it shows in a small chat window beside the work. "
        "Markdown is fine (paragraphs, lists, bold, links to https or the app's own paths); "
        "no HTML, no pictures, no headings. Change things only through the app's tools; "
        "what leaves our systems waits for a person.",
    ]
    return "\n".join(lines)


def _conversation(about: str | None, agent: str) -> str | None:
    """The conversation the kit kept for an item in plan 051's shared thread."""
    from nexpatch_app import platform

    with platform.connect() as conn:
        row = conn.execute(
            "SELECT conversation FROM kit_agent_messages WHERE about IS NOT DISTINCT FROM %s"
            " AND agent = %s AND conversation IS NOT NULL AND conversation_id IS NULL"
            " ORDER BY answered_at DESC NULLS LAST LIMIT 1",
            (about, agent),
        ).fetchone()
    return row[0] if row else None


def _conversation_handle(conversation_id: UUID) -> str | None:
    from nexpatch_app import platform

    with platform.connect() as conn:
        row = conn.execute(
            "SELECT conversation FROM kit_agent_conversations WHERE id = %s", (conversation_id,)
        ).fetchone()
    return row[0] if row else None


def _keep_steps(message_id: UUID, steps: list[dict[str, Any]]) -> None:
    from nexpatch_app import platform

    with platform.connect() as conn:
        conn.execute(
            "UPDATE kit_agent_messages SET steps = %s::jsonb WHERE id = %s",
            (json.dumps(steps), message_id),
        )


def _keep_handle(message: Message, started: Any) -> None:
    """The run's request on the message (the browser follows it) and the
    AgenticOS conversation on the person's conversation (the next message
    continues it)."""
    from nexpatch_app import platform

    with platform.connect() as conn:
        conn.execute(
            "UPDATE kit_agent_messages SET request = %s, conversation = %s WHERE id = %s",
            (started.request, started.conversation, message.id),
        )
        if message.conversation_id and started.conversation:
            conn.execute(
                "UPDATE kit_agent_conversations SET conversation = %s"
                " WHERE id = %s AND conversation IS NULL",
                (started.conversation, message.conversation_id),
            )


async def _follow(job: Job, message: Message, started: Any, deadline: float) -> Any:
    """Wait for the run: its events as they come (the steps are kept on the
    message), else a poll every ``POLL_SECONDS``. None: cancelled."""
    import time

    from nexpatch_app import platform
    from nexpatch_app.jobs import queue

    steps: dict[str, dict[str, Any]] = {}
    last: str | None = None
    quick = 0
    streaming = STREAM_EVENTS
    # The relay closes a stream after 60 s of silence (a delegate's work sends
    # nothing) and after 15 minutes: resume after the last event. Two quick
    # empty ends in a row: no stream to follow, poll instead.
    while streaming and time.monotonic() < deadline:
        began, seen = time.monotonic(), 0
        try:
            async for event in platform.agent_events(
                started.request, last_event_id=last, transport=TRANSPORT
            ):
                seen += 1
                last = event.id or last
                if event.kind == "step":
                    step = _step(event.data, steps)
                    if step:
                        steps[step["id"]] = step
                        _keep_steps(message.id, list(steps.values()))
                        if queue.cancel_requested(job.id):
                            return None
                elif event.kind == "done":
                    return event.request(started.conversation)
        except platform.AgentEventsUnavailable:
            break
        if queue.cancel_requested(job.id):
            return None
        quick = quick + 1 if seen == 0 and time.monotonic() - began < QUICK_END else 0
        if quick >= 2:
            break
    while time.monotonic() < deadline:
        if queue.cancel_requested(job.id):
            return None
        try:
            found = await platform.agent_request(
                started.request, conversation=started.conversation, transport=TRANSPORT
            )
        except platform.AgentError as e:
            if e.status not in (0, 502, 503, 504):
                raise
        else:
            if found.finished:
                return found
        await asyncio.sleep(POLL_SECONDS)
    raise platform.AgentError(f"the agent did not finish within {ASK_TIMEOUT:.0f} s")


def step_label(tool: str, words: Any = None) -> str:
    """How the window names a tool step: the app's word ``tool_<name>`` if
    it has one, else the tool's name in words (``search_drive`` → "Search
    drive")."""
    say = _words(words if words is not None else _APP_WORDS[0] if _APP_WORDS else None)
    own = say.get(f"tool_{tool}", "") if re.fullmatch(r"[A-Za-z0-9_]{1,64}", tool) else ""
    if own:
        return own
    text = " ".join(re.split(r"[_\-.:/\s]+", tool)).strip()
    return (text[:1].upper() + text[1:])[:80] or tool[:80]


def _step(
    data: Mapping[str, Any], known: Mapping[str, Mapping[str, Any]], words: Any = None
) -> dict[str, Any] | None:
    """A ``step`` event as the window keeps it: ``running`` names the tool
    (AgenticOS's own name, shown in words); ``done`` and ``failed`` come
    with the id only, so the name is the one already known."""
    step_id = _one_line(data.get("id"), 120)
    if not step_id:
        return None
    before = known.get(step_id) or {}
    tool = _one_line(data.get("name"), 80) or before.get("tool", "")
    if not tool:
        return None
    state = data.get("state") if data.get("state") in ("running", "done", "failed") else "running"
    name = before.get("name") if before.get("tool") == tool else step_label(tool, words)
    return {"id": step_id, "tool": tool, "name": name, "state": state}


async def _ask(job: Job, message: Message, about: About | None, also: list = ()) -> Any:
    import time

    from nexpatch_app import platform

    deadline = time.monotonic() + ASK_TIMEOUT
    if message.reply_to is not None:
        asked = get_message(message.reply_to)
        if asked is None or not asked.run:
            raise platform.AgentError("the question answered is gone")
        responses = _responses(message.id)
        conversation = (
            _conversation_handle(message.conversation_id) if message.conversation_id else None
        )
        got = await platform.answer_agent(
            asked.run, responses, conversation=conversation, transport=TRANSPORT
        )
        return platform.AgentRequest("completed", got.conversation, None, got)
    if message.conversation_id is not None:
        conversation = _conversation_handle(message.conversation_id)
    else:
        conversation = (about.conversation if about else None) or _conversation(
            message.about, message.agent
        )
    started = await platform.start_agent(
        message.agent,
        prompt(message, about, also),
        conversation=conversation,
        user=message.who,
        idempotency_key=f"ask-{message.id}",
        transport=TRANSPORT,
    )
    _keep_handle(message, started)
    return await _follow(job, message, started, deadline)


def _responses(message_id: UUID) -> dict[str, Any]:
    from nexpatch_app import platform

    with platform.connect() as conn:
        row = conn.execute(
            "SELECT responses FROM kit_agent_messages WHERE id = %s", (message_id,)
        ).fetchone()
    return row[0] if row and isinstance(row[0], dict) else {}


def _answer(job: Job, folder: object) -> str:
    """The step ``agent_answer``: ask the agent (or answer what it asked
    back), keep its answer. The browser follows the same run's events; the
    answer is kept here only, so a closed tab loses nothing."""
    from nexpatch_app import jobs, platform
    from nexpatch_app.jobs import queue

    message = get_message(UUID(str(job.input.get("message"))))
    if message is None:
        raise jobs.Failure("agent_answer_failed", "the question is gone")
    about = None
    if message.about:
        try:
            about = resolve(message.about)
        except AboutGone:
            raise jobs.Failure("agent_answer_gone", f"{message.about} is gone") from None
    # The other chips: one that is gone meanwhile is left out, not a failure.
    also = []
    for item in message.also:
        try:
            also.append(resolve(item["about"]))
        except AboutGone:
            also.append(None)
    try:
        found = asyncio.run(_ask(job, message, about, also))
    except platform.AgentError as e:
        word = "agent_answer_busy" if e.status == 429 else "agent_answer_failed"
        raise jobs.Failure(word, str(e)) from None
    if found is None or queue.cancel_requested(job.id):
        return f"{message.agent} answered after the question was cancelled: not kept"
    if found.status != "completed" or found.answer is None:
        raise jobs.Failure("agent_answer_failed", f"the run {found.status}: {found.error or ''}")
    got = found.answer
    with platform.connect() as conn:
        conn.execute(
            "UPDATE kit_agent_messages SET answer = %s, answered_at = now(), conversation = %s,"
            " run = %s, questions = %s::jsonb WHERE id = %s",
            (
                got.output[:ANSWER_MAX],
                got.conversation or found.conversation,
                got.run,
                json.dumps(got.questions) if got.questions else None,
                message.id,
            ),
        )
    return f"{message.agent} answered"


def ask_kind() -> Kind:
    """The kit's kind ``agent_ask``: one step the lead agent does, no files."""
    from nexpatch_app import jobs

    step = jobs.Step(ASK_STEP, run=_answer, executor="kit", agent=True)
    return jobs.Kind("Question", (step,), files=False)


# --- the answer as safe HTML (D409) ------------------------------------------------------------

_MARKDOWN: list[Any] = []


def _safe_link(url: str) -> bool:
    """Links only to https and to the app's own paths (D409)."""
    url = url.strip()
    if url.startswith("/"):
        return not url.startswith("//") and "\\" not in url
    if url.startswith("#"):
        return True
    return url.lower().startswith("https://")


def _markdown() -> Any:
    if not _MARKDOWN:
        from markdown_it import MarkdownIt

        md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False})
        md.enable(["table", "strikethrough"])
        md.disable(["image", "html_block", "html_inline"])
        md.validateLink = _safe_link

        def link_open(self, tokens, idx, options, env):
            token = tokens[idx]
            if (token.attrGet("href") or "").lower().startswith("https://"):
                token.attrSet("rel", "noopener noreferrer")
                token.attrSet("target", "_blank")
            return self.renderToken(tokens, idx, options, env)

        # A heading in an answer is a strong line: the page has its own (N2).
        def heading_open(self, tokens, idx, options, env):
            return '<p class="np-agent-h">'

        def heading_close(self, tokens, idx, options, env):
            return "</p>\n"

        md.add_render_rule("link_open", link_open)
        md.add_render_rule("heading_open", heading_open)
        md.add_render_rule("heading_close", heading_close)
        _MARKDOWN.append(md)
    return _MARKDOWN[0]


def answer_html(text: str | None) -> Markup:
    """An answer's Markdown as HTML that is safe to show: no HTML of its own,
    no pictures, links only to https and the app's paths, headings as strong
    lines (plan 057, D409)."""
    from markupsafe import Markup

    if not text:
        return Markup("")
    return Markup(_markdown().render(text[:ANSWER_MAX]))  # noqa: S704 - html off, links checked


# --- the pages' part ---------------------------------------------------------------------


def back_path(value: object, request: Any = None) -> str:
    """Where a form goes back to: ``value`` when it is a path of the app,
    else the referring page's path on this host, else ``/``; without the
    panel's problem parameter and any fragment."""
    found = _path(value) if isinstance(value, str) else None
    if found is None and request is not None:
        referer = urlsplit(request.headers.get("referer", ""))
        if referer.netloc and referer.netloc == request.headers.get("host", ""):
            found = _path(referer.path + (f"?{referer.query}" if referer.query else ""))
    parts = urlsplit(found or "/")
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != ERROR_PARAM]
    return parts.path + (f"?{urlencode(query)}" if query else "")


def _with_problem(back: str, problem: str) -> str:
    joiner = "&" if "?" in back else "?"
    return f"{back}{joiner}{ERROR_PARAM}={problem}#{ANCHOR}"


@dataclass(frozen=True)
class AskKit:
    """What the macros ``ask_form`` and ``ask_button`` need: the lead agent
    (None: no form), whether the kit's routes are there, where to go back,
    and a problem of the last ask (a key of ``ERRORS``)."""

    lead: Agent | None
    on: bool
    back: str
    problem: str | None
    ask_path: str = ASK_PATH
    cancel_path: str = CANCEL_PATH
    send_path: str = SEND_PATH
    # Files in the window (agent_attach): where they go, what the input takes.
    attach_url: str = ""
    attach_accept: str = ""


# How much of an item's note the window shows (a few paragraphs).
NOTE_MAX = 4000


@dataclass(frozen=True)
class Tile:
    """A start tile of the window: its words, what it asks, its icon."""

    label: str
    ask: str
    icon: str


@dataclass(frozen=True)
class Window:
    """What the macro ``agent_window`` draws (plan 057, D405)."""

    agent: Agent
    others: list[Agent]
    now: AgentNow
    tiles: list[Tile]
    greeting: str
    lead_line: str
    about: str | None
    page_title: str | None
    page_path: str | None
    kit: AskKit
    # [agent] waits = false: no "Waits for you" in the window on any page.
    show_waits: bool = True
    # {% block agent_note %}: the lead agent's note on the page's item.
    note: str = ""

    @property
    def state(self) -> str:
        if self.now.waiting:
            return "needs"
        return "working" if self.now.working else "idle"

    @property
    def waits_shown(self) -> list[Waiting]:
        return self.now.waiting[:WAITS_SHOWN]

    @property
    def waits_more(self) -> list[Waiting]:
        return self.now.waiting[WAITS_SHOWN:]


def _request_back(ctx: Mapping[str, Any]) -> tuple[str, str | None]:
    request = ctx.get("request")
    if request is None:
        return "/", None
    url = request.url
    back = back_path(url.path + (f"?{url.query}" if url.query else ""))
    problem = request.query_params.get(ERROR_PARAM)
    return back, problem if problem in ERRORS else None


def _who(ctx: Mapping[str, Any]) -> str | None:
    user = ctx.get("user")
    return getattr(user, "display", None) or None


def first_name(user: Any) -> str:
    """How the window greets a person: the first word of their name, else of
    their address before the @ (``anna.berg@`` → Anna); "" for nobody."""
    if user is None:
        return ""
    name = getattr(user, "name", "") or ""
    if not name or "@" in name:
        name = (getattr(user, "email", "") or name).split("@")[0].replace(".", " ")
    first = re.split(r"[\s._-]+", name.strip())[0] if name.strip() else ""
    return first[:1].upper() + first[1:40] if first else ""


def tiles(cfg: Any, say: Any, agent: Agent, page_title: str | None, page_path: str | None):
    """The window's start tiles: the app's ``[[agent.start]]``, then the
    kit's "What am I looking at?" with the page (D408)."""
    page = page_title or page_path or ""
    found: list[Tile] = []
    start = cfg.agent.start if cfg and cfg.agent else ()
    for tile in start:
        label, asked = say.get(tile.label, ""), say.get(tile.ask, "")
        if not label or not asked:
            continue
        found.append(
            Tile(
                label=_named(label, agent),
                ask=_named(asked, agent).replace("{page}", page),
                icon=tile.icon or "sparkles",
            )
        )
    if page:
        found.append(
            Tile(
                label=_named(say["agent_tile_page"], agent),
                ask=say["agent_tile_page_ask"]
                .replace("{page}", page)
                .replace("{path}", page_path or "/"),
                icon="eye",
            )
        )
    return found


def install(templates: Jinja2Templates, app_words: Any = None) -> None:
    """Put ``agent_window_data(about)``, ``agent_panel_data(about)``,
    ``agent_kit()`` and the filter ``answer_html`` into ``templates`` for
    ``nexpatch/agent.html`` (design.templates calls it). The window draws
    only with ``[agent] panel = true`` and an agent in ``NEXPATCH_AGENTS``."""
    from jinja2 import pass_context

    from nexpatch_app import frame

    cfg = frame._app_config()
    on = bool(cfg and appconfig.window_on(cfg))
    say = _words(app_words)

    @pass_context
    def agent_kit(ctx: Any) -> AskKit:
        back, problem = _request_back(ctx)
        allowed = on and _roles.person_may(ctx.get("user"), _roles.WINDOW)
        return AskKit(
            lead=lead_agent(),
            on=allowed,
            back=back,
            problem=problem,
            attach_url=_ATTACH.get("url", ""),
            attach_accept=_ATTACH.get("accept", ""),
        )

    @pass_context
    def agent_window_data(
        ctx: Any, about: str | None = None, page_title: str | None = None, note: str | None = None
    ) -> Window | None:
        found = agents()
        if not on or not found or not _roles.person_may(ctx.get("user"), _roles.WINDOW):
            return None
        request = ctx.get("request")
        if not about and request is not None:
            # with_agent(about) of plan 051 noted the page's item.
            about = getattr(request.state, "np_agent_about", None)
        about = about if about and ABOUT_RE.match(about) else None
        cache = getattr(getattr(request, "state", None), "np_agent_windows", None)
        if cache is None and request is not None:
            cache = request.state.np_agent_windows = {}
        key = (about, page_title, note)
        if cache is not None and key in cache:
            return cache[key]
        made = _window(ctx, found, about, page_title, note)
        if cache is not None:
            cache[key] = made
        return made

    def _window(
        ctx: Any, found: list[Agent], about: str | None, title: str | None, note: str | None
    ) -> Window:
        back, problem = _request_back(ctx)
        lead = found[0]
        request = ctx.get("request")
        page_title, page_path = page_of(title, request.url.path if request is not None else None)
        person = first_name(ctx.get("user"))
        greeting = say["agent_greeting_named" if person else "agent_greeting"]
        return Window(
            agent=lead,
            others=found[1:],
            now=agent_now(words=say, viewer=ctx.get("user"))
            if _has_state()
            else AgentNow(lead, [], []),
            tiles=tiles(cfg, say, lead, page_title, page_path),
            greeting=greeting.replace("{person}", person).replace("{agent}", lead.name),
            lead_line=_named(say["agent_lead_line"], lead),
            about=about,
            page_title=page_title,
            page_path=page_path,
            kit=AskKit(
                lead=lead,
                on=on,
                back=back,
                problem=problem,
                attach_url=_ATTACH.get("url", ""),
                attach_accept=_ATTACH.get("accept", ""),
            ),
            show_waits=not (cfg and cfg.agent and cfg.agent.waits is False),
            note=(note or "").strip()[:NOTE_MAX],
        )

    def _has_state() -> bool:
        """What waits and what runs shows only in an app that has them: a
        state (``[agent] state``, ``@platform.state``) or jobs of its own."""
        from nexpatch_app import agent as face
        from nexpatch_app import jobs

        return bool(
            (cfg and cfg.agent and cfg.agent.state) or face._registry.get("state") or jobs.kinds()
        )

    @pass_context
    def agent_panel_data(ctx: Any, about: str | None = None) -> Window | None:
        """Plan 051's name: the window's data (the panel is the window now)."""
        return agent_window_data(ctx, about)

    @pass_context
    def agent_note_about(ctx: Any, about: str | None, waits: bool = True) -> str:
        """with_agent(about, waits): the item goes to the window base.html
        draws; waits=False (a page that lists what waits itself) leaves the
        waiting items out of the window's strip."""
        request = ctx.get("request")
        if request is not None:
            if about and ABOUT_RE.match(about):
                request.state.np_agent_about = about
            if waits is False:
                request.state.np_agent_waits = False
        return ""

    def agent_blob(agent: Agent, thinking: bool = False) -> Markup:
        """The face AgenticOS draws for an agent, as inline SVG (plan 057)."""
        from markupsafe import Markup

        from nexpatch_app import faces

        return Markup(faces.face_svg(agent.face_seed, agent.color, thinking=thinking))  # noqa: S704

    templates.env.globals["agent_blob"] = agent_blob
    templates.env.globals["agent_note_about"] = agent_note_about
    templates.env.globals["agent_kit"] = agent_kit
    templates.env.globals["agent_window_data"] = agent_window_data
    templates.env.globals["agent_panel_data"] = agent_panel_data
    templates.env.filters["answer_html"] = answer_html


# --- the routes ------------------------------------------------------------------------------


def _wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


def _uuid(value: object) -> UUID | None:
    try:
        return UUID(str(value or ""))
    except ValueError:
        return None


def _sse(name: str, data: Mapping[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def mount(app: FastAPI, config: appconfig.AppConfig, words: Any = None) -> None:
    """Add the agent window's routes under ``/_kit/agent`` and register the
    kit's job ``agent_ask`` (``[agent] panel = true``; ``platform.setup``
    calls it). Every form's POST answers 303 (N5); the window's script asks
    for JSON instead."""
    from nexpatch_app import design, jobs, pages, platform

    jobs.register_kit(ASK_KIND, ask_kind())
    _APP_WORDS[:] = [words]
    made: list[Any] = []

    def kit_templates() -> Any:
        if not made:
            made.append(design.templates(design.TEMPLATES_DIR, words))
        return made[0]

    def fragment(request: Request, source: str, **context: Any) -> str:
        user = platform.current_user(request)
        template = kit_templates().env.from_string(
            '{% from "nexpatch/agent.html" import thread_items, conversation_items,'
            " message_items, history_items with context %}" + source
        )
        return template.render(
            request=request, user=user, who=user.display if user else None, **context
        )

    def signed_in(request: Request) -> platform.User:
        user = platform.current_user(request)
        if user is None:
            raise platform.PageError(401)
        return user

    def may_ask(request: Request) -> platform.User:
        """Signed in and, in an app with roles, with ``[agent] role``."""
        user = signed_in(request)
        if _roles.refuse_person(user, _roles.WINDOW, telemetry.route_of(request.scope)):
            raise platform.PageError(403)
        return user

    def refused(request: Request, problem: str, where: str, status: int = 400):
        if _wants_json(request):
            lead = lead_agent()
            text = _words(words)[f"agent_ask_error_{problem}"]
            return JSONResponse({"error": problem, "text": _named(text, lead)}, status_code=status)
        return RedirectResponse(_with_problem(where, problem), status_code=303)

    def sent(request: Request, done: Sent, back: str):
        if _wants_json(request):
            message = get_message(done.message)
            return JSONResponse(
                {
                    "message": str(done.message),
                    "conversation": str(done.conversation),
                    "events": EVENTS_PATH.format(message_id=done.message),
                    "html": fragment(request, "{{ message_items([m], who) }}", m=message),
                }
            )
        return RedirectResponse(
            f"{PAGE_PATH}?{urlencode({'c': str(done.conversation), 'back': back})}#np-agent-msgs",
            status_code=303,
        )

    async def send_route(request: Request):
        user = may_ask(request)
        await ready()
        body = await request.body()
        if len(body) > platform.FORM_LIMIT:
            raise platform.PageError(413)
        # Every "about" of the composer's chips (2026-12-22): the first is the
        # message's item, the others come with it.
        lists = await _form_lists(request, body)
        form = {k: _first(v) for k, v in lists.items()}
        abouts = lists.get("about") or []
        abouts = [
            a.strip() for a in (abouts if isinstance(abouts, list) else [abouts]) if a.strip()
        ]
        back = back_path(form.get("back"), request)
        about = abouts[0] if abouts else None
        conversation = _uuid(form.get("conversation")) if form.get("conversation") else None
        here = f"{PAGE_PATH}?{urlencode({'c': str(conversation)} if conversation else {})}"
        page = page_of(form.get("page_title"), form.get("page_path"))
        try:
            done = await run_in_threadpool(
                lambda: send(
                    form.get("text") or "",
                    user.display,
                    conversation=conversation,
                    about=about,
                    page=page,
                    also=abouts[1:],
                )
            )
        except ValueError as e:
            return refused(request, str(e), here)
        except (NoAgent, platform.PlatformError):
            return refused(request, "none", here, 409)
        except (AboutGone, ConversationGone):
            return refused(request, "gone", here, 404)
        except TooManyOpen:
            return refused(request, "busy", here, 429)
        return await run_in_threadpool(sent, request, done, back)

    async def ask_route(request: Request):
        """Plan 051's ask (``ask_form``, ``ask_button``): a new conversation."""
        user = may_ask(request)
        await ready()
        form = await platform.read_form(request)
        back = back_path(form.get("back"), request)
        about = (form.get("about") or "").strip() or None
        page = page_of(form.get("page_title"), form.get("page_path") or back.split("?")[0])
        try:
            done = await run_in_threadpool(
                lambda: send(form.get("text") or "", user.display, about=about, page=page)
            )
        except ValueError as e:
            return refused(request, str(e), back)
        except (NoAgent, platform.PlatformError):
            return refused(request, "none", back, 409)
        except AboutGone:
            return refused(request, "gone", back, 404)
        except TooManyOpen:
            return refused(request, "busy", back, 429)
        return await run_in_threadpool(sent, request, done, back)

    async def answer_route(request: Request):
        user = may_ask(request)
        await ready()
        body = await request.body()
        if len(body) > platform.FORM_LIMIT:
            raise platform.PageError(413)
        form = await _form_lists(request, body)
        back = back_path(_first(form.get("back")), request)
        message_id = _uuid(_first(form.get("message")))
        if message_id is None:
            raise platform.PageError(404)
        here = PAGE_PATH
        try:
            done = await run_in_threadpool(answer, message_id, user.display, form)
        except ValueError as e:
            return refused(request, str(e), here)
        except ConversationGone:
            raise platform.PageError(404) from None
        except (NoAgent, platform.PlatformError):
            return refused(request, "none", here, 409)
        except AboutGone:
            return refused(request, "gone", here, 404)
        except TooManyOpen:
            return refused(request, "busy", here, 429)
        return await run_in_threadpool(sent, request, done, back)

    async def cancel_route(request: Request):
        user = may_ask(request)
        form = await platform.read_form(request)
        back = back_path(form.get("back"), request)
        message_id = _uuid(form.get("message"))
        if message_id is None:
            raise platform.PageError(404)
        message = await run_in_threadpool(get_message, message_id)
        if message is None:
            raise platform.PageError(404)
        if message.who != user.display:
            raise platform.PageError(403, "agent_cancel_not_yours")
        if message.job_id is not None:
            # A second click, or one after the answer: nothing changes (N5).
            await run_in_threadpool(jobs.cancel, message.job_id)
        if _wants_json(request):
            return JSONResponse({"message": str(message_id), "cancelled": True})
        if message.conversation_id:
            query = urlencode({"c": str(message.conversation_id), "back": back})
            return RedirectResponse(f"{PAGE_PATH}?{query}#np-agent-msgs", status_code=303)
        return RedirectResponse(f"{back}#{ANCHOR}", status_code=303)

    async def now_route(request: Request):
        """The window's status line and activity as they are now (2026-12-22),
        for agent.js to swap in while the window is open."""
        user = may_ask(request)

        def draw() -> str:
            template = kit_templates().env.from_string(
                '{% from "nexpatch/agent.html" import agent_now_parts with context %}'
                "{{ agent_now_parts() }}"
            )
            return template.render(request=request, user=user, who=user.display)

        return HTMLResponse(await run_in_threadpool(draw), headers={"Cache-Control": "no-store"})

    async def thread_route(request: Request, about: str | None = None, format: str = ""):
        may_ask(request)
        about = about if about and ABOUT_RE.match(about) else None
        found = await run_in_threadpool(thread, about)
        if format == "json" or _wants_json(request):
            lead = lead_agent()
            return JSONResponse(
                {
                    "agent": lead.name if lead else None,
                    "about": about,
                    "pending": any(m.state == "pending" for m in found),
                    "messages": [m.as_json() for m in found],
                }
            )
        return HTMLResponse(
            fragment(
                request, "{{ thread_items(messages, who, about) }}", messages=found, about=about
            )
        )

    async def conversations_route(request: Request, format: str = ""):
        user = may_ask(request)
        await ready()
        found = await run_in_threadpool(conversations, user.display)
        if format == "json" or _wants_json(request):
            return JSONResponse(
                {
                    "conversations": [
                        {
                            "id": str(c.id),
                            "title": c.title,
                            "agent": c.agent,
                            "updated_at": c.updated_at.isoformat(),
                        }
                        for c in found
                    ]
                }
            )
        return HTMLResponse(fragment(request, "{{ history_items(found) }}", found=found))

    async def conversation_route(request: Request, conversation_id: str, format: str = ""):
        user = may_ask(request)
        await ready()
        cid = _uuid(conversation_id)
        found = await run_in_threadpool(get_conversation, cid, user.display) if cid else None
        if found is None:
            raise platform.PageError(404)
        listed = await run_in_threadpool(messages, found.id)
        if format == "json" or _wants_json(request):
            return JSONResponse(
                {
                    "conversation": str(found.id),
                    "title": found.title,
                    "pending": [str(m.id) for m in listed if m.state == "pending"],
                    "messages": [m.as_json() for m in listed],
                }
            )
        return HTMLResponse(
            fragment(request, "{{ conversation_items(listed, who) }}", listed=listed)
        )

    async def own_message(request: Request, message_id: str) -> Message:
        user = may_ask(request)
        await ready()
        mid = _uuid(message_id)
        found = await run_in_threadpool(get_message, mid) if mid else None
        if found is None or found.who != user.display or found.conversation_id is None:
            raise platform.PageError(404)
        return found

    async def message_route(request: Request, message_id: str):
        found = await own_message(request, message_id)
        response = HTMLResponse(fragment(request, "{{ message_items([m], who) }}", m=found))
        response.headers["X-NP-State"] = found.state
        return response

    async def events_route(request: Request, message_id: str):
        """The browser's stream of one message (plan 057, D407): ``text``
        and ``step`` while the agent writes, then ``done`` with the message
        as the window shows it (the job's saved answer, made safe), or
        ``wait`` when this stream ends before (the script then polls)."""
        found = await own_message(request, message_id)

        async def stream():
            started = asyncio.get_running_loop().time()
            limit = started + STREAM_SECONDS
            current = found
            shown_done = False

            def done_event(message: Message) -> str:
                return _sse(
                    "done",
                    {
                        "state": message.state,
                        "html": fragment(request, "{{ message_items([m], who) }}", m=message),
                    },
                )

            # Wait for the job to start the run (the request's handle).
            while current.state == "pending" and not current.request:
                if await request.is_disconnected() or asyncio.get_running_loop().time() > limit:
                    return
                await asyncio.sleep(STREAM_WAIT_SECONDS)
                current = await run_in_threadpool(get_message, current.id) or current
            if current.state != "pending":
                yield done_event(current)
                return
            yield ": following\n\n"
            last: str | None = None
            known: dict[str, dict[str, Any]] = {}
            quick = 0
            # The relay ends a stream after 60 s of silence (a delegate works
            # without frames) and after 15 minutes: resume after the last event.
            while not shown_done and asyncio.get_running_loop().time() < limit:
                began, seen = asyncio.get_running_loop().time(), 0
                events = platform.agent_events(
                    current.request, last_event_id=last, transport=TRANSPORT
                ).__aiter__()
                task = None
                try:
                    while True:
                        # Wait for the next event without cancelling it: a
                        # quiet agent gets a keep-alive line every 15 s.
                        task = asyncio.ensure_future(events.__anext__())
                        while not task.done():
                            await asyncio.wait({task}, timeout=KEEP_ALIVE)
                            if not task.done():
                                if await request.is_disconnected():
                                    return
                                yield ": still here\n\n"
                        try:
                            event = task.result()
                        except StopAsyncIteration:
                            break
                        seen += 1
                        last = event.id or last
                        if event.kind == "text":
                            delta = event.data.get("delta")
                            if isinstance(delta, str) and delta:
                                yield _sse("text", {"delta": delta[:20000]})
                        elif event.kind == "rewind":
                            length = event.data.get("length")
                            if isinstance(length, int) and length >= 0:
                                yield _sse("rewind", {"length": length})
                        elif event.kind == "step":
                            step = _step(event.data, known, words)
                            if step:
                                known[step["id"]] = step
                                yield _sse("step", {k: step[k] for k in ("id", "name", "state")})
                        elif event.kind == "done":
                            shown_done = True
                            break
                except platform.AgentError:
                    break  # no stream (404, 429) or a refusal: the saved answer comes below
                finally:
                    if task is not None and not task.done():
                        task.cancel()
                        with contextlib.suppress(BaseException):
                            await task
                    with contextlib.suppress(RuntimeError):
                        await events.aclose()
                if await request.is_disconnected():
                    return
                quick = (
                    quick + 1
                    if seen == 0 and (asyncio.get_running_loop().time() - began < QUICK_END)
                    else 0
                )
                if quick >= 2:
                    break
                current = await run_in_threadpool(get_message, current.id) or current
                if current.state != "pending":
                    break
            # The job keeps the answer: wait for it (a poll of the app's own database).
            every = STREAM_WAIT_SECONDS if shown_done else POLL_PAGE_SECONDS
            while asyncio.get_running_loop().time() < limit:
                current = await run_in_threadpool(get_message, current.id) or current
                if current.state != "pending":
                    yield done_event(current)
                    return
                if await request.is_disconnected():
                    return
                yield ": waiting\n\n"
                await asyncio.sleep(every)
            yield _sse("wait", {})

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    async def face_route(request: Request, face: str):
        """An agent's face (plan 057): its uploaded picture through the relay
        when it has one, else the blob AgenticOS draws; an hour in the cache."""
        import time

        from fastapi.responses import Response

        from nexpatch_app import faces

        signed_in(request)
        agent = next((a for a in agents() if a.face_seed == face), None)
        if agent is None:
            raise platform.PageError(404)
        headers = {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}
        if agent.has_avatar:
            now = time.monotonic()
            kept = _AVATARS.get(face)
            if kept is None or now >= kept[0]:
                got = await platform.agent_avatar(agent.listed or agent.name, transport=TRANSPORT)
                kept = (now + AVATAR_SECONDS, *(got or (None, None)))
                _AVATARS[face] = kept
            if kept[1] is not None:
                return Response(kept[1], media_type=kept[2], headers=headers)
        svg = faces.blob_svg(agent.face_seed, agent.color, background=False, motion=False)
        return Response(svg, media_type="image/svg+xml", headers=headers)

    async def page_route(request: Request, c: str = "", back: str = "", new: str = ""):
        """The window as a page: without a script, and as a link to share
        with oneself (a phone opens it full size)."""
        user = may_ask(request)
        await ready()
        listed: list[Conversation] = await run_in_threadpool(conversations, user.display)
        current = None
        cid = _uuid(c) if c and not new else None
        if cid:
            current = await run_in_threadpool(get_conversation, cid, user.display)
            if current is None:
                raise platform.PageError(404)
        shown = await run_in_threadpool(messages, current.id) if current else []
        return pages.render(
            kit_templates(),
            request,
            "nexpatch/agent_page.html",
            user=user,
            listed=listed,
            current=current,
            shown=shown,
            back_to=back_path(back) if back else "/",
            np_agent_page=True,
        )

    app.add_api_route(SEND_PATH, send_route, methods=["POST"], include_in_schema=False)
    app.add_api_route(NOW_PATH, now_route, methods=["GET"], include_in_schema=False)
    app.add_api_route(ASK_PATH, ask_route, methods=["POST"], include_in_schema=False)
    app.add_api_route(ANSWER_PATH, answer_route, methods=["POST"], include_in_schema=False)
    app.add_api_route(CANCEL_PATH, cancel_route, methods=["POST"], include_in_schema=False)
    app.add_api_route(THREAD_PATH, thread_route, methods=["GET"], include_in_schema=False)
    app.add_api_route(
        CONVERSATIONS_PATH, conversations_route, methods=["GET"], include_in_schema=False
    )
    app.add_api_route(
        CONVERSATION_PATH, conversation_route, methods=["GET"], include_in_schema=False
    )
    app.add_api_route(MESSAGE_PATH, message_route, methods=["GET"], include_in_schema=False)
    app.add_api_route(EVENTS_PATH, events_route, methods=["GET"], include_in_schema=False)
    app.add_api_route(PAGE_PATH, page_route, methods=["GET"], include_in_schema=False)
    app.add_api_route(FACE_PATH, face_route, methods=["GET"], include_in_schema=False)


# The window looks after itself (plan 057): its tables on the first page or
# request that needs them, and a loop for the kit's jobs on the window's first
# request, in an app with or without a Worker of its own. Tests turn the loop
# off (testing.clean_environment) and run the jobs.
KIT_LOOP = True
_MIGRATED: list[bool] = []


def _make_tables() -> None:
    """The kit's job tables, made once per process; a failure is logged."""
    from nexpatch_app import jobs, platform

    if _MIGRATED or not platform.has_database():
        return
    try:
        with platform.connect() as conn:
            jobs.migrate(conn)
    except Exception as e:  # noqa: BLE001 - the caller says what is missing
        log.warning("the agent window's tables could not be made (%s)", type(e).__name__)
    else:
        _MIGRATED.append(True)


async def ready() -> None:
    from nexpatch_app.jobs import worker

    if not _MIGRATED:
        await run_in_threadpool(_make_tables)
    if KIT_LOOP and _MIGRATED and not worker.kit_loop_running():
        worker.start_kit_loop()


def _first(value: Any) -> str:
    if isinstance(value, list):
        return value[0] if value else ""
    return value or ""


async def _form_lists(request: Request, body: bytes) -> dict[str, Any]:
    """A posted form with every value of a field (a question's choices): a
    list where a field comes more than once. Same origin and type rules as
    ``platform.read_form``."""
    from urllib.parse import parse_qs

    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host", ""):
        raise HTTPException(status_code=403, detail="Cross-site form post refused")
    content_type = request.headers.get("content-type", "").split(";")[0].strip()
    if content_type != "application/x-www-form-urlencoded":
        raise HTTPException(status_code=415, detail="Send an HTML form")
    fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {k: (v if len(v) > 1 else v[0]) for k, v in fields.items()}
