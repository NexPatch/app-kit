"""The agent in the app (NexPatch/infra plan 051, D368): the app's lead agent
on its pages, beside the work. Who it is, what it does right now, what waits
for a person, and a box to ask it. ``platform`` re-exports the helpers.

| In app.toml | The kit adds | In the app |
|---|---|---|
| ``[agent] panel = true`` (with ``state = true``; needs ``agents`` and ``database``) | ``POST /_kit/agent/ask``, ``POST /_kit/agent/cancel``, ``GET /_kit/agent/thread``; the kit job ``agent_ask``; the table ``kit_agent_messages`` (``jobs.migrate``) | the macros of ``nexpatch/agent.html``; ``@platform.agent_about("post")`` for its items; ``Step(..., agent=True)`` for the steps the agent does; a ``jobs.Worker`` |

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

**Ask** becomes a kit job ``agent_ask``: the worker calls
``platform.run_agent(<lead's name>, prompt, conversation=..., user=<who asked>)``
through the relay (plan 032). The run goes as the app's non-person account
(D222), so the prompt and ``user`` name the person until the relay knows the
person (D362). It continues the item's conversation (``About.conversation``,
D226), else the thread the kit keeps per item, and one for the app. The
answer shows in the panel; anything the agent changes goes through the app's
own tools (D345).

The thread is the app's, seen by everyone who may open the app (D350):
nothing about people in it but who asked, and the panel says so.

Needs the ``web`` extra, the app's database and the kit's job worker.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import datetime as dt
import inspect
import json
import logging
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from nexpatch_app import config as appconfig

if TYPE_CHECKING:
    from fastapi.templating import Jinja2Templates

    from nexpatch_app.jobs.queue import Job
    from nexpatch_app.jobs.steps import Kind

log = logging.getLogger("nexpatch_app.panel")

AGENTS_ENV = "NEXPATCH_AGENTS"
AGENTS_MAX = 10
ASK_PATH = "/_kit/agent/ask"
CANCEL_PATH = "/_kit/agent/cancel"
THREAD_PATH = "/_kit/agent/thread"
# The kit's kind of job for a question, and its one step.
ASK_KIND = "agent_ask"
ASK_STEP = "agent_answer"
TEXT_MAX = 2000
CONTEXT_MAX = 8000
ANSWER_MAX = 20000
TITLE_MAX = 120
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
    lead = next((a for a in found if a.lead), found[0])
    return [replace(lead, lead=True), *(replace(a, lead=False) for a in found if a is not lead)]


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
        doing = _named(say.get(f"step_{step.name}", ""), lead)
        if doing:
            line = say["agent_now_for"].replace("{step}", doing) if title else doing
        else:
            title = title or kind.title
            line = _named(say["agent_now_works"], lead)
        before, _, after = line.partition("{title}") if title else (line, "", "")
        found.append(
            Work(job.id, job.kind, step.name, before, title, after, href, _started(current, job))
        )
        if len(found) >= limit:
            break
    return found


def _waiting(say) -> list[Waiting]:
    from nexpatch_app import agent as face
    from nexpatch_app import jobs, pages
    from nexpatch_app.jobs import queue

    own = face._registry.get("state")
    if own is not None:
        result = _sync(own())
        state = result if isinstance(result, face.State) else face.State.model_validate(result)
        return _with_extra(
            [Waiting(a.title, a.why, a.href, a.since, a.kind) for a in state.attention]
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
    return _with_extra(items)


def _with_extra(items: list[Waiting]) -> list[Waiting]:
    """``items`` with the app's ``@platform.state_extra`` (app-kit#145):
    needing a person first, failed after, at most the state's limit. A broken
    extra is logged and left out: the panel is part of every page."""
    from nexpatch_app import agent as face

    fn = face._registry.get("state_extra")
    if fn is not None:
        try:
            extra = face._as_extra(_sync(fn()))
        except Exception:  # noqa: BLE001 - never break the page for the panel
            log.exception("state_extra failed; the panel shows the state without it")
        else:
            items = items + [
                Waiting(a.title, a.why, a.href, a.since, a.kind) for a in extra.attention
            ]
    ordered = [w for w in items if w.state != "failed"] + [w for w in items if w.state == "failed"]
    return ordered[: appconfig.STATE_ATTENTION_MAX]


def agent_now(*, words: Any = None, limit: int = NOW_LIMIT) -> AgentNow:
    """What the lead agent does right now and what waits for a person.

    ``working``: the app's running jobs whose current step has ``agent=True``,
    at most ``limit``, the latest first, in the step's words (``step_<name>``
    of ``words``, the app's ``WORDS``). ``waiting``: the attention of the
    app's ``@platform.state``, else its jobs waiting for review, then those
    that failed in the last 24 hours. Empty without a database; a database
    error is logged, never raised (the panel is part of every page)."""
    from nexpatch_app import platform

    lead = lead_agent()
    if not platform.has_database():
        return AgentNow(lead, [], [])
    say = _words(words)
    working: list[Work] = []
    waiting: list[Waiting] = []
    try:
        working = _working(lead, say, limit)
        waiting = _waiting(say)
    except Exception as e:  # the panel never breaks the page it sits on
        log.warning("the agent panel could not read the jobs (%s)", type(e).__name__)
    return AgentNow(lead, working, waiting)


# --- the thread ---------------------------------------------------------------------


@dataclass(frozen=True)
class Message:
    """A question in the thread and its answer. ``state``: ``pending``
    (the agent works on it), ``answered``, ``failed`` (``failure`` is the
    word a person reads) or ``cancelled``."""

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

    @property
    def state(self) -> str:
        if self.answer is not None:
            return "answered"
        if self.job_state == "cancelled" or self.stopping:
            return "cancelled"
        if self.job_state in ("queued", "running"):
            return "pending"
        return "failed"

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
        }


_MESSAGE_SQL = (
    "SELECT m.id, m.created_at, m.who, m.text, m.agent, m.about, m.about_title,"
    " m.about_href, m.answer, m.answered_at, m.job_id, j.state AS job_state,"
    " j.failure, j.state = 'running' AND j.cancel_requested_at IS NOT NULL AS stopping"
    " FROM kit_agent_messages m LEFT JOIN jobs j ON j.id = m.job_id"
)


def _message(row: Mapping[str, Any]) -> Message:
    return Message(**{**row, "stopping": bool(row.get("stopping"))})


def thread(about: str | None = None, *, limit: int = THREAD_LIMIT) -> list[Message]:
    """The thread, newest first: every question of the app, or with
    ``about`` only those about that item."""
    from psycopg.rows import dict_row

    from nexpatch_app import platform

    with platform.connect() as conn:
        rows = (
            conn.cursor(row_factory=dict_row)
            .execute(
                _MESSAGE_SQL + " WHERE (%s::text IS NULL OR m.about = %s)"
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


class NoAgent(RuntimeError):
    """The app runs no agent (``NEXPATCH_AGENTS`` is empty)."""


class TooManyOpen(RuntimeError):
    """The person has ``OPEN_MAX`` questions the agent still works on."""


def ask(text: str, who: str, about: str | None = None) -> UUID:
    """Queue a question to the lead agent from ``who`` (the signed-in
    person, never a form's field), about an item or not; the message's id.
    Raises ``ValueError`` (empty, too long), ``NoAgent``, ``AboutGone`` and
    ``TooManyOpen``. The message and its job are written together."""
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
    message_id = uuid4()
    with platform.connect() as conn:
        open_ = conn.execute(
            "SELECT count(*) FROM kit_agent_messages m JOIN jobs j ON j.id = m.job_id"
            " WHERE m.who = %s AND j.state IN ('queued', 'running')",
            (who,),
        ).fetchone()[0]
        if open_ >= OPEN_MAX:
            raise TooManyOpen(who)
        job_id = queue.insert(ASK_KIND, {"message": str(message_id)}, [ASK_STEP], who, conn)
        conn.execute(
            "INSERT INTO kit_agent_messages"
            " (id, who, text, agent, about, about_title, about_href, job_id)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (message_id, who, text, lead.name, about, title, href, job_id),
        )
    log.info("a question to %s was queued", lead.name)
    return message_id


# --- the kit job that asks the agent -------------------------------------------------


def prompt(message: Message, about: About | None) -> str:
    """What the agent is asked: who asks in which app, about what, their
    words, the app's context, and how to answer."""
    from nexpatch_app import design, pages

    _, title = pages._identity()
    where = f'the app "{title}"' if title else "the app"
    on = (
        f", about {message.about_title or message.about} ({message.about})" if message.about else ""
    )
    lines = [f"{message.who} asks you in {where}, in its agent panel{on}:", "", message.text]
    if about and about.context.strip():
        lines += ["", "What the app knows about it:", about.context.strip()[:CONTEXT_MAX]]
    language = LANGUAGES.get(design.language(), "English")
    lines += [
        "",
        f"Answer in {language}, short and in plain text: it shows in a narrow panel beside "
        "the work. Change things only through the app's tools; what leaves our systems "
        "waits for a person.",
    ]
    return "\n".join(lines)


def _conversation(about: str | None, agent: str) -> str | None:
    """The conversation the kit keeps for an item (or the app's thread)."""
    from nexpatch_app import platform

    with platform.connect() as conn:
        row = conn.execute(
            "SELECT conversation FROM kit_agent_messages WHERE about IS NOT DISTINCT FROM %s"
            " AND agent = %s AND conversation IS NOT NULL"
            " ORDER BY answered_at DESC NULLS LAST LIMIT 1",
            (about, agent),
        ).fetchone()
    return row[0] if row else None


def _answer_text(answer: Any, agent: str) -> str:
    from nexpatch_app import pages

    text = answer.output
    questions = [str(q.get("question") or q.get("text") or "").strip() for q in answer.questions]
    questions = [q for q in questions if q]
    if questions:
        head = pages.Words()["agent_asks_back"].replace("{agent}", agent)
        text = "\n\n".join(p for p in (text, head, *(f"– {q}" for q in questions)) if p)
    return text[:ANSWER_MAX]


def _answer(job: Job, folder: object) -> str:
    """The step ``agent_answer``: ask the agent, keep its answer."""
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
    conversation = (about.conversation if about else None) or _conversation(
        message.about, message.agent
    )
    try:
        answer = asyncio.run(
            platform.run_agent(
                message.agent,
                prompt(message, about),
                conversation=conversation,
                user=message.who,
                idempotency_key=f"ask-{message.id}",
                timeout=ASK_TIMEOUT,
                poll=POLL_SECONDS,
                transport=TRANSPORT,
            )
        )
    except platform.AgentError as e:
        word = "agent_answer_busy" if e.status == 429 else "agent_answer_failed"
        raise jobs.Failure(word, str(e)) from None
    if queue.cancel_requested(job.id):
        return f"{message.agent} answered after the question was cancelled: not kept"
    with platform.connect() as conn:
        conn.execute(
            "UPDATE kit_agent_messages SET answer = %s, answered_at = now(), conversation = %s"
            " WHERE id = %s",
            (_answer_text(answer, message.agent), answer.conversation, message.id),
        )
    return f"{message.agent} answered"


def ask_kind() -> Kind:
    """The kit's kind ``agent_ask``: one step the lead agent does, no files."""
    from nexpatch_app import jobs

    step = jobs.Step(ASK_STEP, run=_answer, executor="kit", agent=True)
    return jobs.Kind("Question", (step,), files=False)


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


@dataclass(frozen=True)
class Panel:
    """What the macro ``agent_panel`` draws."""

    agent: Agent
    others: list[Agent]
    now: AgentNow
    thread: list[Message]
    about: str | None
    who: str | None
    kit: AskKit
    thread_url: str

    @property
    def pending(self) -> bool:
        return any(m.state == "pending" for m in self.thread)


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


def install(templates: Jinja2Templates, app_words: Any = None) -> None:
    """Put ``agent_panel_data(about)`` and ``agent_kit()`` into ``templates``
    for ``nexpatch/agent.html`` (design.templates calls it). The panel draws
    only with ``[agent] panel = true`` and an agent in ``NEXPATCH_AGENTS``."""
    from jinja2 import pass_context

    from nexpatch_app import frame, platform

    cfg = frame._app_config()
    on = bool(cfg and cfg.agent and cfg.agent.panel)
    say = _words(app_words)

    @pass_context
    def agent_kit(ctx: Any) -> AskKit:
        back, problem = _request_back(ctx)
        return AskKit(lead=lead_agent(), on=on, back=back, problem=problem)

    @pass_context
    def agent_panel_data(ctx: Any, about: str | None = None) -> Panel | None:
        found = agents()
        if not on or not found:
            return None
        about = about if about and ABOUT_RE.match(about) else None
        # Read once per page: the workspace layout draws the panel and its bar.
        request = ctx.get("request")
        cache = getattr(getattr(request, "state", None), "np_agent_panels", None)
        if cache is None and request is not None:
            cache = request.state.np_agent_panels = {}
        if cache is not None and about in cache:
            return cache[about]
        made = _panel(ctx, found, about)
        if cache is not None:
            cache[about] = made
        return made

    def _panel(ctx: Any, found: list[Agent], about: str | None) -> Panel:
        back, problem = _request_back(ctx)
        messages: list[Message] = []
        if platform.has_database():
            try:
                messages = thread(about)
            except Exception as e:  # the panel never breaks the page it sits on
                log.warning("the agent panel could not read its thread (%s)", type(e).__name__)
        query = f"?{urlencode({'about': about})}" if about else ""
        return Panel(
            agent=found[0],
            others=found[1:],
            now=agent_now(words=say),
            thread=messages,
            about=about,
            who=_who(ctx),
            kit=AskKit(lead=found[0], on=on, back=back, problem=problem),
            thread_url=THREAD_PATH + query,
        )

    templates.env.globals["agent_kit"] = agent_kit
    templates.env.globals["agent_panel_data"] = agent_panel_data


# --- the routes ------------------------------------------------------------------------------


def mount(app: FastAPI, config: appconfig.AppConfig, words: Any = None) -> None:
    """Add ``POST /_kit/agent/ask``, ``POST /_kit/agent/cancel`` and ``GET
    /_kit/agent/thread``, and register the kit's job ``agent_ask``
    (``[agent] panel = true``; ``platform.setup`` calls it). Every POST
    answers 303 back to the page it came from (N5)."""
    from nexpatch_app import design, jobs, platform

    jobs.register_kit(ASK_KIND, ask_kind())
    rendered: list[Any] = []

    def fragment(request: Request, messages: list[Message], about: str | None) -> str:
        if not rendered:
            rendered.append(
                design.templates(design.TEMPLATES_DIR, words).env.from_string(
                    '{% from "nexpatch/agent.html" import thread_items with context %}'
                    "{{ thread_items(messages, who, about) }}"
                )
            )
        user = platform.current_user(request)
        return rendered[0].render(
            request=request,
            user=user,
            who=user.display if user else None,
            messages=messages,
            about=about,
        )

    def signed_in(request: Request) -> platform.User:
        user = platform.current_user(request)
        if user is None:
            raise platform.PageError(401)
        return user

    async def ask_route(request: Request) -> RedirectResponse:
        user = signed_in(request)
        form = await platform.read_form(request)
        back = back_path(form.get("back"), request)
        about = (form.get("about") or "").strip() or None
        try:
            await run_in_threadpool(ask, form.get("text") or "", user.display, about)
        except ValueError as e:
            return RedirectResponse(_with_problem(back, str(e)), status_code=303)
        except (NoAgent, platform.PlatformError):
            # No agent, or no database for the thread: the app cannot ask yet.
            return RedirectResponse(_with_problem(back, "none"), status_code=303)
        except AboutGone:
            return RedirectResponse(_with_problem(back, "gone"), status_code=303)
        except TooManyOpen:
            return RedirectResponse(_with_problem(back, "busy"), status_code=303)
        return RedirectResponse(f"{back}#{ANCHOR}", status_code=303)

    async def cancel_route(request: Request) -> RedirectResponse:
        user = signed_in(request)
        form = await platform.read_form(request)
        back = back_path(form.get("back"), request)
        try:
            message_id = UUID(form.get("message") or "")
        except ValueError:
            raise platform.PageError(404) from None
        message = await run_in_threadpool(get_message, message_id)
        if message is None:
            raise platform.PageError(404)
        if message.who != user.display:
            raise platform.PageError(403, "agent_cancel_not_yours")
        if message.job_id is not None:
            # A second click, or one after the answer: nothing changes (N5).
            await run_in_threadpool(jobs.cancel, message.job_id)
        return RedirectResponse(f"{back}#{ANCHOR}", status_code=303)

    async def thread_route(request: Request, about: str | None = None, format: str = ""):
        signed_in(request)
        about = about if about and ABOUT_RE.match(about) else None
        messages = await run_in_threadpool(thread, about)
        if format == "json" or "application/json" in request.headers.get("accept", ""):
            lead = lead_agent()
            return JSONResponse(
                {
                    "agent": lead.name if lead else None,
                    "about": about,
                    "pending": any(m.state == "pending" for m in messages),
                    "messages": [m.as_json() for m in messages],
                }
            )
        return HTMLResponse(fragment(request, messages, about))

    app.add_api_route(ASK_PATH, ask_route, methods=["POST"], include_in_schema=False)
    app.add_api_route(CANCEL_PATH, cancel_route, methods=["POST"], include_in_schema=False)
    app.add_api_route(THREAD_PATH, thread_route, methods=["GET"], include_in_schema=False)
