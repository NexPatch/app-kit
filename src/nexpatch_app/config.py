"""Read and check an app's ``app.toml`` (contract v1, v2 or v3); the image's labels.

Standard library only: CI and the Dockerfile run this module with a bare
Python, before (or without) the app's other packages.

    python -m nexpatch_app.config                # the labels, one per line
    python -m nexpatch_app.config --docker-args  # --build-arg flags for docker build
    python -m nexpatch_app.config --build-args   # KEY=value lines (build-push-action)
    python -m nexpatch_app.config --check        # in the Dockerfile: APP_* build args = app.toml

The published definition of the contract is ``contract/app.schema.json`` and
``contract/CONTRACT.md`` in NexPatch/app-kit; the rules below implement it,
and the kit's tests check that both agree. apphost refuses an image whose
labels break them. Rules that depend on the day (contract 3's ``review_by``
window, contract 1's end) are ``nexpatch-app check``'s, never this module's:
a running app never fails because a date passed.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import secrets
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

# The newest contract; every tool accepts all of CONTRACTS. `nexpatch-app new`
# writes the one app-template's template.toml names (2 when it names none).
# Contract 1 is accepted until every live app is on 2, at the latest 2027-03-31
# (NexPatch/infra plan 036, D249); contract 3 is plan 037 (D253-D258).
CONTRACT = 3
CONTRACTS = (1, 2, 3)
CONTRACT_1_UNTIL = dt.date(2027, 3, 31)

# The id: "app_" and 10 characters of Crockford's base32 (no i, l, o, u), so
# it reads aloud without doubt. Set once by `nexpatch-app new`, never changed.
ID_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
ID_RE = re.compile(r"^app_[0-9a-hjkmnp-tv-z]{10}$")
# app-template's own id. A repository made from the template must get its own
# (`nexpatch-app id`): an app named anything but "template" with this id is refused.
TEMPLATE_ID = "app_284zmvtnxm"

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,29}$")
RESERVED_NAMES = frozenset({"www", "api", "mcp", "oauth2", "admin", "apps", "bridge", "preview"})
# A person's Keycloak username, never a group.
OWNER_RE = re.compile(r"^[a-z][a-z0-9._-]{1,62}$")
KINDS = ("container", "static")
DESIGNS = ("nexpatch/1",)
TITLE_MAX = 60
DESCRIPTION_MAX = 200

HEALTH_RE = re.compile(r"^/[A-Za-z0-9._~/-]*$")
NEEDS = ("database", "volume", "model", "agents")
DEFAULT_PORT = 8000
DEFAULT_HEALTH = "/healthz"

# Contract v2: the template an app was made from (D248), and which kind each is.
TEMPLATES = ("page", "web", "jobs")
KIND_TEMPLATES = {"static": ("page",), "container": ("web", "jobs")}
# What a template needs at the least (a jobs app keeps its queue and files).
TEMPLATE_NEEDS = {"jobs": ("database", "volume")}
# Contract v2's fixed endpoints (D249); the health label names the ready path.
LIVE_PATH = "/_app/health/live"
READY_PATH = "/_app/health/ready"
METRICS_PATH = "/_app/metrics"
# infra#1396: apphost asks the old slot to drain after a switch (internal:
# apphost keeps /_app/health/ off the public routers).
DRAIN_PATH = "/_app/health/drain"

# Contract v3 (plan 037): owner and tier (D255), provided tools (D256), data (D258).
TIERS = ("internal", "showcase")
DEFAULT_TIER = "internal"
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
# review_by is at most this many days after the day it is checked (about six months).
REVIEW_MAX_DAYS = 183
# What `nexpatch-app new` sets: the day it runs plus this.
REVIEW_NEW_DAYS = 180
TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
TOOL_DESCRIPTION_MAX = 200
PROVIDES_MAX = 20
PROVIDES_KEYS = ("name", "description")
# Plan 049 (D347, D349): what a call does, the kind of job it starts, the view
# the chat draws with its answer. Optional keys of contract 3.
PROVIDES_OPTIONAL = ("effect", "job", "view")
EFFECTS = ("read", "change", "outside")
JOB_KIND_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
DATA_KEYS = ("personal", "owns", "reads_from")
OWNS_MAX = 10
OWNS_TEXT_MAX = 200
READS_FROM_RE = re.compile(
    r"^(nexana:[a-z][a-z0-9_-]{0,62}|keycloak:people|drive"
    r"|app:([a-z][a-z0-9-]{1,29}|app_[0-9a-hjkmnp-tv-z]{10}))$"
)
# Contract v3's fixed endpoints of a container app (app-kit answers them).
TOOLS_PATH = "/_app/tools"
DATA_EXPORT_PATH = "/_app/data/export"
DATA_DELETE_PATH = "/_app/data/delete"

# The agent's face (plan 049, D345-D349): optional keys of contract 3.
# panel (plan 051, D368): the kit's agent panel on the app's own pages; it is
# for people, so the image's label "agent" names only state and guide.
# start (plan 057, D408): the agent window's tiles, [[agent.start]] with the
# WORDS keys of a label and of what is asked (N4), and an optional icon.
# window (plan 057): the agent window is on in every container app with a
# database (the installation grants the agents); window = false turns it off;
# panel = true, plan 051's name, changes nothing.
# role (plan 059): the role a person needs to use the window, in an app with
# [[role]]; without it nobody gets the window there (the agent works with her
# own roles, so asking her can do more than the person may).
AGENT_KEYS = ("state", "guide", "panel", "start", "window", "waits", "role")
AGENT_START_KEYS = ("label", "ask", "icon")
AGENT_START_MAX = 4
AGENT_LABEL_KEYS = ("state", "guide")
GUIDE_RE = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9._/-]+\.md$")
# agent.md: the short part (before the first line that is exactly ---) is the
# MCP server's instructions; the long part is the reserved tool `guide`.
GUIDE_SHORT_MAX = 2000
GUIDE_LONG_MAX = 50000
VIEW_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")
VIEW_LAYOUTS = ("card", "table", "state", "job", "media")
VIEW_TEMPLATE_RE = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9._/-]+\.html$")
VIEW_KEYS = ("name", "layout", "template")
VIEWS_MAX = 20
VIEW_BYTES_MAX = 512 * 1024
# The kit's own tools; an app's [[provides]] never takes these names.
RESERVED_TOOLS = ("state", "guide", "job_status", "job_cancel")
# The state an app tells (D346).
STATE_SUMMARY_MAX = 200
STATE_TEXT_MAX = 120
STATE_ATTENTION_MAX = 20
STATE_COUNTS_MAX = 10
STATE_PATH = "/_app/state"
AGENT_PATH = "/_app/agent"
VIEWS_PATH = "/_app/views"
VIEW_MIME = "text/html;profile=mcp-app"

# The app's roles (plan 059, D427): [[role]], optional in contract 3, container
# apps. app.toml says what a role may do; the installation's site.toml says who
# has it (NEXPATCH_ACCESS). A role names tools of [[provides]], or the kit's
# job_cancel; the kit's other tools are open to every caller with any role.
ROLE_KEYS = ("id", "title", "description", "includes", "tools", "people_only")
ROLE_REQUIRED = ("id", "title", "description")
ROLE_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
ROLES_MAX = 6
ROLE_LANGUAGES = ("de", "en")
ROLE_KIT_TOOLS = ("job_cancel",)
ROLES_PATH = "/_app/roles"

AUDIENCES = ("members", "public")
RECIPIENT_RE = re.compile(
    r"^(mail:[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    r"|matrix:#[A-Za-z0-9._=-]+(:[A-Za-z0-9.-]+)?"
    r"|nexana:[A-Za-z0-9][A-Za-z0-9 ._-]{0,79})$"
)
FIELDS_RE = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9._/-]+\.json$")

# Contract v3's pages and side bar (plan 045, D311, D312): optional until
# 2027-02-01 (D316). Only what the frame needs: no routing, no access rules.
# gallery and workspace: plan 051 (D366).
LAYOUTS = ("page", "list", "form", "detail", "job", "gallery", "workspace")
# The look (plan 051, D365, D367): optional in contract 3, container apps.
# artwork is a key of the installation's [[brand.artwork]] (its own key, else
# its file name without the extension: "bioai-flock"; apphost looks it up and
# passes NEXPATCH_LOOK); density is how tight tables and lists are.
LOOK_KEYS = ("artwork", "density")
ARTWORK_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
DENSITIES = ("comfortable", "compact")
WORD_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# "/", or segments of letters, digits and . _ ~ - and {parameters}.
PAGE_PATH_RE = re.compile(r"^/$|^(/([A-Za-z0-9._~-]+|\{[a-z_][a-z0-9_]{0,31}\}))+$")
PAGE_PATH_MAX = 200
GROUP_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,63}$")
PAGES_MAX = 40
NAV_GROUPS_MAX = 10
PAGE_KEYS = ("path", "words", "layout", "group", "groups", "nav", "icon")
# A Lucide icon's name (plan 051, D365): "layout-template", "file-text".
ICON_RE = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
ICON_MAX = 48
NAV_KEYS = ("groups",)

COMMON_KEYS = ("contract", "id", "name", "kind", "owner", "title", "description", "design")
V2_KEYS = ("template",)
# Contract 3's keys only a container app has.
V3_CONTAINER_KEYS = ("provides", "pages", "nav", "agent", "views", "look", "role")
V3_KEYS = ("tier", "review_by", "data", *V3_CONTAINER_KEYS)
CONTAINER_KEYS = ("port", "health", "needs", *V3_CONTAINER_KEYS)
STATIC_KEYS = ("audience", "recipient", "fields")
KEYS = frozenset(COMMON_KEYS + V2_KEYS + V3_KEYS + CONTAINER_KEYS + STATIC_KEYS)

LABEL_PREFIX = "ai.nexpatch.app."
# The labels apphost reads, in this order; the build arg of each is APP_<KEY>.
# Contract v2 adds "template" (ai.nexpatch.app.template, APP_TEMPLATE); contract
# v3 adds "tier", "review_by", "personal" ("true" or "false") and "provides"
# (the tool names, comma-separated, in app.toml's order; "" for none).
LABEL_KEYS = ("name", "port", "health", "needs", "contract", "id", "owner", "kind", "design")
LABEL_KEYS_V2 = (*LABEL_KEYS, "template")
LABEL_KEYS_V3 = (*LABEL_KEYS_V2, "tier", "review_by", "personal", "provides")
# Plan 049: only an app with an agent's face ([agent] or [[views]]) carries
# these two, so an app without one keeps its Dockerfile. "agent" lists
# "state" and "guide" (those set), "views" the view names; "" for none.
LABEL_KEYS_AGENT = ("agent", "views")
# Plan 051: only an app with [look] carries "look" (the keys [look] sets, in
# that order: "artwork=bioai-flock,density=compact"), so apphost can pass
# NEXPATCH_LOOK.
LABEL_KEYS_LOOK = ("look",)
# Plan 059: only an app with [[role]] carries "roles" (the role ids,
# comma-separated, in app.toml's order).
LABEL_KEYS_ROLES = ("roles",)


class AppTomlError(ValueError):
    """app.toml breaks a rule of the app contract."""


@dataclass(frozen=True)
class Provided:
    """One ``[[provides]]`` entry (contract 3): a tool the app offers other apps
    and agents through the relay. Its schemas are served at ``/_app/tools``."""

    name: str
    description: str
    # plan 049: read, change or outside ("" = not said: an agent's call waits
    # for a person); the kind of job it starts; the view the chat draws
    effect: str = ""
    job: str = ""
    view: str = ""


@dataclass(frozen=True)
class StartTile:
    """A tile of the agent window's start (``[[agent.start]]``, plan 057,
    D408): ``label`` and ``ask`` are keys of the app's ``WORDS`` (the tile's
    words, what the agent is asked; ``{agent}`` and ``{page}`` are filled
    in), ``icon`` a Lucide name of the kit, "" for the kit's choice."""

    label: str
    ask: str
    icon: str = ""


@dataclass(frozen=True)
class AgentFace:
    """``[agent]`` (contract 3, plan 049): ``state`` serves ``/_app/state`` and
    the tool ``state``; ``guide`` is the path of agent.md (instructions and the
    tool ``guide``), "" for none; ``panel`` (plan 051, D368) puts the kit's
    agent panel on the app's overview and workspace pages."""

    state: bool = False
    guide: str = ""
    panel: bool = False
    start: tuple[StartTile, ...] = ()
    window: bool | None = None
    # Studio 2026-12-20: false leaves "Waits for you" out of the window on
    # every page (the app's own pages list what waits); the launcher's dot stays.
    waits: bool = True
    # plan 059: the role that may use the window ("" = not said)
    role: str = ""


@dataclass(frozen=True)
class View:
    """One ``[[views]]`` entry (contract 3, plan 049, D349): a page the chat
    draws with a tool's result, from a kit ``layout`` or the app's ``template``."""

    name: str
    layout: str = ""
    template: str = ""


@dataclass(frozen=True)
class Look:
    """``[look]`` (contract 3, plan 051, D367): ``artwork`` is a key of the
    installation's ``[[brand.artwork]]`` ("" = none: the glow), ``density``
    ``comfortable`` or ``compact`` ("" = not said: comfortable)."""

    artwork: str = ""
    density: str = ""

    @property
    def label(self) -> str:
        """The label ``look``: ``artwork=<key>,density=<density>``, those set."""
        return ",".join(f"{k}={getattr(self, k)}" for k in LOOK_KEYS if getattr(self, k))


@dataclass(frozen=True)
class Page:
    """One ``[[pages]]`` entry (contract 3, plan 045, D311): a page the frame
    knows. ``words`` is a key of the app's WORDS (its label and title),
    ``group`` one of ``[nav] groups`` ("" = the top, without a heading),
    ``groups`` the Keycloak groups that see its link (empty = everyone; the app
    still checks access itself), ``nav`` False = no side bar entry, ``icon``
    a Lucide icon's name for the side bar ("" = none; plan 051, D365)."""

    path: str
    words: str
    layout: str
    group: str = ""
    groups: tuple[str, ...] = ()
    nav: bool = True
    icon: str = ""

    @property
    def pattern(self) -> str:
        """The path with every parameter written ``{}``, to compare routes."""
        return re.sub(r"\{[^}]*\}", "{}", self.path)

    def matches(self, path: str) -> bool:
        """Whether a request's path is this page's (a parameter is one segment)."""
        mine = self.path.strip("/").split("/") if self.path != "/" else []
        theirs = path.strip("/").split("/") if path.strip("/") else []
        if len(mine) != len(theirs):
            return False
        return all((m.startswith("{") and t) or m == t for m, t in zip(mine, theirs, strict=True))


@dataclass(frozen=True)
class RoleText:
    """A role's title or description, in both of the platform's languages."""

    de: str
    en: str


@dataclass(frozen=True)
class Role:
    """One ``[[role]]`` entry (contract 3, plan 059, D427): what a person or an
    agent with this role may do. ``includes`` are roles whose rights it has
    too, ``tools`` the provided tools it may call, ``people_only`` True: no
    agent ever gets it. Who has it is the installation's (site.toml)."""

    id: str
    title: RoleText
    description: RoleText
    includes: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    people_only: bool = False


@dataclass(frozen=True)
class DataRules:
    """``[data]`` (contract 3, D258): what the app keeps and where shared data comes from."""

    personal: bool = False
    owns: tuple[str, ...] = ()
    reads_from: tuple[str, ...] = ()


@dataclass(frozen=True)
class AppConfig:
    """A checked app.toml."""

    id: str
    name: str
    kind: str
    owner: str
    title: str
    description: str
    design: str = DESIGNS[0]
    contract: int = CONTRACT
    # contract v2: page, web or jobs; "" in a contract 1 file
    template: str = ""
    # container
    port: int = DEFAULT_PORT
    health: str = DEFAULT_HEALTH
    needs: tuple[str, ...] = field(default_factory=tuple)
    # static
    audience: str = ""
    recipient: str = ""
    fields: str = ""
    # contract v3; tier "" and review_by "" in a contract 1 or 2 file
    tier: str = ""
    review_by: str = ""
    provides: tuple[Provided, ...] = ()
    data: DataRules | None = None
    # contract v3, optional (plan 045): the pages and the side bar's groups
    pages: tuple[Page, ...] = ()
    nav_groups: tuple[str, ...] = ()
    # contract v3, optional (plan 049): the agent's face
    agent: AgentFace | None = None
    views: tuple[View, ...] = ()
    # contract v3, optional (plan 051): the look
    look: Look | None = None
    # contract v3, optional (plan 059): the app's roles
    roles: tuple[Role, ...] = ()

    @property
    def personal(self) -> bool:
        """True when ``[data] personal = true`` (contract 3)."""
        return bool(self.data and self.data.personal)

    @property
    def tool_names(self) -> tuple[str, ...]:
        """The names in ``[[provides]]``, in order."""
        return tuple(p.name for p in self.provides)

    @property
    def has_agent_face(self) -> bool:
        """True with ``[agent]`` or ``[[views]]`` (plan 049)."""
        return self.agent is not None or bool(self.views)

    @property
    def view_names(self) -> tuple[str, ...]:
        """The names in ``[[views]]``, in order."""
        return tuple(v.name for v in self.views)

    def provided(self, name: str) -> Provided | None:
        """The ``[[provides]]`` entry of a tool, or None."""
        return next((p for p in self.provides if p.name == name), None)

    @property
    def role_ids(self) -> tuple[str, ...]:
        """The ids in ``[[role]]``, in order."""
        return tuple(r.id for r in self.roles)

    def role(self, role_id: str) -> Role | None:
        """The ``[[role]]`` entry with this id, or None."""
        return next((r for r in self.roles if r.id == role_id), None)

    def expand_roles(self, ids: Iterable[str]) -> frozenset[str]:
        """These roles and every role they include, directly or not. An id
        app.toml does not have is left out."""
        found: set[str] = set()
        waiting = list(ids)
        while waiting:
            role = self.role(waiting.pop())
            if role is not None and role.id not in found:
                found.add(role.id)
                waiting += role.includes
        return frozenset(found)

    def describe_roles(self) -> dict[str, object]:
        """What ``GET /_app/roles`` answers (plan 059)."""
        return {
            "contract": 3,
            "app": self.id,
            "roles": [
                {
                    "id": r.id,
                    "title": {"de": r.title.de, "en": r.title.en},
                    "description": {"de": r.description.de, "en": r.description.en},
                    "includes": list(r.includes),
                    "tools": list(r.tools),
                    "people_only": r.people_only,
                }
                for r in self.roles
            ],
        }

    @property
    def jobs_offered(self) -> bool:
        """True when a provided tool starts a job: the kit then serves
        ``job_status`` and ``job_cancel``."""
        return any(p.job for p in self.provides)

    def _values(self) -> dict[str, str]:
        return {
            "name": self.name,
            "port": str(self.port),
            "health": self.health,
            "needs": ",".join(self.needs),
            "contract": str(self.contract),
            "id": self.id,
            "owner": self.owner,
            "kind": self.kind,
            "design": self.design,
            "template": self.template,
            "tier": self.tier,
            "review_by": self.review_by,
            "personal": "true" if self.personal else "false",
            "provides": ",".join(self.tool_names),
            "agent": ",".join(
                k for k in AGENT_LABEL_KEYS if self.agent is not None and getattr(self.agent, k)
            ),
            "views": ",".join(self.view_names),
            "look": self.look.label if self.look else "",
            "roles": ",".join(self.role_ids),
        }

    @property
    def label_keys(self) -> tuple[str, ...]:
        """The label keys of this app's contract (v2 adds ``template``, v3 adds
        ``tier``, ``review_by``, ``personal`` and ``provides``; an app with an
        agent's face also ``agent`` and ``views``, plan 049; an app with
        ``[look]`` also ``look``, plan 051; an app with ``[[role]]`` also
        ``roles``, plan 059)."""
        keys = {1: LABEL_KEYS, 2: LABEL_KEYS_V2}.get(self.contract, LABEL_KEYS_V3)
        if self.has_agent_face:
            keys = (*keys, *LABEL_KEYS_AGENT)
        if self.look:
            keys = (*keys, *LABEL_KEYS_LOOK)
        return (*keys, *LABEL_KEYS_ROLES) if self.roles else keys

    def labels(self) -> dict[str, str]:
        """The image's labels ``ai.nexpatch.app.*`` (container apps only)."""
        self._require_container()
        values = self._values()
        return {LABEL_PREFIX + key: values[key] for key in self.label_keys}

    def build_args(self) -> dict[str, str]:
        """The Dockerfile's build arguments that become the labels."""
        self._require_container()
        values = self._values()
        return {"APP_" + key.upper(): values[key] for key in self.label_keys}

    def _require_container(self) -> None:
        if self.kind != "container":
            raise AppTomlError(f'kind is "{self.kind}": only container apps have an image')


def new_id() -> str:
    """A fresh app id: ``app_`` and 10 random characters (50 bits)."""
    return "app_" + "".join(secrets.choice(ID_ALPHABET) for _ in range(10))


def _text(data: dict, key: str, limit: int) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise AppTomlError(f"{key} {value!r}: a text of 1 to {limit} characters")
    if "\n" in value or "\r" in value:
        raise AppTomlError(f"{key}: one line")
    return value


def parse(data: dict) -> AppConfig:
    """Check a parsed app.toml and return it as an AppConfig."""
    if not isinstance(data, dict):
        raise AppTomlError("app.toml is not a table")
    unknown = sorted(set(data) - KEYS)
    if unknown:
        raise AppTomlError(f"unknown keys {unknown}; the contract has only {sorted(KEYS)}")

    contract = data.get("contract")
    if contract is None:
        raise AppTomlError(
            "contract is missing: app.toml follows contract v3 (contract = 3, id, kind, "
            "template, owner, tier, review_by, title, description, design, [data]); see "
            "NexPatch/app-kit contract/CONTRACT.md, 'Migrate'"
        )
    if isinstance(contract, bool) or contract not in CONTRACTS:
        raise AppTomlError(f"contract {contract!r}: this kit knows contracts {list(CONTRACTS)}")

    app_id = data.get("id")
    if not isinstance(app_id, str) or not ID_RE.match(app_id):
        raise AppTomlError(
            f"id {app_id!r}: 'app_' and 10 characters of 0-9 a-z without i, l, o, u "
            "(make one with `nexpatch-app id`)"
        )

    name = data.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise AppTomlError(
            f"name {name!r}: lowercase letters, digits and '-', 2 to 30 characters, "
            "starting with a letter"
        )
    if name in RESERVED_NAMES:
        raise AppTomlError(f"name {name!r} is reserved: {sorted(RESERVED_NAMES)}")
    if app_id == TEMPLATE_ID and name != "template":
        raise AppTomlError("id is app-template's: give this app its own (`nexpatch-app id`)")

    kind = data.get("kind")
    if kind not in KINDS:
        raise AppTomlError(f"kind {kind!r}: one of {list(KINDS)}")
    template = _template(data, contract, kind)

    owner = data.get("owner")
    if not isinstance(owner, str) or not OWNER_RE.match(owner):
        raise AppTomlError(
            f"owner {owner!r}: a person's Keycloak username (lowercase, 2 to 63 characters "
            "of a-z 0-9 . _ -, starting with a letter), not a group"
        )

    title = _text(data, "title", TITLE_MAX)
    description = _text(data, "description", DESCRIPTION_MAX)

    design = data.get("design")
    if design not in DESIGNS:
        raise AppTomlError(f"design {design!r}: one of {list(DESIGNS)}")
    v3 = _v3(data, contract, kind)

    common = dict(
        id=app_id,
        name=name,
        kind=kind,
        owner=owner,
        title=title,
        description=description,
        design=design,
        contract=contract,
        template=template,
        **v3,
    )
    if kind == "container":
        return AppConfig(**common, **_container(data, contract, template))
    return AppConfig(**common, **_static(data))


def _template(data: dict, contract: int, kind: str) -> str:
    """Contract 1 has no template; contracts 2 and 3 need one that fits the kind."""
    template = data.get("template")
    if contract == 1:
        if "template" in data:
            raise AppTomlError("template is contract 2's: set contract = 2 (or remove template)")
        return ""
    if template not in TEMPLATES:
        raise AppTomlError(f"template {template!r}: one of {list(TEMPLATES)} (contract 2 and 3)")
    if template not in KIND_TEMPLATES[kind]:
        raise AppTomlError(
            f'template "{template}" is not for kind = "{kind}": '
            f"{kind} apps use {list(KIND_TEMPLATES[kind])}"
        )
    return template


def parse_date(value: object, key: str = "review_by") -> dt.date:
    """An ISO date ``YYYY-MM-DD`` written as a TOML string."""
    if isinstance(value, dt.date):
        raise AppTomlError(f'{key} {value}: write the date in quotes, {key} = "{value}"')
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise AppTomlError(f'{key} {value!r}: a date "YYYY-MM-DD"')
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        raise AppTomlError(f"{key} {value!r} is not a day of the calendar") from None


def _one_line(value: object, what: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise AppTomlError(f"{what} {value!r}: a text of 1 to {limit} characters")
    if "\n" in value or "\r" in value:
        raise AppTomlError(f"{what}: one line")
    return value


def _v3(data: dict, contract: int, kind: str) -> dict:
    """Contract 3's keys (plan 037): tier, review_by, [[provides]], [data]."""
    if contract < 3:
        wrong = [k for k in V3_KEYS if k in data]
        if wrong:
            raise AppTomlError(f"{wrong}: contract 3's keys; set contract = 3 (or remove them)")
        return {}

    tier = data.get("tier", DEFAULT_TIER)
    if tier not in TIERS:
        raise AppTomlError(f"tier {tier!r}: one of {list(TIERS)}")

    if "review_by" not in data:
        raise AppTomlError(
            'review_by is missing: the day the owner confirms the app is still needed, "YYYY-MM-DD"'
            f", at most {REVIEW_MAX_DAYS} days ahead"
        )
    review_by = data["review_by"]
    parse_date(review_by)

    provides = data.get("provides", [])
    if kind != "container" and "provides" in data:
        raise AppTomlError('provides: only for kind = "container" (a static app serves no tools)')
    if not isinstance(provides, list) or not all(isinstance(p, dict) for p in provides):
        raise AppTomlError("provides: [[provides]] tables, each with name and description")
    if len(provides) > PROVIDES_MAX:
        raise AppTomlError(f"provides: at most {PROVIDES_MAX} tools, not {len(provides)}")
    if kind != "container" and ("agent" in data or "views" in data):
        raise AppTomlError(
            '[agent] and [[views]]: only for kind = "container" (plan 049; a static app '
            "offers agents nothing)"
        )
    views = _views(data.get("views"))
    view_names = {v.name for v in views}
    template = data.get("template", "")
    tools = []
    for entry in provides:
        unknown = sorted(set(entry) - set(PROVIDES_KEYS) - set(PROVIDES_OPTIONAL))
        if unknown:
            raise AppTomlError(
                f"provides: unknown keys {unknown}; only {list(PROVIDES_KEYS + PROVIDES_OPTIONAL)}"
                f" (the app serves the schemas at {TOOLS_PATH})"
            )
        name = entry.get("name")
        if not isinstance(name, str) or not TOOL_NAME_RE.match(name):
            raise AppTomlError(
                f"provides: name {name!r}: 2 to 64 of a-z 0-9 _, starting with a letter"
            )
        if name in RESERVED_TOOLS:
            raise AppTomlError(
                f"provides: {name!r} is the kit's own tool (plan 049): the reserved names are "
                f"{list(RESERVED_TOOLS)}"
            )
        description = _one_line(
            entry.get("description"), f"provides {name}: description", TOOL_DESCRIPTION_MAX
        )
        effect = entry.get("effect", "")
        if "effect" in entry and effect not in EFFECTS:
            raise AppTomlError(
                f"provides {name}: effect {effect!r}: one of {list(EFFECTS)} (read: nothing "
                "changes; change: the app's own data; outside: something leaves our systems)"
            )
        job = entry.get("job", "")
        if "job" in entry:
            if not isinstance(job, str) or not JOB_KIND_RE.match(job):
                raise AppTomlError(f"provides {name}: job {job!r}: the name of a kind of job")
            if template != "jobs":
                raise AppTomlError(
                    f'provides {name}: job is for template = "jobs" (the kit\'s queue starts it)'
                )
        view = entry.get("view", "")
        if "view" in entry:
            if not isinstance(view, str) or view not in view_names:
                raise AppTomlError(
                    f"provides {name}: view {view!r} is not in [[views]] {sorted(view_names)}"
                )
        tools.append(Provided(name, description, effect, job, view))
    names = [t.name for t in tools]
    doubles = sorted({n for n in names if names.count(n) > 1})
    if doubles:
        raise AppTomlError(f"provides: {doubles} named more than once")

    rules = _data_rules(data.get("data"))
    if tier == "showcase" and not rules.owns:
        raise AppTomlError(
            'tier = "showcase" needs [data] owns: the data the app is the source of truth for'
        )
    if kind != "container" and "look" in data:
        raise AppTomlError('[look]: only for kind = "container" (plan 051; the kit draws it)')
    if kind != "container" and ("pages" in data or "nav" in data):
        raise AppTomlError(
            '[[pages]] and [nav]: only for kind = "container" (a static app is one page)'
        )
    if kind != "container" and "role" in data:
        raise AppTomlError(
            '[[role]]: only for kind = "container" (plan 059; a static app is one page)'
        )
    pages, nav_groups = _pages(data.get("pages"), data.get("nav"))
    roles = _roles(data.get("role"), names)
    agent = _agent(data.get("agent"))
    if agent is not None and agent.role and agent.role not in [r.id for r in roles]:
        raise AppTomlError(
            f"agent.role {agent.role!r}: not a [[role]] of this app {[r.id for r in roles]}"
        )
    return {
        "tier": tier,
        "review_by": review_by,
        "provides": tuple(tools),
        "data": rules,
        "pages": pages,
        "nav_groups": nav_groups,
        "agent": agent,
        "views": views,
        "look": _look(data.get("look")),
        "roles": roles,
    }


def _roles(entries: object, tool_names: list[str]) -> tuple[Role, ...]:
    """``[[role]]`` (plan 059, D427), optional: what each role may do."""
    if entries is None:
        return ()
    if not isinstance(entries, list) or not all(isinstance(r, dict) for r in entries):
        raise AppTomlError("role: [[role]] tables, each with id, title and description")
    if len(entries) > ROLES_MAX:
        raise AppTomlError(f"role: at most {ROLES_MAX} roles, not {len(entries)}")
    roles = []
    for entry in entries:
        unknown = sorted(set(entry) - set(ROLE_KEYS))
        if unknown:
            raise AppTomlError(
                f"role: unknown keys {unknown}; only {list(ROLE_KEYS)} (who has a role is "
                "in the installation's site.toml)"
            )
        role_id = entry.get("id")
        if not isinstance(role_id, str) or not ROLE_ID_RE.fullmatch(role_id):
            raise AppTomlError(
                f"role: id {role_id!r}: 2 to 32 of a-z 0-9 -, starting with a letter"
            )
        people_only = entry.get("people_only", False)
        if not isinstance(people_only, bool):
            raise AppTomlError(f"role {role_id}: people_only {people_only!r}: true or false")
        roles.append(
            Role(
                id=role_id,
                title=_role_text(entry.get("title"), f"role {role_id}: title", TITLE_MAX),
                description=_role_text(
                    entry.get("description"), f"role {role_id}: description", DESCRIPTION_MAX
                ),
                includes=_role_names(entry.get("includes", []), f"role {role_id}: includes"),
                tools=_role_names(entry.get("tools", []), f"role {role_id}: tools"),
                people_only=people_only,
            )
        )
    ids = [r.id for r in roles]
    doubles = sorted({i for i in ids if ids.count(i) > 1})
    if doubles:
        raise AppTomlError(f"role: {doubles} named more than once")
    by_id = {r.id: r for r in roles}
    for role in roles:
        wrong = [i for i in role.includes if i not in by_id]
        if wrong:
            raise AppTomlError(f"role {role.id}: includes {wrong}: not roles of this app {ids}")
        wrong = [t for t in role.tools if t not in tool_names and t not in ROLE_KIT_TOOLS]
        if wrong:
            raise AppTomlError(
                f"role {role.id}: tools {wrong}: neither in [[provides]] {tool_names} nor "
                f"{list(ROLE_KIT_TOOLS)} (the kit's other tools are open to every role)"
            )
    _no_role_cycle(by_id)
    for role in roles:
        only = [i for i in role.includes if by_id[i].people_only]
        if only and not role.people_only:
            raise AppTomlError(
                f"role {role.id}: includes {only}, which is for people only: set "
                "people_only = true here too"
            )
    if roles:
        named = {t for r in roles for t in r.tools}
        orphans = [t for t in tool_names if t not in named]
        if orphans:
            raise AppTomlError(
                f"provides: {orphans} named by no [[role]]: nobody could call them; add each to "
                "the tools of a role"
            )
    return tuple(roles)


def _role_text(value: object, what: str, limit: int) -> RoleText:
    if not isinstance(value, dict) or set(value) != set(ROLE_LANGUAGES):
        raise AppTomlError(f'{what} {value!r}: a table {{ de = "...", en = "..." }}')
    return RoleText(**{la: _one_line(value[la], f"{what}.{la}", limit) for la in ROLE_LANGUAGES})


def _role_names(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise AppTomlError(f"{what} {value!r}: a list of names")
    if len(set(value)) != len(value):
        raise AppTomlError(f"{what} {value}: each one once")
    return tuple(value)


def _no_role_cycle(by_id: dict[str, Role]) -> None:
    def walk(role_id: str, path: tuple[str, ...]) -> None:
        if role_id in path:
            circle = " -> ".join((*path[path.index(role_id) :], role_id))
            raise AppTomlError(f"role: includes go in a circle: {circle}")
        for included in by_id[role_id].includes:
            walk(included, (*path, role_id))

    for role_id in by_id:
        walk(role_id, ())


def _agent(table: object) -> AgentFace | None:
    """``[agent]`` (plan 049), optional: what agents get besides the tools."""
    if table is None:
        return None
    if not isinstance(table, dict):
        raise AppTomlError(
            'agent: a table [agent] with state = true, guide = "agent.md" and/or panel = true'
        )
    unknown = sorted(set(table) - set(AGENT_KEYS))
    if unknown:
        raise AppTomlError(f"agent: unknown keys {unknown}; only {list(AGENT_KEYS)}")
    state = table.get("state", False)
    if not isinstance(state, bool):
        raise AppTomlError(f"agent.state {state!r}: true or false")
    guide = table.get("guide", "")
    if "guide" in table and (not isinstance(guide, str) or not GUIDE_RE.match(guide)):
        raise AppTomlError(
            f"agent.guide {guide!r}: the path of a Markdown file in the app's folder, "
            "such as 'agent.md'"
        )
    panel = table.get("panel", False)
    if not isinstance(panel, bool):
        raise AppTomlError(f"agent.panel {panel!r}: true or false")
    start = _agent_start(table.get("start"))
    window = table.get("window")
    if window is not None and not isinstance(window, bool):
        raise AppTomlError(f"agent.window {window!r}: true or false")
    waits = table.get("waits", True)
    if not isinstance(waits, bool):
        raise AppTomlError(f"agent.waits {waits!r}: true or false")
    role = table.get("role", "")
    if "role" in table and (not isinstance(role, str) or not ROLE_ID_RE.fullmatch(role)):
        raise AppTomlError(f"agent.role {role!r}: the id of a [[role]], such as 'maker'")
    if not state and not guide and not panel and window is None and not start and not role:
        raise AppTomlError(
            'agent: say what agents get: state = true (the tool `state`), guide = "agent.md"'
            " (the instructions and the tool `guide`), panel = true (the agent in the app's"
            " pages), or more of them"
        )
    return AgentFace(
        state=state,
        guide=guide,
        panel=panel,
        start=start,
        window=window,
        waits=waits,
        role=role,
    )


def window_on(cfg: AppConfig) -> bool:
    """Whether the app has the agent window (infra plan 057): every container
    app with a database, unless ``[agent] window = false``. It shows once the
    installation grants the app an agent (``NEXPATCH_AGENTS``)."""
    if cfg.kind != "container" or "database" not in cfg.needs:
        return False
    return not (cfg.agent is not None and cfg.agent.window is False)


def _agent_start(value: object) -> tuple[StartTile, ...]:
    """``[[agent.start]]`` (plan 057, D408), optional: at most four tiles."""
    if value is None:
        return ()
    if not isinstance(value, list):
        raise AppTomlError("agent.start: an array of tables [[agent.start]]")
    if len(value) > AGENT_START_MAX:
        raise AppTomlError(f"agent.start: at most {AGENT_START_MAX} tiles")
    tiles = []
    for i, tile in enumerate(value):
        where = f"agent.start[{i}]"
        if not isinstance(tile, dict):
            raise AppTomlError(f"{where}: a table with label, ask and optional icon")
        unknown = sorted(set(tile) - set(AGENT_START_KEYS))
        if unknown:
            raise AppTomlError(f"{where}: unknown keys {unknown}; only {list(AGENT_START_KEYS)}")
        for key in ("label", "ask"):
            word = tile.get(key)
            if not isinstance(word, str) or not WORD_KEY_RE.match(word):
                raise AppTomlError(
                    f"{where}.{key} {word!r}: the key of a word in the app's WORDS"
                    " (a-z 0-9 _), such as 'start_post'"
                )
        icon = tile.get("icon", "")
        if "icon" in tile and (not isinstance(icon, str) or not ICON_RE.match(icon)):
            raise AppTomlError(f"{where}.icon {icon!r}: a Lucide icon's name, such as 'film'")
        tiles.append(StartTile(label=tile["label"], ask=tile["ask"], icon=icon))
    return tuple(tiles)


def _look(table: object) -> Look | None:
    """``[look]`` (plan 051, D367), optional: the app's picture and density."""
    if table is None:
        return None
    if not isinstance(table, dict):
        raise AppTomlError('look: a table [look] with artwork = "<key>" and/or density')
    unknown = sorted(set(table) - set(LOOK_KEYS))
    if unknown:
        raise AppTomlError(f"look: unknown keys {unknown}; only {list(LOOK_KEYS)}")
    artwork = table.get("artwork", "")
    if "artwork" in table and (not isinstance(artwork, str) or not ARTWORK_KEY_RE.match(artwork)):
        raise AppTomlError(
            f"look.artwork {artwork!r}: a key of the installation's [[brand.artwork]] "
            "(1 to 40 of a-z 0-9 -), such as 'bioai-flock'"
        )
    density = table.get("density", "")
    if "density" in table and density not in DENSITIES:
        raise AppTomlError(f"look.density {density!r}: one of {list(DENSITIES)}")
    if not artwork and not density:
        raise AppTomlError(
            'look: say what the app looks like: artwork = "<key>", density = "compact", or both'
        )
    return Look(artwork=artwork, density=density)


def _views(views: object) -> tuple[View, ...]:
    """``[[views]]`` (plan 049, D349), optional."""
    if views is None:
        return ()
    if not isinstance(views, list) or not all(isinstance(v, dict) for v in views):
        raise AppTomlError("views: [[views]] tables, each with name and layout (or template)")
    if len(views) > VIEWS_MAX:
        raise AppTomlError(f"views: at most {VIEWS_MAX} views, not {len(views)}")
    out = []
    for entry in views:
        unknown = sorted(set(entry) - set(VIEW_KEYS))
        if unknown:
            raise AppTomlError(f"views: unknown keys {unknown}; only {list(VIEW_KEYS)}")
        name = entry.get("name")
        if not isinstance(name, str) or not VIEW_NAME_RE.match(name):
            raise AppTomlError(
                f"views: name {name!r}: 2 to 40 of a-z 0-9 _ -, starting with a letter"
            )
        if ("layout" in entry) == ("template" in entry):
            raise AppTomlError(f"views {name}: either layout or template, exactly one")
        layout = entry.get("layout", "")
        if "layout" in entry and layout not in VIEW_LAYOUTS:
            raise AppTomlError(f"views {name}: layout {layout!r}: one of {list(VIEW_LAYOUTS)}")
        if layout == "job" and name != "job":
            raise AppTomlError(
                f'views {name}: the job layout\'s view is named "job": only the page of that '
                "view may follow the job with job_status"
            )
        template = entry.get("template", "")
        if "template" in entry and (
            not isinstance(template, str) or not VIEW_TEMPLATE_RE.match(template)
        ):
            raise AppTomlError(
                f"views {name}: template {template!r}: the path of an HTML file in the app's "
                "folder, such as 'app/views/post.html'"
            )
        out.append(View(name, layout, template))
    names = [v.name for v in out]
    doubles = sorted({n for n in names if names.count(n) > 1})
    if doubles:
        raise AppTomlError(f"views: {doubles} named more than once")
    return tuple(out)


def _word_keys(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise AppTomlError(f"{what}: a list of word keys")
    for v in value:
        if not WORD_KEY_RE.match(v):
            raise AppTomlError(
                f"{what}: {v!r} is not a word key (a-z 0-9 _, starting with a letter)"
            )
    if len(set(value)) != len(value):
        raise AppTomlError(f"{what} {value}: each one once")
    return tuple(value)


def _pages(pages: object, nav: object) -> tuple[tuple[Page, ...], tuple[str, ...]]:
    """``[[pages]]`` and ``[nav]`` (plan 045, D311, D312), both optional."""
    nav_given = nav is not None
    if nav is None:
        nav = {}
    if not isinstance(nav, dict):
        raise AppTomlError("nav: a table [nav] with groups = [...]")
    unknown = sorted(set(nav) - set(NAV_KEYS))
    if unknown:
        raise AppTomlError(f"nav: unknown keys {unknown}; only {list(NAV_KEYS)}")
    nav_groups = _word_keys(nav.get("groups", []), "nav.groups")
    if len(nav_groups) > NAV_GROUPS_MAX:
        raise AppTomlError(f"nav.groups: at most {NAV_GROUPS_MAX} groups")
    if pages is None:
        if nav_given:
            raise AppTomlError("[nav] without [[pages]]: declare the pages its groups hold")
        return (), ()
    if not isinstance(pages, list) or not all(isinstance(p, dict) for p in pages):
        raise AppTomlError("pages: [[pages]] tables, each with path, words and layout")
    if len(pages) > PAGES_MAX:
        raise AppTomlError(f"pages: at most {PAGES_MAX} pages, not {len(pages)}")
    out: list[Page] = []
    for entry in pages:
        unknown = sorted(set(entry) - set(PAGE_KEYS))
        if unknown:
            raise AppTomlError(
                f"pages: unknown keys {unknown}; only {list(PAGE_KEYS)} (routing and access "
                "stay in the app)"
            )
        path = entry.get("path")
        if not isinstance(path, str) or len(path) > PAGE_PATH_MAX or not PAGE_PATH_RE.match(path):
            raise AppTomlError(
                f"pages: path {path!r}: '/' or segments of a-z A-Z 0-9 . _ ~ - and "
                "{parameters}, such as '/posts/{id}'"
            )
        if path.startswith(("/_app", "/_kit", "/_brand", "/static", "/api", "/.well-known")):
            raise AppTomlError(f"pages: path {path!r} is the platform's or a machine's, not a page")
        word = entry.get("words")
        if not isinstance(word, str) or not WORD_KEY_RE.match(word):
            raise AppTomlError(
                f"pages {path}: words {word!r}: a key of the app's WORDS (a-z 0-9 _)"
            )
        layout = entry.get("layout")
        if layout not in LAYOUTS:
            raise AppTomlError(f"pages {path}: layout {layout!r}: one of {list(LAYOUTS)}")
        group = entry.get("group", "")
        if group != "" and group not in nav_groups:
            raise AppTomlError(
                f"pages {path}: group {group!r} is not in [nav] groups {list(nav_groups)}"
            )
        groups = entry.get("groups", [])
        if not isinstance(groups, list) or not all(
            isinstance(g, str) and GROUP_NAME_RE.match(g) for g in groups
        ):
            raise AppTomlError(f"pages {path}: groups {groups!r}: a list of Keycloak group names")
        in_nav = entry.get("nav", True)
        if not isinstance(in_nav, bool):
            raise AppTomlError(f"pages {path}: nav {in_nav!r}: true or false")
        if in_nav and "{" in path:
            raise AppTomlError(
                f"pages {path}: a page with a parameter is reached from another page: "
                "set nav = false"
            )
        icon = entry.get("icon", "")
        if "icon" in entry and (
            not isinstance(icon, str) or len(icon) > ICON_MAX or not ICON_RE.match(icon)
        ):
            raise AppTomlError(
                f"pages {path}: icon {icon!r}: a Lucide icon's name, such as 'layout-template'"
            )
        out.append(Page(path, word, layout, group, tuple(groups), in_nav, icon))
    patterns = [p.pattern for p in out]
    doubles = sorted({p for p in patterns if patterns.count(p) > 1})
    if doubles:
        raise AppTomlError(f"pages: {doubles} declared more than once")
    return tuple(out), nav_groups


def _data_rules(table: object) -> DataRules:
    if table is None:
        raise AppTomlError(
            "[data] is missing: personal = true|false, owns = [...], reads_from = [...] (D258)"
        )
    if not isinstance(table, dict):
        raise AppTomlError("data: a table [data]")
    unknown = sorted(set(table) - set(DATA_KEYS))
    if unknown:
        raise AppTomlError(f"data: unknown keys {unknown}; only {list(DATA_KEYS)}")
    personal = table.get("personal")
    if not isinstance(personal, bool):
        raise AppTomlError(
            f"data.personal {personal!r}: true if the app stores personal data, else false"
        )
    owns = table.get("owns", [])
    if not isinstance(owns, list) or len(owns) > OWNS_MAX:
        raise AppTomlError(f"data.owns: a list of at most {OWNS_MAX} texts")
    owns = [_one_line(o, "data.owns:", OWNS_TEXT_MAX) for o in owns]
    if len(set(owns)) != len(owns):
        raise AppTomlError(f"data.owns {owns}: each one once")
    reads_from = table.get("reads_from", [])
    if not isinstance(reads_from, list):
        raise AppTomlError("data.reads_from: a list")
    for source in reads_from:
        if not isinstance(source, str) or not READS_FROM_RE.match(source):
            raise AppTomlError(
                f"data.reads_from {source!r}: 'nexana:<thing>', 'keycloak:people', 'drive' "
                "or 'app:<app>'"
            )
    if len(set(reads_from)) != len(reads_from):
        raise AppTomlError(f"data.reads_from {reads_from}: each one once")
    return DataRules(personal=personal, owns=tuple(owns), reads_from=tuple(reads_from))


def _container(data: dict, contract: int = 1, template: str = "") -> dict:
    wrong = [k for k in STATIC_KEYS if k in data]
    if wrong:
        raise AppTomlError(f'{wrong}: only for kind = "static"')
    if contract != 1 and "health" in data:
        raise AppTomlError(
            f"health: contract {contract} has fixed endpoints ({LIVE_PATH}, {READY_PATH}); "
            "remove health from app.toml"
        )

    port = data.get("port", DEFAULT_PORT)
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise AppTomlError(f"port {port!r}: a number from 1024 to 65535 (the app is not root)")

    health = data.get("health", DEFAULT_HEALTH) if contract == 1 else READY_PATH
    if not isinstance(health, str) or not HEALTH_RE.match(health):
        raise AppTomlError(f"health {health!r}: a path such as '/healthz'")

    needs = data.get("needs", [])
    if not isinstance(needs, list) or not all(isinstance(n, str) for n in needs):
        raise AppTomlError(f"needs {needs!r}: a list such as ['database', 'model']")
    wrong = [n for n in needs if n not in NEEDS]
    if wrong:
        raise AppTomlError(f"needs {wrong}: only {list(NEEDS)} exist")
    if len(set(needs)) != len(needs):
        raise AppTomlError(f"needs {needs}: each one once")
    missing = [n for n in TEMPLATE_NEEDS.get(template, ()) if n not in needs]
    if missing:
        raise AppTomlError(
            f'needs: template = "{template}" needs {list(TEMPLATE_NEEDS[template])}, '
            f"{missing} missing"
        )

    # A fixed order, so the label does not change when the list is reordered.
    return {"port": port, "health": health, "needs": tuple(n for n in NEEDS if n in needs)}


def _static(data: dict) -> dict:
    # V3_CONTAINER_KEYS are refused before, each with its own reason (_v3).
    wrong = [k for k in CONTAINER_KEYS if k in data and k not in V3_CONTAINER_KEYS]
    if wrong:
        raise AppTomlError(f'{wrong}: only for kind = "container"')

    audience = data.get("audience")
    if audience not in AUDIENCES:
        raise AppTomlError(f"audience {audience!r}: one of {list(AUDIENCES)}")

    recipient = data.get("recipient")
    if not isinstance(recipient, str) or not RECIPIENT_RE.match(recipient):
        raise AppTomlError(
            f"recipient {recipient!r}: 'mail:<address>', 'matrix:#<room>' or 'nexana:<project>'"
        )

    fields = data.get("fields")
    if not isinstance(fields, str) or not FIELDS_RE.match(fields):
        raise AppTomlError(
            f"fields {fields!r}: the path of a JSON Schema file in the app's folder, "
            "such as 'fields.json'"
        )
    return {"audience": audience, "recipient": recipient, "fields": fields}


def split_guide(text: str) -> tuple[str, str]:
    """agent.md's two parts (plan 049, D348): the short part, before the first
    line that is exactly ``---``, and the long part after it ("" without one).
    Both stripped; the limits are ``check``'s."""
    lines = text.replace("\r\n", "\n").split("\n")
    for i, line in enumerate(lines):
        if line.rstrip() == "---":
            return "\n".join(lines[:i]).strip(), "\n".join(lines[i + 1 :]).strip()
    return text.strip(), ""


def guide_problems(text: str) -> list[str]:
    """What breaks agent.md's limits: a short part of 1 to GUIDE_SHORT_MAX
    characters and a long part of at most GUIDE_LONG_MAX."""
    short, long = split_guide(text)
    problems = []
    if not short:
        problems.append(
            "the short part (before the first line ---) is empty: it is what every agent "
            "bound to the app reads"
        )
    if len(short) > GUIDE_SHORT_MAX:
        problems.append(
            f"the short part has {len(short)} characters, at most {GUIDE_SHORT_MAX} "
            "(move the rest after a line ---: the tool `guide` returns it)"
        )
    if len(long) > GUIDE_LONG_MAX:
        problems.append(f"the long part has {len(long)} characters, at most {GUIDE_LONG_MAX}")
    return problems


def app_toml_path() -> Path:
    """``$NEXPATCH_APP_TOML``, else ``app.toml`` in the current folder."""
    return Path(os.environ.get("NEXPATCH_APP_TOML") or "app.toml")


def load(path: Path | str | None = None) -> AppConfig:
    """Read and check app.toml."""
    path = Path(path) if path is not None else app_toml_path()
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        raise AppTomlError(f"{path} is missing") from None
    except tomllib.TOMLDecodeError as e:
        raise AppTomlError(f"{path} is not valid TOML: {e}") from None
    return parse(data)


def check_build_args(config: AppConfig, env: dict[str, str]) -> list[str]:
    """Differences between the APP_* build args in ``env`` and app.toml."""
    problems = []
    for key, want in config.build_args().items():
        got = env.get(key, "")
        if got != want:
            problems.append(f"{key}={got!r}, app.toml says {want!r}")
    return problems


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    mode = argv[0] if argv else "--labels"
    if mode in ("-h", "--help") or mode not in (
        "--labels",
        "--build-args",
        "--docker-args",
        "--check",
    ):
        print(__doc__, file=sys.stderr)
        return 0 if mode in ("-h", "--help") else 2
    try:
        config = load()
        if mode == "--labels":
            for key, value in config.labels().items():
                print(f"{key}={value}")
        elif mode == "--build-args":
            for key, value in config.build_args().items():
                print(f"{key}={value}")
        elif mode == "--docker-args":
            print(" ".join(f"--build-arg {k}={v}" for k, v in config.build_args().items()))
        else:
            problems = check_build_args(config, dict(os.environ))
            if problems:
                print("The image's labels would not match app.toml:", file=sys.stderr)
                for p in problems:
                    print(f"  {p}", file=sys.stderr)
                print(
                    "Build with the arguments from app.toml:\n"
                    "  docker build $(uv run nexpatch-app labels --docker-args) -t app:local .",
                    file=sys.stderr,
                )
                return 1
            print(f"app.toml and build args agree: {config.name} ({config.id})")
    except AppTomlError as e:
        print(f"app.toml: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
