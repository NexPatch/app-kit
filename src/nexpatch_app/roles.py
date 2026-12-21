"""Who has which of the app's roles (infra plan 059, D425-D433). ``platform``
gives an app ``roles_of``, ``require_role`` and ``may``; this module holds the
rules behind them and behind the kit's own refusal of a tool.

app.toml's ``[[role]]`` says what a role may do. The installation's site.toml
says who has it; apphost passes that as ``NEXPATCH_ACCESS``, one line of JSON::

    {"people": "log", "agents": "enforce",
     "access": [{"role": "maker", "groups": ["staff"], "agents": ["Iris"], "alone": false}]}

``people`` and ``agents`` are each ``enforce`` (refuse) or ``log`` (only log
what would be refused). An app with roles whose variable is missing or broken
fails closed: nobody has a role, and both enforce. A role in it that app.toml
does not have stops the app's start (``start``). An app without ``[[role]]``
never reads it.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable
from dataclasses import dataclass

from nexpatch_app import config as appconfig

log = logging.getLogger("nexpatch_app.access")

ACCESS_ENV = "NEXPATCH_ACCESS"
ENFORCE = "enforce"
LOG = "log"
AGENT_PREFIX = "agent:"
# The kit's own tools open to every caller with any role; job_cancel is not:
# a role names it (config.ROLE_KIT_TOOLS).
OPEN_TOOLS = tuple(t for t in appconfig.RESERVED_TOOLS if t not in appconfig.ROLE_KIT_TOOLS)

# The app's app.toml, from platform.setup; before it (a route declared at
# import) it is read from the file.
_config: appconfig.AppConfig | None = None


@dataclass(frozen=True)
class Access:
    """``NEXPATCH_ACCESS``, checked. The default is the closed one: nobody has
    a role, and people and agents are refused."""

    people: str = ENFORCE
    agents: str = ENFORCE
    # (role, the Keycloak groups that have it)
    groups: tuple[tuple[str, tuple[str, ...]], ...] = ()


class AccessError(ValueError):
    """``NEXPATCH_ACCESS`` is not what the contract says."""


class UnknownRole(AccessError):
    """A role app.toml's ``[[role]]`` does not have."""


def parse(text: str) -> Access:
    """Check the variable's JSON. Strict: anything unexpected in it refuses
    the whole of it, so a mistake never gives somebody a role."""
    try:
        data = json.loads(text)
    except ValueError:
        raise AccessError("not JSON") from None
    if not isinstance(data, dict):
        raise AccessError("not a JSON object")
    for key in ("people", "agents"):
        if data.get(key) not in (ENFORCE, LOG):
            raise AccessError(f"{key} is neither {ENFORCE!r} nor {LOG!r}")
    entries = data.get("access")
    if not isinstance(entries, list):
        raise AccessError("access is not a list")
    groups: dict[str, tuple[str, ...]] = {}
    for entry in entries:
        role = entry.get("role") if isinstance(entry, dict) else None
        if not isinstance(role, str) or not role:
            raise AccessError("an entry of access names no role")
        if role in groups:
            raise AccessError(f"access lists the role {role!r} twice")
        for key in ("groups", "agents"):
            names = entry.get(key, [])
            if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
                raise AccessError(f"access {role}: {key} is not a list of names")
        if not isinstance(entry.get("alone", False), bool):
            raise AccessError(f"access {role}: alone is neither true nor false")
        groups[role] = tuple(entry.get("groups", []))
    return Access(data["people"], data["agents"], tuple(groups.items()))


def _load(config: appconfig.AppConfig) -> Access:
    """The variable, checked against app.toml's roles."""
    text = os.environ.get(ACCESS_ENV, "").strip()
    if not text:
        raise AccessError("not set")
    found = parse(text)
    unknown = [role for role, _ in found.groups if role not in config.role_ids]
    if unknown:
        raise UnknownRole(f"it grants {unknown}; app.toml's [[role]] has {list(config.role_ids)}")
    return found


def access(config: appconfig.AppConfig) -> Access:
    """Who has which role now, for an app with roles; closed when the variable
    does not say."""
    try:
        return _load(config)
    except AccessError:
        return Access()


def start(config: appconfig.AppConfig) -> None:
    """``platform.setup``: remember app.toml, and look at the variable once. A
    role app.toml does not have stops the start; a missing or broken variable
    is logged, and nobody has a role."""
    global _config
    _config = config
    if not config.roles:
        return
    try:
        _load(config)
    except UnknownRole as e:
        raise UnknownRole(f"{ACCESS_ENV}: {e}") from None
    except AccessError as e:
        log.warning("%s: %s; nobody has a role in this app", ACCESS_ENV, e)


def declared() -> appconfig.AppConfig:
    """The app's app.toml: what ``setup`` got, before it the file."""
    return _config if _config is not None else appconfig.load()


def known(role: str) -> appconfig.AppConfig:
    """app.toml, after checking that it has this role: a misspelt one is an
    error, never a silent no."""
    config = declared()
    if role not in config.role_ids:
        raise UnknownRole(f"role {role!r} is not in app.toml's [[role]] {list(config.role_ids)}")
    return config


def of_groups(config: appconfig.AppConfig, groups: Iterable[str]) -> frozenset[str]:
    """The roles a person in these Keycloak groups has, includes expanded."""
    if not config.roles:
        return frozenset()
    mine = {g.strip().removeprefix("/") for g in groups}
    given = [role for role, names in access(config).groups if mine & set(names)]
    return config.expand_roles(given)


def held_by(config: appconfig.AppConfig, role: str) -> tuple[str, ...]:
    """The groups that have this role, also through a role that includes it,
    in site.toml's order."""
    found = [
        group
        for given, groups in access(config).groups
        if role in config.expand_roles([given])
        for group in groups
    ]
    return tuple(dict.fromkeys(found))


# --- the kit's own person routes and buttons ------------------------------------

# Cancel, Start again and Dismiss on a job's page: for a role that names this tool.
JOB_ACTIONS = "job_cancel"
# The agent window and its routes: for app.toml's [agent] role.
WINDOW = "agent_window"


def _of_app() -> appconfig.AppConfig | None:
    """app.toml when the app has roles, else None (also without an app.toml:
    a template drawn on its own)."""
    try:
        config = declared()
    except appconfig.AppTomlError:
        return None
    return config if config.roles else None


def _window_role(config: appconfig.AppConfig) -> str:
    return config.agent.role if config.agent is not None else ""


def _person_may(config: appconfig.AppConfig, user, what: str) -> bool:
    mine = of_groups(config, user.groups if user else ())
    if what == WINDOW:
        return _window_role(config) in mine
    return tool_allowed(config, what, mine)


def person_may(user, what: str) -> bool:
    """Whether to draw the kit's buttons for ``JOB_ACTIONS`` or ``WINDOW`` to
    this person: always in an app without roles and in ``log`` mode."""
    config = _of_app()
    return config is None or _person_may(config, user, what) or access(config).people == LOG


def refuse_person(user, what: str, path: str) -> bool:
    """Whether the kit's route behind such a button refuses this signed-in
    person; logs it when it does, or would in ``log`` mode."""
    config = _of_app()
    if config is None or _person_may(config, user, what):
        return False
    refused = access(config).people == ENFORCE
    role = _window_role(config) if what == WINDOW else ""
    log_decision(refused, who=who_of(user.name, user.email), path=path, role=role, tool=what)
    return refused


# --- a tool call --------------------------------------------------------------


def is_app(caller: str) -> bool:
    """Whether another app calls (a grant ``uses``): it carries no roles, its
    grant is the tool itself. The relay names an app by its id."""
    return bool(appconfig.ID_RE.fullmatch(caller))


def of_call(config: appconfig.AppConfig, caller: str, header: str) -> frozenset[str]:
    """The roles in ``X-NexPatch-Roles`` (the relay expanded the includes).
    Left out: ids app.toml does not have, and roles for people only."""
    if is_app(caller):
        return frozenset()
    ids = {part.strip() for part in header.split(",")}
    return frozenset(r.id for r in config.roles if r.id in ids and not r.people_only)


def tool_allowed(config: appconfig.AppConfig, tool: str, mine: frozenset[str]) -> bool:
    """Whether one of these roles may call the tool."""
    if tool in OPEN_TOOLS:
        return bool(mine)
    return any(tool in r.tools for r in config.roles if r.id in mine)


def refuse_tool(
    config: appconfig.AppConfig, tool: str, caller: str, mine: frozenset[str], path: str
) -> bool:
    """Whether the kit refuses this call; logs it when it does, or would in
    ``log`` mode. Everybody but another app needs a role, also a caller the
    relay did not name."""
    if not config.roles or is_app(caller) or tool_allowed(config, tool, mine):
        return False
    refused = access(config).agents == ENFORCE
    log_decision(refused, who=caller or "-", path=path, tool=tool)
    return refused


def agent_may(config: appconfig.AppConfig, caller: str, mine: frozenset[str], role: str) -> bool:
    """Whether a tool call may do what the role may: with the role, while
    agents are on ``log``, and for another app, whose grant is the tool
    itself (not what is for people only)."""
    if role in mine or access(config).agents == LOG:
        return True
    found = config.role(role)
    return is_app(caller) and found is not None and not found.people_only


def sees_result(config: appconfig.AppConfig, kind: str, caller: str, mine: frozenset[str]) -> bool:
    """Whether ``job_status``, open to every role, tells this caller what a
    job made: with a role that names a tool starting such jobs (``job`` in
    ``[[provides]]``); when no tool names the kind, one that names job_cancel."""
    if not config.roles or is_app(caller) or access(config).agents == LOG:
        return True
    starters = [p.name for p in config.provides if p.job == kind] or [JOB_ACTIONS]
    return any(tool_allowed(config, name, mine) for name in starters)


# --- the log line -------------------------------------------------------------


def who_of(name: str, email: str) -> str:
    """How the log names a person: the username, never an address."""
    return (name or email).split("@")[0] or "-"


def log_decision(refused: bool, *, who: str, path: str, role: str = "", tool: str = "") -> None:
    """One line per refusal, or per call ``log`` mode let through. With the
    kit's JSON logs (``telemetry.JsonFormatter``) these are the line's keys."""
    decision = "refused" if refused else "would_refuse"
    fields = {"event": "access", "decision": decision, "who": who}
    fields |= {"role": role} if role else {"tool": tool}
    fields["path"] = path
    what = f"role {role}" if role else f"tool {tool}"
    log.info("access %s: %s, %s, %s", decision, who, what, path, extra={"fields": fields})
