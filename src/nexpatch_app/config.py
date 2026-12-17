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

AUDIENCES = ("members", "public")
RECIPIENT_RE = re.compile(
    r"^(mail:[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    r"|matrix:#[A-Za-z0-9._=-]+(:[A-Za-z0-9.-]+)?"
    r"|nexana:[A-Za-z0-9][A-Za-z0-9 ._-]{0,79})$"
)
FIELDS_RE = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9._/-]+\.json$")

# Contract v3's pages and side bar (plan 045, D311, D312): optional until
# 2027-02-01 (D316). Only what the frame needs: no routing, no access rules.
LAYOUTS = ("page", "list", "form", "detail", "job")
WORD_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# "/", or segments of letters, digits and . _ ~ - and {parameters}.
PAGE_PATH_RE = re.compile(r"^/$|^(/([A-Za-z0-9._~-]+|\{[a-z_][a-z0-9_]{0,31}\}))+$")
PAGE_PATH_MAX = 200
GROUP_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,63}$")
PAGES_MAX = 40
NAV_GROUPS_MAX = 10
PAGE_KEYS = ("path", "words", "layout", "group", "groups", "nav")
NAV_KEYS = ("groups",)

COMMON_KEYS = ("contract", "id", "name", "kind", "owner", "title", "description", "design")
V2_KEYS = ("template",)
V3_KEYS = ("tier", "review_by", "provides", "data", "pages", "nav")
CONTAINER_KEYS = ("port", "health", "needs", "provides", "pages", "nav")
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


class AppTomlError(ValueError):
    """app.toml breaks a rule of the app contract."""


@dataclass(frozen=True)
class Provided:
    """One ``[[provides]]`` entry (contract 3): a tool the app offers other apps
    and agents through the relay. Its schemas are served at ``/_app/tools``."""

    name: str
    description: str


@dataclass(frozen=True)
class Page:
    """One ``[[pages]]`` entry (contract 3, plan 045, D311): a page the frame
    knows. ``words`` is a key of the app's WORDS (its label and title),
    ``group`` one of ``[nav] groups`` ("" = the top, without a heading),
    ``groups`` the Keycloak groups that see its link (empty = everyone; the app
    still checks access itself), ``nav`` False = no side bar entry."""

    path: str
    words: str
    layout: str
    group: str = ""
    groups: tuple[str, ...] = ()
    nav: bool = True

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

    @property
    def personal(self) -> bool:
        """True when ``[data] personal = true`` (contract 3)."""
        return bool(self.data and self.data.personal)

    @property
    def tool_names(self) -> tuple[str, ...]:
        """The names in ``[[provides]]``, in order."""
        return tuple(p.name for p in self.provides)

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
        }

    @property
    def label_keys(self) -> tuple[str, ...]:
        """The label keys of this app's contract (v2 adds ``template``, v3 adds
        ``tier``, ``review_by``, ``personal`` and ``provides``)."""
        return {1: LABEL_KEYS, 2: LABEL_KEYS_V2}.get(self.contract, LABEL_KEYS_V3)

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
    tools = []
    for entry in provides:
        unknown = sorted(set(entry) - set(PROVIDES_KEYS))
        if unknown:
            raise AppTomlError(
                f"provides: unknown keys {unknown}; only {list(PROVIDES_KEYS)} (the app serves "
                f"the schemas at {TOOLS_PATH})"
            )
        name = entry.get("name")
        if not isinstance(name, str) or not TOOL_NAME_RE.match(name):
            raise AppTomlError(
                f"provides: name {name!r}: 2 to 64 of a-z 0-9 _, starting with a letter"
            )
        description = _one_line(
            entry.get("description"), f"provides {name}: description", TOOL_DESCRIPTION_MAX
        )
        tools.append(Provided(name, description))
    names = [t.name for t in tools]
    doubles = sorted({n for n in names if names.count(n) > 1})
    if doubles:
        raise AppTomlError(f"provides: {doubles} named more than once")

    rules = _data_rules(data.get("data"))
    if tier == "showcase" and not rules.owns:
        raise AppTomlError(
            'tier = "showcase" needs [data] owns: the data the app is the source of truth for'
        )
    if kind != "container" and ("pages" in data or "nav" in data):
        raise AppTomlError(
            '[[pages]] and [nav]: only for kind = "container" (a static app is one page)'
        )
    pages, nav_groups = _pages(data.get("pages"), data.get("nav"))
    return {
        "tier": tier,
        "review_by": review_by,
        "provides": tuple(tools),
        "data": rules,
        "pages": pages,
        "nav_groups": nav_groups,
    }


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
        out.append(Page(path, word, layout, group, tuple(groups), in_nav))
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
    wrong = [k for k in CONTAINER_KEYS if k in data and k not in ("provides", "pages", "nav")]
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
