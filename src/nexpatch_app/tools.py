"""Contract v3 (NexPatch/infra plan 037): the tools an app provides, the tools
it calls, and its personal-data endpoints. ``platform`` re-exports all of it.

| Helper | What |
|---|---|
| ``@platform.tool(name, description)`` | a function with a Pydantic input model and output model becomes a tool: listed at ``GET /_app/tools``, run at ``POST /_app/tools/<name>`` |
| ``platform.job_tool(name, description, input_model)`` | a tool that starts a job of the kind app.toml's ``job`` names and answers at once (plan 049, ``nexpatch_app.agent``) |
| ``platform.call_tool(app, tool, payload, user=None)`` | call another app's tool through the relay (``TOOLS_URL``), with this app's relay token |
| ``platform.data_export(fn)``, ``platform.data_delete(fn)`` | the handlers behind ``GET /_app/data/export?user=`` and ``POST /_app/data/delete?user=`` (``[data] personal = true``) |

A tool, with ``[[provides]] name = "list_customers"`` in app.toml::

    class CustomersIn(BaseModel):
        open_only: bool = True

    class CustomersOut(BaseModel):
        customers: list[str]

    @platform.tool("list_customers", "Customers with open projects")
    def list_customers(data: CustomersIn, call: platform.ToolCall) -> CustomersOut:
        ...

The first parameter's type is the input model, the return type the output
model; an optional parameter typed ``ToolCall`` gets who called. Sync
functions run in a thread, async ones are awaited. Raise ``ToolError(message,
status)`` for an answer such as 404 or 409; any other exception is a 500.

The endpoints are under ``/_app/`` and never public (apphost's Traefik answers
404 for them): only the relay and apphost reach them, on the app's network,
so the headers ``X-NexPatch-Caller`` and ``X-Forwarded-User``/``-Email`` can
be trusted there.

Needs the ``web`` extra.
"""

from __future__ import annotations

import inspect
import json
import logging
import os
import re
import time
import typing
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from starlette.concurrency import run_in_threadpool

from nexpatch_app import config as appconfig
from nexpatch_app import roles as _roles

log = logging.getLogger("nexpatch_app.tools")

TOOLS_PATH = appconfig.TOOLS_PATH
DATA_EXPORT_PATH = appconfig.DATA_EXPORT_PATH
DATA_DELETE_PATH = appconfig.DATA_DELETE_PATH
# A tool call's body, either way (the relay's limit too).
BODY_LIMIT = 1024 * 1024
CALLER_HEADER = "X-NexPatch-Caller"
USER_HEADER = "X-Forwarded-User"
EMAIL_HEADER = "X-Forwarded-Email"
# The agent's roles in this app, includes expanded (plan 059); the relay sets
# it and removes one a caller sent.
ROLES_HEADER = "X-NexPatch-Roles"
# The relay token: TOOLS_API_KEY_FILE, which apphost gives an app with a grant
# `uses`; else the agents' or the model's file (the same relay). The first set.
TOKEN_FILES = ("TOOLS_API_KEY_FILE", "AGENTS_API_KEY_FILE", "LLM_API_KEY_FILE")
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}$")


class ToolError(RuntimeError):
    """A tool refused (raise it in a tool: its ``status``, 400 by default, and
    ``{"error": message}``), or another app's tool could not be called
    (``call_tool``: ``status`` is the relay's or the tool's HTTP status, 0 when
    unreachable)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class ToolCall:
    """Who called a tool, as the relay tells the app.

    ``caller`` is the calling app's id or ``agent:<name>``; ``user`` and
    ``email`` are the person the caller acts for, if any (else ""). ``roles``
    are the calling agent's roles in this app, includes expanded (plan 059);
    empty for another app, whose grant is the tool itself.
    """

    caller: str
    user: str
    email: str
    roles: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Tool:
    """A registered tool. ``effect``, ``view`` and ``visibility`` are set for
    the kit's reserved tools; an app's own tool takes them from its
    ``[[provides]]`` entry (plan 049). ``starts_job``: a ``job_tool``, whose
    call queues a job of the kind app.toml names (``prepare`` makes the job's
    input from the tool's)."""

    name: str
    description: str
    fn: Callable[..., Any]
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    call_param: str | None
    effect: str = ""
    view: str = ""
    visibility: tuple[str, ...] = ()
    reserved: bool = False
    starts_job: bool = False
    prepare: Callable[..., Any] | None = None

    def describe(self, config: appconfig.AppConfig | None = None) -> dict[str, Any]:
        """The tool's entry at ``GET /_app/tools``: name, description, schemas,
        and (plan 049) ``effect``, ``view``, ``visibility`` and ``reserved``
        when set."""
        entry: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "input_schema": _schema(self.input_model),
            "output_schema": _schema(self.output_model),
        }
        declared = config.provided(self.name) if config is not None and not self.reserved else None
        effect = self.effect or (declared.effect if declared else "")
        view = self.view or (declared.view if declared else "")
        if effect:
            entry["effect"] = effect
        if view:
            entry["view"] = view
        if self.visibility:
            entry["visibility"] = list(self.visibility)
        if self.reserved:
            entry["reserved"] = True
        return entry


_tools: dict[str, Tool] = {}
_data: dict[str, Callable[[str], Any]] = {}


def _schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = model.model_json_schema()
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **schema}


def _is_model(value: object) -> bool:
    return isinstance(value, type) and issubclass(value, BaseModel)


def tool(name: str, description: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register a function as one of the app's provided tools (contract 3).

    ``name`` and ``description`` are those of its ``[[provides]]`` entry in
    app.toml; ``nexpatch-app check --live`` fails when the two lists differ.
    """
    _check_name(name)
    if (
        not isinstance(description, str)
        or not description.strip()
        or len(description) > appconfig.TOOL_DESCRIPTION_MAX
        or "\n" in description
    ):
        raise ValueError(f"tool {name}: the description is one line of 1 to 200 characters")

    def register(fn: Callable[..., Any]) -> Callable[..., Any]:
        hints = typing.get_type_hints(fn)
        params = list(inspect.signature(fn).parameters.values())
        if not params or not _is_model(hints.get(params[0].name)):
            raise TypeError(f"tool {name}: the first parameter is typed with a Pydantic model")
        output = hints.get("return")
        if not _is_model(output):
            raise TypeError(f"tool {name}: the return type is a Pydantic model")
        call_param = None
        for param in params[1:]:
            if hints.get(param.name) is ToolCall:
                call_param = param.name
            elif param.default is inspect.Parameter.empty:
                raise TypeError(f"tool {name}: {param.name} is neither ToolCall nor optional")
        _add(Tool(name, description, fn, hints[params[0].name], output, call_param))
        return fn

    return register


def _check_name(name: object) -> None:
    if not isinstance(name, str) or not appconfig.TOOL_NAME_RE.match(name):
        raise ValueError(f"tool name {name!r}: 2 to 64 of a-z 0-9 _, starting with a letter")
    if name in appconfig.RESERVED_TOOLS:
        raise ValueError(
            f"tool name {name!r} is the kit's own (plan 049): {list(appconfig.RESERVED_TOOLS)}"
        )


def _add(found: Tool) -> None:
    name = found.name
    if name in _tools and _tools[name].fn is not found.fn:
        raise ValueError(f"tool {name} is registered twice")
    if name not in _tools and len(_tools) >= appconfig.PROVIDES_MAX:
        raise ValueError(f"at most {appconfig.PROVIDES_MAX} tools")
    _tools[name] = found


def job_tool(
    name: str,
    description: str,
    input_model: type[BaseModel],
    *,
    prepare: Callable[..., Any] | None = None,
) -> None:
    """Register a provided tool that starts a job (plan 049, D347): its
    ``[[provides]]`` entry names the kind (``job = "post"``, template jobs).
    A call checks the input against ``input_model``, queues the job with that
    input (or ``prepare(data, call)``, a dict, when given) and answers at once
    with ``{"job", "state", "href"}``; the chat follows it with ``job_status``.
    Who started it is the person the call is for, else the caller."""
    _check_name(name)
    if not _is_model(input_model):
        raise TypeError(f"tool {name}: input_model is a Pydantic model")
    if prepare is not None and not callable(prepare):
        raise TypeError(f"tool {name}: prepare is a function (data, call) -> dict")
    from nexpatch_app import agent

    _add(
        Tool(
            name,
            description,
            agent.start_job,
            input_model,
            agent.JobStarted,
            "call",
            starts_job=True,
            prepare=prepare,
        )
    )


def tools() -> list[Tool]:
    """The registered tools, in the order they were registered."""
    return list(_tools.values())


def data_export(fn: Callable[[str], Any]) -> Callable[[str], Any]:
    """Register what ``GET /_app/data/export?user=<email>`` returns: ``fn(email)``
    gives every record the app keeps about that person, as a list of dicts
    (sync or async). Usable as a decorator."""
    _data["export"] = fn
    return fn


def data_delete(fn: Callable[[str], Any]) -> Callable[[str], Any]:
    """Register what ``POST /_app/data/delete?user=<email>`` does: ``fn(email)``
    deletes (or anonymises) everything the app keeps about that person and
    returns how many records (an int; sync or async). Usable as a decorator."""
    _data["delete"] = fn
    return fn


async def _call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    if inspect.iscoroutinefunction(fn):
        return await fn(*args, **kwargs)
    result = await run_in_threadpool(fn, *args, **kwargs)
    if inspect.isawaitable(result):
        return await typing.cast(Awaitable[Any], result)
    return result


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message[:500]}, status_code=status)


def _validation_text(error: ValidationError) -> str:
    parts = []
    for item in error.errors()[:5]:
        where = ".".join(str(p) for p in item.get("loc", ())) or "body"
        parts.append(f"{where}: {item.get('msg', 'invalid')}")
    return "; ".join(parts)


# --- the routes -------------------------------------------------------------


def mount(app: FastAPI, config: appconfig.AppConfig) -> None:
    """Add contract 3's tool routes, and the data routes when ``[data]
    personal = true``. ``platform.setup`` calls it for contract 3 apps. The
    registries are read at each request, so tools registered after ``setup``
    count."""

    from nexpatch_app import agent

    reserved = {t.name: t for t in agent.mount(app, config)}

    async def list_tools() -> dict[str, Any]:
        listed = [t.describe(config) for t in tools()]
        listed += [t.describe() for t in reserved.values()]
        return {"contract": 3, "app": config.id, "tools": listed}

    async def run_tool(name: str, request: Request) -> JSONResponse:
        found = reserved.get(name) or _tools.get(name)
        if found is None:
            return _error(404, f"no tool {name!r}")
        body = await request.body()
        if len(body) > BODY_LIMIT:
            return _error(413, "the input is larger than 1 MiB")
        try:
            raw = json.loads(body or b"{}")
        except ValueError:
            return _error(400, "the input is not JSON")
        caller = request.headers.get(CALLER_HEADER, "")
        mine = _roles.of_call(config, caller, request.headers.get(ROLES_HEADER, ""))
        if _roles.refuse_tool(config, name, caller, mine, f"{TOOLS_PATH}/{name}"):
            return _error(403, f"no role of the caller may use the tool {name!r}")
        try:
            data = found.input_model.model_validate(raw)
        except ValidationError as e:
            return _error(400, _validation_text(e))
        call = ToolCall(
            caller=caller,
            user=request.headers.get(USER_HEADER, ""),
            email=request.headers.get(EMAIL_HEADER, ""),
            roles=mine,
        )
        kwargs = {found.call_param: call} if found.call_param else {}
        if found.starts_job:
            kwargs |= {"config": config, "tool": found}
        started = time.monotonic()
        status = 200
        try:
            result = await _call(found.fn, data, **kwargs)
            if isinstance(result, dict):
                result = found.output_model.model_validate(result)
            if not isinstance(result, found.output_model):
                status = 500
                return _error(500, f"tool {name} answered something that is not its output")
            return JSONResponse(result.model_dump(mode="json"))
        except ValidationError:
            status = 500
            return _error(500, f"tool {name}'s answer does not fit its output schema")
        except ToolError as e:
            status = e.status if 400 <= e.status < 600 else 400
            return _error(status, str(e))
        except Exception:
            status = 500
            log.exception("tool %s failed", name)
            return _error(500, f"tool {name} failed")
        finally:
            # Who, what, how it went; never the input or the answer.
            log.info(
                "tool %s from %s: %s in %d ms",
                name,
                call.caller or "-",
                status,
                (time.monotonic() - started) * 1000,
            )

    app.add_api_route(TOOLS_PATH, list_tools, methods=["GET"], include_in_schema=False)
    if config.roles:

        async def list_roles() -> dict[str, Any]:
            """What each role may do (plan 059); apphost reads it at deploy."""
            return config.describe_roles()

        app.add_api_route(
            appconfig.ROLES_PATH, list_roles, methods=["GET"], include_in_schema=False
        )
    app.add_api_route(TOOLS_PATH + "/{name}", run_tool, methods=["POST"], include_in_schema=False)
    # Plan 054 (D382): the file handoff; 404 unless the app offers it.
    from nexpatch_app import handoff

    handoff.mount(app)
    if config.personal:
        _mount_data(app, config)


def _user_param(request: Request) -> str | None:
    user = request.query_params.get("user", "").strip()
    return user if _EMAIL_RE.match(user) else None


def _mount_data(app: FastAPI, config: appconfig.AppConfig) -> None:
    async def export(request: Request) -> JSONResponse:
        user = _user_param(request)
        if user is None:
            return _error(400, "?user=<email> is required")
        fn = _data.get("export")
        if fn is None:
            return _error(501, "personal = true, but no platform.data_export handler")
        records = await _call(fn, user)
        if not isinstance(records, list):
            return _error(500, "the export handler did not return a list")
        log.info("data export: %d records", len(records))
        return JSONResponse({"user": user, "app": config.id, "records": jsonable_encoder(records)})

    async def delete(request: Request) -> JSONResponse:
        user = _user_param(request)
        if user is None:
            return _error(400, "?user=<email> is required")
        fn = _data.get("delete")
        if fn is None:
            return _error(501, "personal = true, but no platform.data_delete handler")
        deleted = await _call(fn, user)
        if isinstance(deleted, bool) or not isinstance(deleted, int):
            return _error(500, "the delete handler did not return a number")
        log.info("data delete: %d records", deleted)
        return JSONResponse({"user": user, "deleted": deleted})

    app.add_api_route(DATA_EXPORT_PATH, export, methods=["GET"], include_in_schema=False)
    app.add_api_route(DATA_DELETE_PATH, delete, methods=["POST"], include_in_schema=False)


# --- calling another app's tool ---------------------------------------------


def _relay() -> tuple[str, str]:
    base = os.environ.get("TOOLS_URL", "").strip().rstrip("/")
    if not base:
        raise ToolError(
            "TOOLS_URL is not set: apphost sets it for apps a person granted tools in "
            'site.toml (uses = ["<app>:<tool>"])',
            0,
        )
    for var in TOKEN_FILES:
        path = os.environ.get(var, "").strip()
        if path:
            try:
                token = Path(path).read_text(encoding="utf-8").strip()
            except OSError as e:
                raise ToolError(f"{var}: cannot read {path}: {e.strerror}", 0) from None
            if token:
                return base, token
    raise ToolError(f"no relay token: none of {list(TOKEN_FILES)} names a file", 0)


async def call_tool(
    app: str,
    tool_name: str,
    payload: BaseModel | dict[str, Any] | None = None,
    user: Any = None,
    *,
    timeout: float = 30.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Call another app's tool through the relay and return its output (JSON).

        out = await platform.call_tool("crm", "list_customers", {"open_only": True},
                                       user=platform.current_user(request))

    ``TOOLS_URL`` and ``TOOLS_API_KEY_FILE`` come from apphost for an app with
    a grant ``uses`` (``TOOLS`` lists the grants). The relay checks that a
    person granted this app ``"<app>:<tool>"`` in
    site.toml (else 403), checks ``payload`` against the tool's input schema
    (else 400) and passes on who the call is for: ``user`` is a
    ``platform.User`` or an email address (take it from the signed-in person,
    never from a form). Raises ``ToolError`` with the HTTP status (0 when the
    relay cannot be reached). ``transport`` is for tests.
    """
    base, token = _relay()
    if isinstance(payload, BaseModel):
        body: Any = payload.model_dump(mode="json")
    else:
        body = payload if payload is not None else {}
    headers = {"Authorization": f"Bearer {token}"}
    if user is not None:
        name = getattr(user, "name", None)
        email = getattr(user, "email", None)
        if name is None and email is None:
            text = str(user)
            name, email = ("", text) if "@" in text else (text, "")
        if name:
            headers[USER_HEADER] = name
        if email:
            headers[EMAIL_HEADER] = email
    if not isinstance(app, str) or not (appconfig.NAME_RE.match(app) or appconfig.ID_RE.match(app)):
        raise ToolError(f"app {app!r}: an app's name", 0)
    if not isinstance(tool_name, str) or not appconfig.TOOL_NAME_RE.match(tool_name):
        raise ToolError(f"tool {tool_name!r}: a tool's name", 0)
    url = f"{base}/tools/{quote(app, safe='')}/{quote(tool_name, safe='')}"
    async with httpx.AsyncClient(transport=transport, timeout=timeout, trust_env=False) as client:
        try:
            response = await client.post(url, json=body, headers=headers)
        except httpx.HTTPError as e:
            raise ToolError(f"the relay could not be reached: {type(e).__name__}", 0) from None
    try:
        data = response.json()
    except ValueError:
        data = None
    if response.status_code >= 400:
        message = ""
        if isinstance(data, dict):
            error = data.get("error")
            if isinstance(error, dict):
                error = error.get("message")
            message = str(error or "")[:200]
        raise ToolError(
            f"{app}:{tool_name}: {response.status_code}" + (f": {message}" if message else ""),
            response.status_code,
        )
    if not isinstance(data, dict):
        raise ToolError(f"{app}:{tool_name}: the answer is not a JSON object", response.status_code)
    return data
