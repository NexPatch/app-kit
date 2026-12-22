"""What the platform gives a container app, in one place.

apphost (NexPatch/infra plan 023) starts the app with environment variables
and files; the gate in front of it adds who is signed in as request headers.
Use these helpers instead of reading either directly.

| Helper | Needs (app.toml) | Reads |
|---|---|---|
| ``setup(app)`` | – | adds ``/_app/health/live``, ``/_app/health/ready``, ``/_app/metrics``, ``/_app/health/drain`` (with ``database``), ``/.well-known/nexpatch-app``, ``/_kit/``, ``/_brand/``, the security headers, the request metrics and JSON logs |
| ``add_check(name, fn, critical=True)`` | – | one more readiness check (``heartbeat_check`` for a worker) |
| ``metrics.counter/gauge/histogram(...)``, ``metrics.jobs()`` | – | the app's own ``app_*`` metrics; the jobs template's |
| ``request_id()`` | – | the current request's ``X-Request-Id`` |
| ``current_user(request)`` | – | ``X-Auth-Request-User``, ``-Email``, ``-Groups`` |
| ``roles_of(user)``, ``require_role("approver")``, ``may(user_or_call, "approver")``, ``need_role(call, "maker")``, ``role_info("approver")`` | ``[[role]]`` (plan 059) | the person's groups and ``NEXPATCH_ACCESS`` (``nexpatch_app.roles``) |
| ``database_url()``, ``connect()`` | ``database`` | the file ``DATABASE_URL_FILE`` names |
| ``data_dir()`` | ``volume`` | ``DATA_DIR`` |
| ``encrypt(data)``, ``decrypt(token)``, ``write_encrypted(path, data)``, ``read_encrypted(path)`` | ``volume``, the ``crypto`` extra | ``DATA_KEY_FILE`` (``nexpatch_app.crypto``) |
| ``llm_chat(messages)`` | ``model`` | ``LLM_BASE_URL``, ``LLM_API_KEY_FILE``, ``LLM_MODEL`` |
| ``run_agent(name, prompt)``, ``answer_agent(...)``, ``list_agents()``; ``start_agent``, ``agent_request``, ``agent_events`` (a run followed as it is written, plan 057) | ``agents`` | ``AGENTS_URL``, ``AGENTS_API_KEY_FILE`` |
| ``read_form(request)`` | – | a posted HTML form (no python-multipart needed) |
| ``@tool(name, description)``, ``ToolCall``, ``ToolError`` | contract 3, ``[[provides]]`` | the app's tools at ``/_app/tools`` (``nexpatch_app.tools``) |
| ``call_tool(app, tool, payload, user=None)`` | a grant ``uses`` in site.toml | ``TOOLS_URL``, ``TOOLS_API_KEY_FILE`` (else ``AGENTS_API_KEY_FILE``) |
| ``data_export(fn)``, ``data_delete(fn)`` | contract 3, ``[data] personal = true`` | the handlers of ``/_app/data/export`` and ``/_app/data/delete`` |
| ``@state``, ``State``, ``Attention`` | ``[agent] state = true`` (plan 049) | what ``/_app/state`` and the tool ``state`` answer (``nexpatch_app.agent``) |
| ``@state_extra``, ``Extra`` | ``[agent] state = true`` | items, counts and a phrase added to the state (default or ``@state``) and the agent panel, needing a person first, failed after (app-kit#145) |
| ``job_tool(name, description, Input)``, ``job_page(path)``, ``@job_result`` | ``[[provides]] job`` (plan 049) | a tool that queues a job and answers at once; ``job_status`` and ``job_cancel`` |
| ``agents()``, ``lead_agent()``, ``agent_now()``, ``agent_thread()``, ``@agent_about(kind)``, ``About`` | ``[agent] panel = true`` (plan 051) | ``NEXPATCH_AGENTS``; the agent panel's routes ``/_kit/agent/`` and macros (``nexpatch_app.panel``) |
| ``@nav_children(path)`` | ``[[pages]]`` | the side bar's run-time children of a page (``nexpatch_app.frame``) |
| ``front_end(app, "/ui", directory)`` | – | a built front end served inside the platform's frame (D313) |
| ``handoff.receive(on_file)``, ``handoff.send(resolve)`` | contract 3, ``volume``, ``[[provides]] receive_file`` / ``send_file`` | files between an AgenticOS sandbox and the app by a one-use slot, never through the model (infra plan 054, D382; ``nexpatch_app.handoff``) |

Needs the ``web`` extra: ``nexpatch-app[web]``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, quote, urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from nexpatch_app import config as appconfig
from nexpatch_app import roles as _roles
from nexpatch_app import telemetry
from nexpatch_app import tools as _tools
from nexpatch_app.agent import (
    Attention,
    Extra,
    JobStarted,
    State,
    job_page,
    job_result,
    state,
    state_extra,
)
from nexpatch_app.crypto import (
    CryptoError,
    DecryptError,
    check_data_key,
    decrypt,
    encrypt,
    has_data_key,
    is_encrypted,
    read_encrypted,
    write_encrypted,
)
from nexpatch_app.design import BRAND_DIR, BRAND_PATH, KIT_DIR, KIT_PATH, MARKS, fallback_mark
from nexpatch_app.frame import front_end, nav_children
from nexpatch_app.panel import (
    About,
    Agent,
    AgentNow,
    agent_about,
    agent_attach,
    agent_detail,
    agent_now,
    agents,
    lead_agent,
)
from nexpatch_app.panel import thread as agent_thread
from nexpatch_app.telemetry import (
    JobMetrics,
    Metrics,
    add_check,
    heartbeat_check,
    metrics,
    remove_check,
    request_id,
)
from nexpatch_app.tools import (
    ToolCall,
    ToolError,
    call_tool,
    data_delete,
    data_export,
    job_tool,
    tool,
)

__all__ = [
    "About",
    "Agent",
    "AgentEvent",
    "AgentEventsUnavailable",
    "AgentNow",
    "AgentRequest",
    "AgentStart",
    "Attention",
    "CryptoError",
    "DecryptError",
    "JobMetrics",
    "Metrics",
    "ToolCall",
    "ToolError",
    "add_check",
    "agent_about",
    "agent_attach",
    "agent_detail",
    "agent_now",
    "agent_thread",
    "agents",
    "call_tool",
    "check_data_key",
    "data_delete",
    "data_export",
    "decrypt",
    "encrypt",
    "front_end",
    "has_data_key",
    "is_encrypted",
    "JobStarted",
    "job_page",
    "job_result",
    "job_tool",
    "lead_agent",
    "may",
    "read_encrypted",
    "write_encrypted",
    "heartbeat_check",
    "metrics",
    "nav_children",
    "need_role",
    "remove_check",
    "request_id",
    "require_role",
    "RoleInfo",
    "role_info",
    "roles_of",
    "State",
    "state",
    "state_extra",
    "Extra",
    "tool",
]

if TYPE_CHECKING:
    import psycopg

log = logging.getLogger("nexpatch_app.platform")

# Which variables each need brings (plan 023's contract, section 3).
NEED_VARIABLES = {
    "database": ("DATABASE_URL_FILE",),
    "volume": ("DATA_DIR",),
    "model": ("LLM_BASE_URL", "LLM_API_KEY_FILE", "LLM_MODEL"),
    "agents": ("AGENTS_URL", "AGENTS_API_KEY_FILE"),
}

FORM_LIMIT = 64 * 1024
WELL_KNOWN = "/.well-known/nexpatch-app"
LIVE_PATH = appconfig.LIVE_PATH
READY_PATH = appconfig.READY_PATH
METRICS_PATH = appconfig.METRICS_PATH
DRAIN_PATH = appconfig.DRAIN_PATH
# The need checks' limit (seconds); the model and agents ones are not critical.
NEED_CHECK_TIMEOUT = 2.0
# For tests: the transport the model and agents checks use.
CHECK_TRANSPORT: httpx.AsyncBaseTransport | None = None

# Everything a page loads comes from the app itself: no CDN, no outside fonts.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
        "font-src 'self'; form-action 'self'; frame-ancestors 'self'; base-uri 'none'; "
        "object-src 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def page_headers() -> dict[str, str]:
    """SECURITY_HEADERS, and where the installation keeps a person's pinned
    apps (design.pins_origin()): the top bar reads them there and its pin
    buttons post there (2026-12-20); nothing else leaves the app."""
    from nexpatch_app.design import pins_origin

    origin = pins_origin()
    if not origin:
        return SECURITY_HEADERS
    csp = SECURITY_HEADERS["Content-Security-Policy"]
    csp = csp.replace("default-src 'self';", f"default-src 'self'; connect-src 'self' {origin};")
    csp = csp.replace("form-action 'self';", f"form-action 'self' {origin};")
    return SECURITY_HEADERS | {"Content-Security-Policy": csp}


class PlatformError(RuntimeError):
    """Something the platform should give the app is missing."""


# --- the app's own routes ------------------------------------------------------


def setup(
    app: FastAPI,
    *,
    config: appconfig.AppConfig | None = None,
    security_headers: bool = True,
    log_json: bool = True,
    words=None,
) -> None:
    """Give a FastAPI app what every NexPatch app has (contract v2, D249):

    - ``/_app/health/live``: ``{"status": "ok"}``, calls nothing;
    - ``/_app/health/ready``: a check per need in the environment (database,
      volume, model, agents) and the app's own (``add_check``); 200 when ok or
      degraded, 503 when down;
    - ``/_app/metrics``: Prometheus text, the contract's metrics and the
      app's own (``metrics``); every request outside ``/_app/``, ``/_kit/``,
      ``/_brand/`` and ``/static/`` is counted by route pattern;
    - a contract 1 app also keeps its health path from app.toml (``/healthz``);
    - ``/.well-known/nexpatch-app``: contract, id, name, owner, kind, template,
      version, revision (contract 3 also tier, review_by, personal, provides);
    - contract 3: ``GET /_app/tools`` and ``POST /_app/tools/<name>`` for the
      tools registered with ``@platform.tool`` (an empty list without any),
      ``GET /_app/agent`` and, with ``[agent] state = true``,
      ``GET /_app/state``, the kit's reserved tools and, with ``[[views]]``,
      ``GET /_app/views`` and ``GET /_app/views/<name>`` (plan 049),
      and with ``[data] personal = true`` ``GET /_app/data/export?user=`` and
      ``POST /_app/data/delete?user=`` for the handlers registered with
      ``platform.data_export`` and ``platform.data_delete``;
    - in a container app with a database (plan 057; ``[agent] window =
      false`` turns it off) the agent window's routes under ``/_kit/agent``
      (``nexpatch_app.panel``) and the kit's job ``agent_ask``
      (``nexpatch_app.panel``);
    - with ``database`` in ``needs``, ``POST /_kit/jobs/<id>/dismiss``: a
      person dismisses a failed job, which then waits for nobody
      (``nexpatch_app.jobs.web``);
    - with ``[[role]]`` (plan 059) ``GET /_app/roles``, and the kit refuses an
      agent a tool none of its roles names (``nexpatch_app.roles``);
    - the design kit's files under ``/_kit/`` (``design.templates()`` links them);
    - the neutral fallback brand under ``/_brand/`` (tokens.css; the app's
      title for a logo, D445): in production apphost answers ``/_brand/`` with the
      installation's brand kit before a request reaches the app;
    - the security headers above on every answer (unless the app sets its own);
    - an error page for people: an HTTP error on a route a browser opened
      (it accepts ``text/html``; not ``/_app/``, ``/api/``, ``/_kit/``,
      ``/_brand/``, ``/static/``) answers ``nexpatch/error.html`` in the
      installation's language instead of JSON; ``PageError(status, word)``
      names the text (one of ``words``, the app's own, or the kit's);
    - the request id (``X-Request-Id``, taken or made, sent back) and JSON log
      lines on stdout (``log_json=False`` leaves logging alone). Start uvicorn
      with ``log_config=None`` so it keeps them.

    Call it once, right after ``app = FastAPI(...)``; ``config`` defaults to app.toml.
    """
    config = config or appconfig.load()
    _roles.start(config)
    info = about(config)
    metrics.set_info(info["version"], info["revision"], config.contract, config.template)
    readiness = telemetry.Readiness(lambda: about(config), need_checks, metrics)
    app.state.nexpatch_readiness = readiness

    async def live() -> dict[str, str]:
        """The process answers; the image's HEALTHCHECK asks this."""
        return {"status": "ok"}

    async def ready() -> JSONResponse:
        """apphost switches traffic to a new version once this answers 200."""
        body = await readiness.answer()
        return JSONResponse(body, status_code=503 if body["status"] == "down" else 200)

    async def metrics_text() -> Response:
        return Response(metrics.exposition(), media_type=telemetry.METRICS_CONTENT_TYPE)

    async def healthz() -> dict[str, str]:
        """Contract 1's health path, as before: apphost switches on its 200."""
        return {"status": "ok"}

    async def well_known() -> JSONResponse:
        return JSONResponse(about(config))

    app.add_api_route(LIVE_PATH, live, methods=["GET"], include_in_schema=False)
    app.add_api_route(READY_PATH, ready, methods=["GET"], include_in_schema=False)
    app.add_api_route(METRICS_PATH, metrics_text, methods=["GET"], include_in_schema=False)
    if config.kind == "container" and config.health not in (LIVE_PATH, READY_PATH, METRICS_PATH):
        app.add_api_route(config.health, healthz, methods=["GET"], include_in_schema=False)
    app.add_api_route(WELL_KNOWN, well_known, methods=["GET"], include_in_schema=False)
    if config.kind == "container" and "database" in config.needs:

        async def drain_state(request: Request) -> JSONResponse:
            """infra#1396: apphost, after a deploy's switch, POSTs to stop this
            (old) slot taking jobs, then GETs until nothing runs before it stops
            the container. Only apphost reaches it: /_app/health/ is never
            public, and a request through the gate (with its user headers) is
            refused here too."""
            from nexpatch_app.jobs import worker as _worker

            if request.headers.get("x-auth-request-user") or request.headers.get(
                "x-auth-request-email"
            ):
                return JSONResponse({"detail": "not found"}, status_code=404)
            if request.method == "POST":
                _worker.drain()
            return JSONResponse({"draining": _worker.draining(), "running": _worker.running()})

        app.add_api_route(DRAIN_PATH, drain_state, methods=["GET", "POST"], include_in_schema=False)
    if config.contract >= 3 and config.kind == "container":
        _tools.mount(app, config)
        if config.views:
            from nexpatch_app import views as _views

            _views.mount(app, config, words)
    if appconfig.window_on(config):
        # The agent window (plan 057): in every container app with a database.
        from nexpatch_app import panel as _panel

        _panel.mount(app, config, words)
    if config.kind == "container" and "database" in config.needs:
        from nexpatch_app.jobs import web as _jobs_web

        _jobs_web.mount(app)
    app.add_exception_handler(StarletteHTTPException, _error_handler(words, config))
    app.mount(KIT_PATH, StaticFiles(directory=KIT_DIR), name="nexpatch-kit")
    app.mount(BRAND_PATH, _FallbackBrand(config.title), name="nexpatch-brand")

    if security_headers:

        @app.middleware("http")
        async def _security_headers(request: Request, call_next):
            response = await call_next(request)
            for key, value in page_headers().items():
                response.headers.setdefault(key, value)
            return response

    # Added last, so it is outermost: it sees every answer, also a 500.
    app.add_middleware(telemetry.TelemetryMiddleware, registry=metrics)
    if log_json:
        telemetry.configure_logging()


class _FallbackBrand(StaticFiles):
    """The neutral fallback under ``/_brand/`` (D445): the kit's files and the
    marks drawn from the app's title. One mount, not a route per mark: an app's
    own routes stay its own (its tests may list them, as Studio's do)."""

    def __init__(self, title: str):
        super().__init__(directory=BRAND_DIR)
        self.title = title

    async def get_response(self, path: str, scope) -> Response:
        if path in MARKS and scope["method"] in ("GET", "HEAD"):
            return Response(fallback_mark(path, self.title), media_type="image/svg+xml")
        return await super().get_response(path, scope)


# --- error pages for people (plan 042, F4) ----------------------------------

# Routes that machines call: their errors stay JSON. The agent panel's forms
# (/_kit/agent/, plan 051) and a job's Dismiss (/_kit/jobs/) are a person's:
# their errors are pages.
MACHINE_PATHS = ("/_app/", "/api/", "/_kit/", "/_brand/", "/static/", "/.well-known/")
PERSON_PATHS = ("/_kit/agent/", "/_kit/jobs/")


class PageError(HTTPException):
    """An error a person sees as a page: ``word`` is the key of its text in
    the app's words or the kit's (default ``error_text_<status>``)."""

    def __init__(self, status_code: int, word: str | None = None):
        super().__init__(status_code=status_code, detail=word or f"error_text_{status_code}")
        self.word = word


def _wants_page(request: Request) -> bool:
    path = request.url.path
    person = any(path.startswith(prefix) for prefix in PERSON_PATHS)
    if not person and any(path.startswith(prefix) for prefix in MACHINE_PATHS):
        return False
    return "text/html" in request.headers.get("accept", "")


def _error_handler(words, config: appconfig.AppConfig):
    from fastapi.exception_handlers import http_exception_handler

    from nexpatch_app import pages
    from nexpatch_app.design import TEMPLATES_DIR, templates

    kit_pages = []

    async def handle(request: Request, exc: StarletteHTTPException):
        if not _wants_page(request):
            return await http_exception_handler(request, exc)
        if not kit_pages:
            try:
                kit_pages.append(templates(TEMPLATES_DIR, words))
            except ImportError:  # an app without the web extra: JSON as before
                return await http_exception_handler(request, exc)
        say = pages.Words(words)
        known = exc.status_code if exc.status_code in (401, 403, 404, 409) else "other"
        word = getattr(exc, "word", None)
        text = say.get(word) if word else None
        response = pages.render(
            kit_pages[0],
            request,
            "nexpatch/error.html",
            exc.status_code,
            title=say[f"error_title_{known}"],
            text=text or say[f"error_text_{known}"],
            app_name=os.environ.get("APP_NAME") or config.name,
            app_title=config.title,
        )
        for key, value in (exc.headers or {}).items():
            response.headers[key] = value
        return response

    return handle


def about(config: appconfig.AppConfig | None = None) -> dict[str, object]:
    """What ``/.well-known/nexpatch-app`` answers. Version and revision come from
    the image (``APP_VERSION``, ``APP_REVISION``, set by the Dockerfile);
    ``template`` is None in a contract 1 app. Contract 3 adds ``tier``,
    ``review_by``, ``personal`` and ``provides`` (the tool names of app.toml)."""
    config = config or appconfig.load()
    v3: dict[str, object] = {}
    if config.contract >= 3:
        v3 = {
            "tier": config.tier,
            "review_by": config.review_by,
            "personal": config.personal,
            "provides": list(config.tool_names),
        }
    return {
        "contract": config.contract,
        "id": config.id,
        "name": config.name,
        "owner": config.owner,
        "kind": config.kind,
        "template": config.template or None,
        "design": config.design,
        "version": os.environ.get("APP_VERSION") or "0.0.0",
        "revision": os.environ.get("APP_REVISION") or "unknown",
        **v3,
    }


# --- readiness of the needs --------------------------------------------------


def _check_database() -> str | None:
    """SELECT 1 within 2 s."""
    try:
        import psycopg
    except ImportError:
        return "psycopg is not installed"
    seconds = int(NEED_CHECK_TIMEOUT)
    with psycopg.connect(
        database_url(), connect_timeout=seconds, options=f"-c statement_timeout={seconds * 1000}"
    ) as conn:
        conn.execute("SELECT 1")
    return None


def _check_volume() -> str | None:
    """DATA_DIR is a folder the app can write to."""
    path = data_dir()
    if not path.is_dir():
        return "DATA_DIR is not a folder"
    try:
        with tempfile.TemporaryFile(dir=path):
            pass
    except OSError as e:
        return f"DATA_DIR is not writable: {e.strerror}"
    return None


async def _check_model() -> str | None:
    """The relay lists the models (GET {LLM_BASE_URL}/models) within 2 s."""
    base = _env("LLM_BASE_URL", "model").rstrip("/")
    key = _secret_file("LLM_API_KEY_FILE", "model")
    async with httpx.AsyncClient(
        transport=CHECK_TRANSPORT, timeout=NEED_CHECK_TIMEOUT, trust_env=False
    ) as client:
        response = await client.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"})
    if response.status_code != 200:
        return f"the model relay answered {response.status_code}"
    return None


async def _check_agents() -> str | None:
    """The relay lists the granted agents (as ``list_agents``) within 2 s."""
    await asyncio.wait_for(list_agents(transport=CHECK_TRANSPORT), NEED_CHECK_TIMEOUT)
    return None


# need: (check, critical)
NEED_CHECKS = {
    "database": (_check_database, True),
    "volume": (_check_volume, True),
    "model": (_check_model, False),
    "agents": (_check_agents, False),
}


def need_checks() -> dict[str, tuple]:
    """The need checks of the needs present in the environment (their first variable set)."""
    return {
        need: check
        for need, check in NEED_CHECKS.items()
        if os.environ.get(NEED_VARIABLES[need][0], "").strip()
    }


# --- who is signed in --------------------------------------------------------


@dataclass(frozen=True)
class User:
    """The signed-in person, as the gate tells the app."""

    name: str
    email: str
    groups: tuple[str, ...]

    @property
    def display(self) -> str:
        return self.email or self.name

    @property
    def initials(self) -> str:
        """Up to two letters for the top bar's avatar."""
        base = (self.email.split("@")[0] if self.email else self.name) or "?"
        parts = [p for p in base.replace("_", ".").replace("-", ".").split(".") if p]
        letters = "".join(p[0] for p in parts[:2]) if len(parts) > 1 else base[:2]
        return letters.upper()


def current_user(request: Request) -> User | None:
    """The signed-in person, or None on a public path (and when run locally).

    Traefik removes these headers from what the browser sends, then the gate
    sets them: they can be trusted behind apphost, and only there.
    """
    name = request.headers.get("x-auth-request-user", "").strip()
    email = request.headers.get("x-auth-request-email", "").strip()
    if not name and not email:
        return None
    groups = request.headers.get("x-auth-request-groups", "")
    return User(
        name=name,
        email=email,
        groups=tuple(g.strip() for g in groups.split(",") if g.strip()),
    )


def require_user(request: Request) -> User:
    """``current_user``, or 401 when nobody is signed in (a FastAPI dependency)."""
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign-in required")
    return user


# --- what they may do (plan 059) -----------------------------------------------


def roles_of(user: User | None) -> frozenset[str]:
    """The person's roles in this app, from their groups and what site.toml
    grants (``NEXPATCH_ACCESS``), with the roles those include. Empty for
    nobody and in an app without ``[[role]]``. The truth also in ``log`` mode:
    use ``may`` or ``require_role`` to decide."""
    return _roles.of_groups(_roles.declared(), user.groups if user is not None else ())


def may(who: User | ToolCall | None, role: str) -> bool:
    """Whether somebody may do what the role may. A person, to show or hide a
    button (every template has it: ``{% if may(user, "approver") %}``): it
    protects nothing, the route behind the button needs ``require_role``. Or a
    ``ToolCall``, to answer an agent less than one with the role; another app
    may what its grant, the tool, does, but never what is for people only.
    True in ``log`` mode (people's or agents'), False for None in ``enforce``.
    A role app.toml does not have is an error."""
    config = _roles.known(role)
    if isinstance(who, ToolCall):
        return _roles.agent_may(config, who.caller, who.roles, role)
    return role in roles_of(who) or _roles.access(config).people == _roles.LOG


def need_role(call: ToolCall, role: str) -> None:
    """In a tool, for a part of it that needs more than calling it:
    ``ToolError`` 403 without the role. In ``log`` mode it logs who would be
    refused and goes on, as ``require_role`` does for people."""
    config = _roles.known(role)
    refused = not may(call, role)
    if role in call.roles or (_roles.is_app(call.caller) and not refused):
        return
    _roles.log_decision(refused, who=call.caller or "-", role=role, path=_tools.TOOLS_PATH)
    if refused:
        title = config.role(role).title.en
        raise ToolError(f"this needs the role {role!r} ({title})", 403)


@dataclass(frozen=True)
class RoleInfo:
    """A role for a page: its title and description in the installation's
    language, and the groups that have it, also through a role that includes
    it (none in an app whose ``NEXPATCH_ACCESS`` is missing or broken)."""

    id: str
    title: str
    description: str
    groups: tuple[str, ...]


def role_info(role: str) -> RoleInfo:
    """Who has the role, to say it on a page (every template has it):
    ``{{ role_info("approver").title }} ({{ role_info("approver").groups | join(", ") }})``.
    A role app.toml does not have is an error."""
    from nexpatch_app.design import language

    config = _roles.known(role)
    found = config.role(role)
    in_language = "de" if language() == "de" else "en"
    return RoleInfo(
        id=role,
        title=getattr(found.title, in_language),
        description=getattr(found.description, in_language),
        groups=_roles.held_by(config, role),
    )


def require_role(role: str) -> Callable[[Request], User]:
    """A FastAPI dependency that lets only people with the role in::

        @app.post("/posts/{id}/approve")
        def approve(id: int, user: User = Depends(platform.require_role("approver"))):
            ...

    401 when nobody is signed in, 403 without the role; in ``log`` mode it
    logs who would be refused and lets them through. A role app.toml does not
    have is an error where the route is declared."""
    _roles.known(role)

    def signed_in_with_role(request: Request) -> User:
        user = require_user(request)
        if role in roles_of(user):
            return user
        refused = _roles.access(_roles.declared()).people == _roles.ENFORCE
        _roles.log_decision(
            refused,
            who=_roles.who_of(user.name, user.email),
            role=role,
            path=telemetry.route_of(request.scope),
        )
        if refused:
            raise HTTPException(status_code=403, detail=f"This needs the role {role!r}")
        return user

    return signed_in_with_role


# --- environment -------------------------------------------------------------


def app_name() -> str:
    return os.environ.get("APP_NAME") or appconfig.load().name


def _env(name: str, need: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise PlatformError(
            f'{name} is not set: the app has no "{need}". Add "{need}" to needs in app.toml; '
            "a person grants it in the installation's site.toml."
        )
    return value


def _secret_file(name: str, need: str) -> str:
    path = Path(_env(name, need))
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError as e:
        raise PlatformError(f"{name}: cannot read {path}: {e.strerror}") from None
    if not value:
        raise PlatformError(f"{name}: {path} is empty")
    return value


def check_environment(needs: tuple[str, ...] | list[str]) -> None:
    """Fail at start, naming the variable, when a need's variables are missing."""
    missing = [var for need in needs for var in NEED_VARIABLES[need] if not os.environ.get(var)]
    if missing:
        raise PlatformError(
            "missing environment for app.toml needs: " + ", ".join(missing) + " (.env.example)"
        )
    for need in needs:
        for var in NEED_VARIABLES[need]:
            if var.endswith("_FILE"):
                _secret_file(var, need)


# --- database ----------------------------------------------------------------


def has_database() -> bool:
    return bool(os.environ.get("DATABASE_URL_FILE"))


def database_url() -> str:
    """The app's own Postgres database, from the file ``DATABASE_URL_FILE`` names."""
    return _secret_file("DATABASE_URL_FILE", "database")


# Connections are kept for the next ``with platform.connect()`` instead of
# being opened (TCP and password exchange) for every query: a page with an
# agent panel runs dozens of short queries. At most DB_IDLE_CONNECTIONS
# (default 4) wait idle; there is no upper limit on those in use, so nothing
# ever waits for a connection. One idle longer than DB_CHECK_AFTER_SECONDS is
# checked before use (the database may have restarted), one idle longer than
# DB_IDLE_SECONDS or older than DB_MAX_AGE_SECONDS is closed.
DB_IDLE_CONNECTIONS = 4
DB_CHECK_AFTER_SECONDS = 30.0
DB_IDLE_SECONDS = 300.0
DB_MAX_AGE_SECONDS = 1800.0
DB_CONNECTIONS_OPENED = metrics.counter(
    "app_db_connections_opened_total", "Connections opened to the app's database"
)


class _Idle:
    """The idle connections, per database URL and process."""

    def __init__(self) -> None:
        import threading

        self._lock = threading.Lock()
        self._pid = os.getpid()
        # url -> [(connection, opened_at, idle_since)], the latest returned last
        self._idle: dict[str, list[tuple[Any, float, float]]] = {}

    def _mine(self) -> None:
        # A forked process must not share its parent's sockets: forget them.
        if self._pid != os.getpid():
            self._pid, self._idle = os.getpid(), {}

    def take(self, url: str):
        """An idle connection that still works, else a new one; and when it was opened."""
        import psycopg

        now = time.monotonic()
        while True:
            with self._lock:
                self._mine()
                stack = self._idle.get(url) or []
                entry = stack.pop() if stack else None
            if entry is None:
                break
            conn, opened, since = entry
            if conn.closed or now - since > DB_IDLE_SECONDS or now - opened > DB_MAX_AGE_SECONDS:
                conn.close()
                continue
            if now - since > DB_CHECK_AFTER_SECONDS:
                try:
                    conn.execute("SELECT 1")
                    conn.rollback()
                except psycopg.Error:
                    conn.close()
                    continue
            return conn, opened
        DB_CONNECTIONS_OPENED.inc()
        return psycopg.connect(url), now

    def give_back(self, url: str, conn, opened: float) -> None:
        """Keep a connection whose transaction ended, or close it."""
        from psycopg import pq
        from psycopg.rows import tuple_row

        now = time.monotonic()
        usable = (
            not conn.closed
            and not conn.broken
            and conn.info.transaction_status == pq.TransactionStatus.IDLE
            and now - opened < DB_MAX_AGE_SECONDS
        )
        if usable:
            # What a block may have changed on the connection goes back to the default.
            conn.row_factory = tuple_row
            conn.autocommit = False
            with self._lock:
                self._mine()
                stack = self._idle.setdefault(url, [])
                if len(stack) < _idle_limit():
                    stack.append((conn, opened, now))
                    return
        conn.close()

    def close_all(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, {}
        for stack in idle.values():
            for conn, _, _ in stack:
                conn.close()


def _idle_limit() -> int:
    try:
        return max(int(os.environ.get("DB_IDLE_CONNECTIONS") or DB_IDLE_CONNECTIONS), 0)
    except ValueError:
        return DB_IDLE_CONNECTIONS


_IDLE = _Idle()


class _Connection:
    """``with platform.connect() as conn``: one transaction on a connection
    of the app's database, as with psycopg's own: the block's end commits,
    an exception rolls back. The connection is then kept for the next block
    instead of closed."""

    def __init__(self, url: str) -> None:
        self._url = url
        self._conn = None
        self._opened = 0.0

    def __enter__(self) -> psycopg.Connection:
        self._conn, self._opened = _IDLE.take(self._url)
        return self._conn

    def __exit__(self, kind, value, traceback) -> bool:
        conn, self._conn = self._conn, None
        if conn is None or conn.closed:  # closed in the block: nothing to end or keep
            return False
        if kind is not None:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001 - the block's own exception is the one to raise
                conn.close()
                return False
            _IDLE.give_back(self._url, conn, self._opened)
            return False
        try:
            conn.commit()
        except BaseException:
            conn.close()
            raise
        _IDLE.give_back(self._url, conn, self._opened)
        return False


def connect() -> _Connection:
    """A connection to the app's database for one transaction. Use it as a
    context manager:

        with platform.connect() as conn:
            rows = conn.execute("SELECT ... WHERE id = %s", (item_id,)).fetchall()

    Leaving the ``with`` block commits (or rolls back on an exception), as
    psycopg's own connection does; the connection is then kept for the next
    block (a few idle ones at most) instead of closed, so a page of many
    short queries does not open a connection for each. Change nothing on
    the connection that should outlive the block (``SET`` without ``LOCAL``,
    ``LISTEN``, a prepared statement by hand)."""
    return _Connection(database_url())


def close_connections() -> None:
    """Close the idle connections (tests, and a process about to end)."""
    _IDLE.close_all()


# --- volume ------------------------------------------------------------------


def data_dir() -> Path:
    """The app's persistent folder (``/data``); everything else but /tmp is read-only."""
    return Path(_env("DATA_DIR", "volume"))


# --- model -------------------------------------------------------------------


class ModelError(RuntimeError):
    """The model did not answer."""


async def llm_chat(
    messages: list[dict[str, str]],
    *,
    max_tokens: int | None = None,
    temperature: float | None = None,
    timeout: float = 120.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """Ask the company model (OpenAI-compatible chat completions) and return its answer.

        answer = await platform.llm_chat([
            {"role": "system", "content": "Answer in one sentence."},
            {"role": "user", "content": question},
        ])

    The model is reached only through the platform's relay (``LLM_BASE_URL``);
    the app has no other way out. ``transport`` is for tests.
    """
    base = _env("LLM_BASE_URL", "model").rstrip("/")
    key = _secret_file("LLM_API_KEY_FILE", "model")
    body: dict = {"model": _env("LLM_MODEL", "model"), "messages": messages}
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if temperature is not None:
        body["temperature"] = temperature

    async with httpx.AsyncClient(transport=transport, timeout=timeout, trust_env=False) as client:
        try:
            response = await client.post(
                f"{base}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {key}"},
            )
        except httpx.HTTPError as e:
            raise ModelError(f"the model could not be reached: {type(e).__name__}") from None
    if response.status_code != 200:
        raise ModelError(f"the model answered {response.status_code}")
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ModelError("the model's answer had an unexpected shape") from None
    return (content or "").strip()


# --- agents ------------------------------------------------------------------


class AgentError(RuntimeError):
    """An agent could not be asked, failed, or did not finish in time.

    ``status`` is the relay's HTTP status when it refused (403: the agent is not
    granted to this app, 429: too many runs), 0 when it could not be reached,
    otherwise None.
    """

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


# A request is done in one of these; queued and running are not.
_FINISHED = ("completed", "failed", "cancelled", "steered")
# Asked again while waiting: unreachable (0) or the relay/AgenticOS restarting.
_AGENTS_RETRY = {0, 502, 503, 504}


@dataclass(frozen=True)
class AgentAnswer:
    """What an AgenticOS agent answered, through the platform's relay.

    ``conversation`` continues the same chat (pass it to the next
    ``run_agent``); ``run`` is what ``answer_agent`` needs when the agent asked
    something back (``questions`` is then not empty and ``status`` says so).
    Both are opaque handles that only this app can use.
    """

    output: str
    status: str
    conversation: str | None
    run: str | None
    structured: dict[str, Any] | None = None
    questions: list[dict[str, Any]] = field(default_factory=list)

    @property
    def awaiting_answer(self) -> bool:
        return bool(self.questions) or self.status == "awaiting_answer"


def _agents_base() -> tuple[str, str]:
    return (
        _env("AGENTS_URL", "agents").rstrip("/"),
        _secret_file("AGENTS_API_KEY_FILE", "agents"),
    )


def _agent_answer(result: object, conversation: str | None) -> AgentAnswer:
    if not isinstance(result, dict):
        raise AgentError("the agent's answer had an unexpected shape")
    questions = result.get("questions") or []
    structured = result.get("structured")
    return AgentAnswer(
        output=str(result.get("output") or "").strip(),
        status=str(result.get("status") or "completed"),
        conversation=conversation,
        run=result.get("run") if isinstance(result.get("run"), str) else None,
        structured=structured if isinstance(structured, dict) else None,
        questions=[q for q in questions if isinstance(q, dict)]
        if isinstance(questions, list)
        else [],
    )


async def _agents_call(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    key: str,
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> dict:
    try:
        response = await client.request(
            method, url, json=body, headers={"Authorization": f"Bearer {key}", **(headers or {})}
        )
    except httpx.HTTPError as e:
        raise AgentError(f"the agents could not be reached: {type(e).__name__}", 0) from None
    try:
        data = response.json()
    except ValueError:
        data = None
    if response.status_code >= 400:
        message = ""
        if isinstance(data, dict) and isinstance(data.get("error"), dict):
            message = str(data["error"].get("message") or "")[:200]
        raise AgentError(
            f"the relay answered {response.status_code}" + (f": {message}" if message else ""),
            response.status_code,
        )
    if not isinstance(data, dict):
        raise AgentError("the relay's answer had an unexpected shape")
    return data


async def list_agents(*, transport: httpx.AsyncBaseTransport | None = None) -> list[str]:
    """The agents a person granted this app in site.toml (``agents = [...]``)."""
    base, key = _agents_base()
    async with httpx.AsyncClient(transport=transport, timeout=30, trust_env=False) as client:
        data = await _agents_call(client, "GET", base, key)
    agents = data.get("agents")
    if not isinstance(agents, list):
        raise AgentError("the relay's answer had an unexpected shape")
    return [a["name"] for a in agents if isinstance(a, dict) and isinstance(a.get("name"), str)]


async def agent_profiles(
    *, timeout: float = 2.0, transport: httpx.AsyncBaseTransport | None = None
) -> list[dict[str, Any]]:
    """The granted agents as the relay lists them (``GET /agents``): each
    ``{"name", "slug", "avatar_color", "has_avatar"}``, or only ``name`` where
    AgenticOS could not be asked (infra plan 057). For the faces."""
    base, key = _agents_base()
    async with httpx.AsyncClient(transport=transport, timeout=timeout, trust_env=False) as client:
        data = await _agents_call(client, "GET", base, key)
    found = data.get("agents")
    if not isinstance(found, list):
        raise AgentError("the relay's answer had an unexpected shape")
    return [a for a in found if isinstance(a, dict) and isinstance(a.get("name"), str)]


async def agent_avatar(
    name: str, *, timeout: float = 5.0, transport: httpx.AsyncBaseTransport | None = None
) -> tuple[bytes, str] | None:
    """An agent's uploaded picture through the relay (``GET
    /agents/<name>/avatar``, ``name`` as ``agent_profiles`` lists it): its
    bytes and type, or None when it has none or cannot be had."""
    base, key = _agents_base()
    async with httpx.AsyncClient(transport=transport, timeout=timeout, trust_env=False) as client:
        try:
            response = await client.get(
                f"{base}/{quote(name, safe='')}/avatar",
                headers={"Authorization": f"Bearer {key}"},
            )
        except httpx.HTTPError:
            return None
    kind = response.headers.get("content-type", "").split(";")[0].strip()
    if response.status_code != 200 or kind not in AVATAR_TYPES:
        return None
    return response.content[: 2 * 1024 * 1024], kind


AVATAR_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")


async def _wait(
    client: httpx.AsyncClient, base: str, key: str, started: dict, timeout: float, poll: float
) -> AgentAnswer:
    handle = started.get("request")
    if not isinstance(handle, str):
        raise AgentError("the relay's answer had an unexpected shape")
    conversation = started.get("conversation")
    state = started
    deadline = time.monotonic() + timeout
    while state.get("status") not in _FINISHED:
        if time.monotonic() >= deadline:
            raise AgentError(f"the agent did not finish within {timeout:.0f} s")
        await asyncio.sleep(poll)
        try:
            state = await _agents_call(client, "GET", f"{base}/requests/{handle}", key)
        except AgentError as e:
            if e.status in _AGENTS_RETRY:
                continue  # the relay or AgenticOS restarting: ask again
            raise
    if isinstance(state.get("conversation"), str):
        conversation = state["conversation"]
    if state.get("status") != "completed":
        reason = str(state.get("error") or state.get("status"))[:200]
        raise AgentError(f"the agent's run {state.get('status')}: {reason}")
    return _agent_answer(state.get("result"), conversation)


async def run_agent(
    name: str,
    prompt: str,
    *,
    conversation: str | None = None,
    user: str | None = None,
    idempotency_key: str | None = None,
    timeout: float = 300.0,
    poll: float = 2.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AgentAnswer:
    """Ask an AgenticOS agent a person granted this app, and wait for its answer.

        answer = await platform.run_agent(
            "Nora", question, user=platform.require_user(request).display
        )
        return answer.output

    The agent answers with its own knowledge, tools and approvals, through the
    platform's relay (``AGENTS_URL``); the app holds no AgenticOS key. ``user``
    tells the agent who asked (the relay adds it to the prompt; take it from
    ``current_user``, never from a form). ``conversation`` (from an earlier
    answer) continues that chat. Raises ``AgentError`` when the relay refuses,
    the run fails, or it takes longer than ``timeout`` seconds; a run that
    waits for a tool approval takes as long as the approval. ``transport`` is
    for tests.
    """
    base, key = _agents_base()
    body: dict[str, Any] = {"prompt": prompt}
    if conversation:
        body["conversation"] = conversation
    if user:
        body["user"] = user
    headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
    async with httpx.AsyncClient(transport=transport, timeout=60, trust_env=False) as client:
        started = await _agents_call(
            client, "POST", f"{base}/{quote(name, safe='')}/run", key, body, headers
        )
        return await _wait(client, base, key, started, timeout, poll)


@dataclass(frozen=True)
class AgentStart:
    """A run that was started and not waited for (``start_agent``): ``request``
    is what ``agent_request`` and ``agent_events`` take, ``conversation``
    continues the chat. Both are opaque handles only this app can use."""

    request: str
    conversation: str | None
    status: str = "queued"


@dataclass(frozen=True)
class AgentRequest:
    """Where a started run is (``agent_request``): ``status`` is ``queued``,
    ``running``, or finished (``completed``, ``failed``, ``cancelled``,
    ``steered``); ``answer`` once it completed, ``error`` once it failed."""

    status: str
    conversation: str | None
    error: str | None = None
    answer: AgentAnswer | None = None

    @property
    def finished(self) -> bool:
        return self.status in _FINISHED


@dataclass(frozen=True)
class AgentEvent:
    """One event of a run as it happens (``agent_events``, infra plan 057,
    D407): ``kind`` is ``status`` (``data["status"]``), ``text`` (``delta``:
    the answer as it is written), ``rewind`` (``length``: the text so far is
    cut back to that many characters, as the model took words back),
    ``step`` (``id``, the tool's ``name`` and ``state`` ``running``; later
    ``id`` and ``state`` ``done`` or ``failed`` without a name) or ``done``
    (``status``, ``error``, ``result``: the poll's result, or None). ``id``
    (text, rewind and step) resumes a stream."""

    kind: str
    data: dict[str, Any]
    id: str | None = None

    def request(self, conversation: str | None = None) -> AgentRequest:
        """For ``done``: the same ``AgentRequest`` the poll gives."""
        return _agent_request(
            {
                "status": self.data.get("status"),
                "error": self.data.get("error"),
                "result": self.data.get("result"),
            },
            conversation,
        )


class AgentEventsUnavailable(AgentError):
    """The run's events cannot be followed (the relay or AgenticOS has no
    stream yet, 404, or too many streams are open, 429): poll with
    ``agent_request`` instead."""


EVENT_KINDS = ("status", "text", "rewind", "step", "done")


async def start_agent(
    name: str,
    prompt: str,
    *,
    conversation: str | None = None,
    user: str | None = None,
    idempotency_key: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AgentStart:
    """Start a run as ``run_agent`` does, without waiting for it: follow it
    with ``agent_events`` (as it is written) or ``agent_request`` (a poll)."""
    base, key = _agents_base()
    body: dict[str, Any] = {"prompt": prompt}
    if conversation:
        body["conversation"] = conversation
    if user:
        body["user"] = user
    headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
    async with httpx.AsyncClient(transport=transport, timeout=60, trust_env=False) as client:
        started = await _agents_call(
            client, "POST", f"{base}/{quote(name, safe='')}/run", key, body, headers
        )
    handle = started.get("request")
    if not isinstance(handle, str):
        raise AgentError("the relay's answer had an unexpected shape")
    found = started.get("conversation")
    return AgentStart(
        request=handle,
        conversation=found if isinstance(found, str) else conversation,
        status=str(started.get("status") or "queued"),
    )


def _agent_request(state: dict, conversation: str | None) -> AgentRequest:
    if isinstance(state.get("conversation"), str):
        conversation = state["conversation"]
    result = state.get("result")
    if isinstance(result, dict) and isinstance(result.get("conversation"), str):
        conversation = conversation or result["conversation"]
    status = str(state.get("status") or "queued")
    answer = (
        _agent_answer(result, conversation)
        if status == "completed" and isinstance(result, dict)
        else None
    )
    error = state.get("error")
    return AgentRequest(
        status=status,
        conversation=conversation,
        error=str(error)[:500] if error else None,
        answer=answer,
    )


async def agent_request(
    request: str,
    *,
    conversation: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AgentRequest:
    """Where a run ``start_agent`` started is, once (a poll)."""
    base, key = _agents_base()
    async with httpx.AsyncClient(transport=transport, timeout=30, trust_env=False) as client:
        state = await _agents_call(client, "GET", f"{base}/requests/{quote(request, safe='')}", key)
    return _agent_request(state, conversation)


def _event(name: str, data: str, event_id: str | None) -> AgentEvent | None:
    if name not in EVENT_KINDS:
        return None
    try:
        value = json.loads(data) if data else {}
    except ValueError:
        return None
    return AgentEvent(name, value if isinstance(value, dict) else {}, event_id)


async def agent_events(
    request: str,
    *,
    last_event_id: str | None = None,
    timeout: float = 900.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[AgentEvent]:
    """The events of a run ``start_agent`` started, as they happen (infra plan
    057): ``status``, ``text``, ``rewind``, ``step`` and finally ``done``::

        async for event in platform.agent_events(started.request):
            if event.kind == "text":
                shown += event.data["delta"]

    The stream may end without ``done`` (the relay closes long or quiet
    streams): then resume with ``last_event_id`` or poll ``agent_request``.
    Raises ``AgentEventsUnavailable`` when there is no stream to follow (404,
    429): poll instead; ``AgentError`` for anything else the relay refuses."""
    base, key = _agents_base()
    headers = {"Authorization": f"Bearer {key}", "Accept": "text/event-stream"}
    if last_event_id and last_event_id.isdigit():
        headers["Last-Event-ID"] = last_event_id
    url = f"{base}/requests/{quote(request, safe='')}/events"
    limits = httpx.Timeout(timeout, connect=10.0, read=90.0)
    async with httpx.AsyncClient(transport=transport, timeout=limits, trust_env=False) as client:
        try:
            async with client.stream("GET", url, headers=headers) as response:
                if response.status_code in (404, 429):
                    raise AgentEventsUnavailable(
                        f"the relay answered {response.status_code}: no events to follow",
                        response.status_code,
                    )
                if response.status_code >= 400:
                    raise AgentError(
                        f"the relay answered {response.status_code}", response.status_code
                    )
                name, data, event_id = "", "", None
                async for line in response.aiter_lines():
                    if line == "":
                        if name:
                            found = _event(name, data, event_id)
                            if found is not None:
                                yield found
                                if found.kind == "done":
                                    return
                        name, data, event_id = "", "", None
                        continue
                    if line.startswith(":"):
                        continue  # keep-alive
                    field_, _, value = line.partition(":")
                    value = value[1:] if value.startswith(" ") else value
                    if field_ == "event":
                        name = value
                    elif field_ == "data":
                        data = f"{data}\n{value}" if data else value
                    elif field_ == "id" and value.isdigit():
                        event_id = value
                if name:
                    # The last event without its blank line: the stream ended after it.
                    found = _event(name, data, event_id)
                    if found is not None:
                        yield found
        except httpx.HTTPError as e:
            # A dropped stream is not an error of the run: the caller resumes or polls.
            log.info("the agent's event stream ended early (%s)", type(e).__name__)
            return


async def answer_agent(
    run: str,
    responses: dict[str, Any],
    *,
    conversation: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AgentAnswer:
    """Answer the questions an agent asked back (``AgentAnswer.questions``).

    ``responses`` maps each question's ``tool_call_id`` to its answers, as
    AgenticOS takes them: ``{"<tool_call_id>": [{"selected": ["Yes"]}]}``, or
    ``[{"answer": "free text"}]``, or ``[{"skipped": true}]``.
    """
    base, key = _agents_base()
    async with httpx.AsyncClient(transport=transport, timeout=300, trust_env=False) as client:
        data = await _agents_call(
            client,
            "POST",
            f"{base}/runs/{quote(run, safe='')}/answers",
            key,
            {"responses": responses},
        )
    return _agent_answer(data, conversation)


# --- forms -------------------------------------------------------------------


async def read_form(request: Request) -> dict[str, str]:
    """A posted HTML form (``application/x-www-form-urlencoded``) as a dict.

    Refuses a post from another site (its ``Origin`` is not this app's), a body
    over 64 KiB and other content types. One value per field: the first.
    """
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host", ""):
        raise HTTPException(status_code=403, detail="Cross-site form post refused")
    content_type = request.headers.get("content-type", "").split(";")[0].strip()
    if content_type != "application/x-www-form-urlencoded":
        raise HTTPException(status_code=415, detail="Send an HTML form")
    body = await request.body()
    if len(body) > FORM_LIMIT:
        raise HTTPException(status_code=413, detail="Form too large")
    fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {key: values[0] for key, values in fields.items()}
