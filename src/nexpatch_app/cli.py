"""``nexpatch-app``: start, check and label NexPatch apps. Standard library only
(``new`` downloads with httpx when it is installed).

    nexpatch-app new <name> --owner <user> [--template page|web|jobs] [--frontend]
                     [--briefing] [--title T] [--description D] [--into DIR]
                     [--source DIR_OR_TARBALL] [--ref vX.Y.Z]
    nexpatch-app id                       a fresh app id
    nexpatch-app check [DIR ...] [--site site.toml]
    nexpatch-app check --live BASE_URL [DIR]   a running app against the /_app/ endpoints
    nexpatch-app labels [--build-args | --docker-args | --check | --json]
    nexpatch-app kind [DIR]               container, static or folders (for CI)
    nexpatch-app bundle DIR [-o FILE]     a static app's page as one HTML file

``new`` builds the app from a release of NexPatch/app-template (infra plan
036, D248): its ``template.toml`` names the layers of each template and the
overlays. The templates come from, first found: ``--source``,
``$NEXPATCH_APP_TEMPLATES``, ``/opt/nexpatch/app-template``, else the release
``--ref`` (default: the newest) downloaded from GitHub with its sha256.

``check`` takes app folders (default: the current one). A folder without
app.toml but with ``*/app.toml`` inside (NexPatch/static-apps) is checked app
by app. A folder with ``week.toml`` (a briefing app, infra plan 031) also has
that file checked. It warns on contract 2, refuses contract 1 after
2027-03-31 and a contract 3 ``review_by`` that has passed or is more than 183
days ahead. ``check --live`` also compares the served tools and data endpoints
with DIR's app.toml (default: the current folder, when it has one).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tarfile
import tempfile
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from nexpatch_app import __version__, design, roles, uxcheck, viewcheck
from nexpatch_app import config as appconfig

BINARY_SUFFIXES = {".woff2", ".woff", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".pdf"}

CONTAINER_FILES = ("Dockerfile", "pyproject.toml", "uv.lock")
DOCKERFILE_MUST = ("nexpatch_app.config --check",)

# Where `new` finds app-template (D248).
TEMPLATES_ENV = "NEXPATCH_APP_TEMPLATES"
TEMPLATES_DIR = Path("/opt/nexpatch/app-template")
TEMPLATE_REPO = "NexPatch/app-template"
RELEASES_API = f"https://api.github.com/repos/{TEMPLATE_REPO}/releases/latest"
RELEASE_ASSET = (
    f"https://github.com/{TEMPLATE_REPO}/releases/download/{{ref}}/app-template-{{version}}.tar.gz"
)
REF_RE = re.compile(r"^v(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)$")
MANIFEST = "template.toml"
MANIFEST_FORMAT = 1
DOWNLOAD_LIMIT = 50 * 1024 * 1024
# The contract `new` writes when template.toml names none (app-template 1.0.x).
MANIFEST_DEFAULT_CONTRACT = 2
# A layer's or overlay's part of app.toml (contract 3), in layer order: [nav]
# and [[pages]] (plan 045) and the agent's face, [agent], [[views]] and
# [[provides]] (plan 049), which `new` writes into the app's app.toml.
PAGES_FILE = "pages.toml"
# The agent's face in pages.toml: a later layer that names one replaces the
# earlier layer's whole table or list; an empty one (`views = []`) removes it.
# [look] (plan 051) and [[role]] (plan 059) are taken the same way.
FACE_KEYS = ("agent", "views", "provides")
LAYER_KEYS = (*FACE_KEYS, "look", "role")


def today() -> dt.date:
    """The day the checks count from (the tests replace it)."""
    return dt.date.today()


# --- new -----------------------------------------------------------------------


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def app_toml(cfg: appconfig.AppConfig) -> str:
    """app.toml for a new app, with a short comment on each key."""
    lines = [
        f"# What this app is (NexPatch app contract v{cfg.contract}, NexPatch/app-kit). Checked by",
        "# `nexpatch-app check`; a container image's labels come from this file.",
        "# What a person grants (who may open it, public paths, needs, limits) is in",
        "# the installation's site.toml [[apps.app]], not here.",
        f"contract = {cfg.contract}",
        "# Set once, never changed (also when the app is renamed).",
        f"id = {_toml_string(cfg.id)}",
        "# The address <name>.apps.nexpatch.ai and the repository NexPatch/app-<name>.",
        f"name = {_toml_string(cfg.name)}",
        f"kind = {_toml_string(cfg.kind)}",
    ]
    if cfg.template:
        lines += [
            '# The template it was made from: "page" (static), "web" or "jobs" (container).',
            f"template = {_toml_string(cfg.template)}",
        ]
    lines += [
        "# The accountable person's Keycloak username (a person, not a group).",
        f"owner = {_toml_string(cfg.owner)}",
    ]
    if cfg.contract >= 3:
        lines += [
            '# "internal", or "showcase": may be shown to or installed for customers (then',
            "# [data] owns is required, and a review, the design check, a monitor and a",
            "# page in the guide).",
            f"tier = {_toml_string(cfg.tier)}",
            "# The day the owner confirms the app is still needed: at most 183 days ahead.",
            "# After it passes, #ops hears of it weekly; 30 days later apphost stops the",
            "# app (its data stays) until a version with a new date is deployed.",
            f"review_by = {_toml_string(cfg.review_by)}",
        ]
    lines += [
        f"title = {_toml_string(cfg.title)}",
        f"description = {_toml_string(cfg.description)}",
        f"design = {_toml_string(cfg.design)}",
    ]
    if cfg.kind == "container":
        if cfg.contract == 1:
            lines += [
                "# Inside the container: the port (1024 or higher) and a path that answers 200.",
                f"port = {cfg.port}",
                f"health = {_toml_string(cfg.health)}",
            ]
        else:
            lines += [
                "# Inside the container: the port (1024 or higher). Health and metrics are the",
                "# contract's fixed endpoints under /_app/ (platform.setup adds them).",
                f"port = {cfg.port}",
            ]
        lines += [
            '# Any of "database", "volume", "model", "agents"; a person grants each in site.toml.',
            "needs = [" + ", ".join(_toml_string(n) for n in cfg.needs) + "]",
        ]
    else:
        lines += [
            '# "members" (an AgenticOS page for signed-in people) or "public" (a link).',
            f"audience = {_toml_string(cfg.audience)}",
            '# Where the send button delivers: "mail:<address>", "matrix:#<room>" or',
            '# "nexana:<project>". The send workflow takes it from its registry.',
            f"recipient = {_toml_string(cfg.recipient)}",
            "# The JSON Schema of what the send button delivers.",
            f"fields = {_toml_string(cfg.fields)}",
        ]
    if cfg.contract >= 3:
        lines += _v3_tables(cfg)
    return "\n".join(lines) + "\n"


def _toml_list(values: tuple[str, ...]) -> str:
    return "[" + ", ".join(_toml_string(v) for v in values) + "]"


def _v3_tables(cfg: appconfig.AppConfig) -> list[str]:
    """Contract 3's tables: the tools the app provides, its roles, then [data]."""
    lines = [""]
    if cfg.kind == "container":
        for tool in cfg.provides:
            lines += [
                "[[provides]]",
                f"name = {_toml_string(tool.name)}",
                f"description = {_toml_string(tool.description)}",
            ]
            for key in appconfig.PROVIDES_OPTIONAL:
                if getattr(tool, key):
                    lines.append(f"{key} = {_toml_string(getattr(tool, key))}")
            lines.append("")
        if not cfg.provides:
            lines += [
                "# Tools this app offers other apps and agents, through the relay (D256). Each",
                "# is a function with @platform.tool in the code, which serves its input and",
                "# output schemas at /_app/tools; both must name the same tools. Who may call",
                '# one is granted in site.toml (uses = ["<this app>:<tool>"]). For example:',
                "#",
                "# [[provides]]",
                '# name = "list_customers"',
                '# description = "Customers with open projects"',
                '# effect = "read"   # read, change or outside (plan 049): outside waits for a person',
                "",
            ]
        lines += _role_tables(cfg)
    data = cfg.data or appconfig.DataRules()
    lines += [
        "# What the app keeps (D258). personal = true: it stores personal data, and",
        "# answers /_app/data/export and /_app/data/delete (platform.data_export and",
        "# platform.data_delete). owns: the data it is the source of truth for.",
        "# reads_from: shared data it reads from its source instead of copying it:",
        '# "nexana:<thing>", "keycloak:people", "drive", "app:<app>".',
        "[data]",
        f"personal = {'true' if data.personal else 'false'}",
        f"owns = {_toml_list(data.owns)}",
        f"reads_from = {_toml_list(data.reads_from)}",
    ]
    if cfg.kind == "container":
        lines += _agent_tables(cfg)
        lines += _look_table(cfg)
        lines += _pages_tables(cfg)
    return lines


def _role_tables(cfg: appconfig.AppConfig) -> list[str]:
    """[[role]] (plan 059, D427), when the app has roles."""
    if not cfg.roles:
        return []
    lines = [
        "# The app's roles (plan 059): what each may do. Who has a role is granted in",
        "# site.toml ([[apps.app.access]]). includes: roles whose rights it has too;",
        "# tools: names of [[provides]], or the kit's job_cancel; people_only: no agent",
        "# ever gets it.",
    ]
    for role in cfg.roles:
        lines += ["[[role]]", f"id = {_toml_string(role.id)}"]
        for key in ("title", "description"):
            text = getattr(role, key)
            lines.append(
                f"{key} = {{ de = {_toml_string(text.de)}, en = {_toml_string(text.en)} }}"
            )
        for key in ("includes", "tools"):
            if getattr(role, key):
                lines.append(f"{key} = {_toml_list(getattr(role, key))}")
        if role.people_only:
            lines.append("people_only = true")
        lines.append("")
    return lines


def _look_table(cfg: appconfig.AppConfig) -> list[str]:
    """[look] (plan 051, D367), when the template sets it."""
    if cfg.look is None:
        return []
    lines = [
        "",
        "# How the pages look (plan 051): artwork is a key of the installation's",
        "# [[brand.artwork]] (its key, else its file name without the extension) for the",
        "# picture band (picture_band in nexpatch/look.html);",
        '# density = "compact" for tables of many rows.',
        "[look]",
    ]
    if not cfg.look.artwork:
        # A template cannot know an installation's pictures: show where to choose.
        lines.append('# artwork = "bioai-flock"   # a key of the installation\'s [[brand.artwork]]')
    for key in appconfig.LOOK_KEYS:
        if getattr(cfg.look, key):
            lines.append(f"{key} = {_toml_string(getattr(cfg.look, key))}")
    return lines


def _agent_tables(cfg: appconfig.AppConfig) -> list[str]:
    """[agent] and [[views]] (plan 049), when the app has an agent's face."""
    if not cfg.has_agent_face:
        return []
    lines = [
        "",
        "# The agent's face (plan 049): state = true answers /_app/state and the tool",
        "# `state`; guide is agent.md (its short part, before a line ---, goes to every",
        "# agent bound to the app; the long part is the tool `guide`). [[views]] are",
        "# what the chat draws with a tool's answer: layout card, table, state, job or",
        "# media, or the app's own template.",
    ]
    if cfg.agent is not None:
        lines.append("[agent]")
        if cfg.agent.state:
            lines.append("state = true")
        if cfg.agent.guide:
            lines.append(f"guide = {_toml_string(cfg.agent.guide)}")
        if cfg.agent.panel:
            lines.append("panel = true")
        if cfg.agent.window is not None:
            lines.append(f"window = {'true' if cfg.agent.window else 'false'}")
        if cfg.agent.role:
            lines.append(f"role = {_toml_string(cfg.agent.role)}")
        for tile in cfg.agent.start:
            lines += ["", "[[agent.start]]", f"label = {_toml_string(tile.label)}"]
            lines.append(f"ask = {_toml_string(tile.ask)}")
            if tile.icon:
                lines.append(f"icon = {_toml_string(tile.icon)}")
    for view in cfg.views:
        lines += ["", "[[views]]", f"name = {_toml_string(view.name)}"]
        if view.layout:
            lines.append(f"layout = {_toml_string(view.layout)}")
        else:
            lines.append(f"template = {_toml_string(view.template)}")
    return lines


def _pages_tables(cfg: appconfig.AppConfig) -> list[str]:
    """[nav] and [[pages]] (plan 045, D311): the frame's view of the app."""
    lines = [
        "",
        "# The app's pages (plan 045): the kit builds the side bar, marks the current",
        "# page and writes each page's <title> from them. words: a key of app/words.py",
        "# (de and en); layout: page, list, form, detail, job, gallery or workspace (the",
        "# page's template extends nexpatch/layouts/<layout>.html); group: one of [nav]",
        "# groups; nav = false: no side bar entry; icon: a Lucide icon's name. Add one with",
        "# `nexpatch-app page add /path --layout list --words key`. Routing and access",
        "# stay in the app.",
    ]
    if not cfg.pages:
        return [*lines, "# [[pages]]", '# path = "/"', '# words = "overview"', '# layout = "page"']
    if cfg.nav_groups:
        lines += ["[nav]", f"groups = {_toml_list(cfg.nav_groups)}", ""]
    for page in cfg.pages:
        lines += [
            "[[pages]]",
            f"path = {_toml_string(page.path)}",
            f"words = {_toml_string(page.words)}",
        ]
        if page.group:
            lines.append(f"group = {_toml_string(page.group)}")
        if page.groups:
            lines.append(f"groups = {_toml_list(page.groups)}")
        lines.append(f"layout = {_toml_string(page.layout)}")
        if page.icon:
            lines.append(f"icon = {_toml_string(page.icon)}")
        if not page.nav:
            lines.append("nav = false")
        lines.append("")
    return lines[:-1]


def _target(rel: Path) -> str:
    """template path -> app path: a part ``dot-x`` becomes ``.x``."""
    return "/".join("." + p[4:] if p.startswith("dot-") else p for p in rel.parts)


@dataclass(frozen=True)
class Template:
    """One template of template.toml: its kind, layers (in order) and needs."""

    name: str
    kind: str
    layers: tuple[str, ...]
    needs: tuple[str, ...]


@dataclass(frozen=True)
class Overlay:
    name: str
    path: str
    templates: tuple[str, ...]


@dataclass(frozen=True)
class Manifest:
    """app-template's template.toml (format 1)."""

    root: Path
    version: str
    templates: dict[str, Template]
    overlays: dict[str, Overlay]
    # The contract `new` writes for these templates (2 when template.toml names none).
    contract: int = MANIFEST_DEFAULT_CONTRACT


def _rel_dir(root: Path, rel: object, what: str) -> str:
    if not isinstance(rel, str) or not rel or rel.startswith("/") or ".." in rel.split("/"):
        raise appconfig.AppTomlError(f"{MANIFEST}: {what} {rel!r} is not a folder in it")
    if not (root / rel).is_dir():
        raise appconfig.AppTomlError(f"{MANIFEST}: {what} {rel} is missing")
    return rel


def _strings(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise appconfig.AppTomlError(f"{MANIFEST}: {what} must be a list of strings")
    return tuple(value)


def load_manifest(root: Path) -> Manifest:
    """Read and check ``template.toml`` in an app-template folder."""
    path = root / MANIFEST
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise appconfig.AppTomlError(f"{root}: no {MANIFEST} (not app-template)") from None
    except tomllib.TOMLDecodeError as e:
        raise appconfig.AppTomlError(f"{path} is not valid TOML: {e}") from None
    if data.get("format") != MANIFEST_FORMAT:
        raise appconfig.AppTomlError(
            f"{MANIFEST}: format {data.get('format')!r}; this kit reads format {MANIFEST_FORMAT}"
            " (update nexpatch-app)"
        )
    templates: dict[str, Template] = {}
    for name, entry in (data.get("templates") or {}).items():
        if name not in appconfig.TEMPLATES or not isinstance(entry, dict):
            raise appconfig.AppTomlError(f"{MANIFEST}: unknown template {name!r}")
        kind = entry.get("kind")
        if name not in appconfig.KIND_TEMPLATES.get(kind, ()):
            raise appconfig.AppTomlError(f"{MANIFEST}: template {name} has kind {kind!r}")
        layers = _strings(entry.get("layers"), f"templates.{name}.layers")
        if not layers:
            raise appconfig.AppTomlError(f"{MANIFEST}: templates.{name}.layers is empty")
        needs = _strings(entry.get("needs", []), f"templates.{name}.needs")
        wrong = [n for n in needs if n not in appconfig.NEEDS]
        if wrong:
            raise appconfig.AppTomlError(f"{MANIFEST}: templates.{name}.needs {wrong}")
        templates[name] = Template(
            name, kind, tuple(_rel_dir(root, la, "layer") for la in layers), needs
        )
    overlays: dict[str, Overlay] = {}
    for name, entry in (data.get("overlays") or {}).items():
        if not isinstance(entry, dict):
            raise appconfig.AppTomlError(f"{MANIFEST}: overlays.{name} is not a table")
        overlays[name] = Overlay(
            name,
            _rel_dir(root, entry.get("path"), f"overlay {name}"),
            _strings(entry.get("templates", []), f"overlays.{name}.templates"),
        )
    contract = data.get("contract", MANIFEST_DEFAULT_CONTRACT)
    if isinstance(contract, bool) or contract not in appconfig.CONTRACTS or contract < 2:
        raise appconfig.AppTomlError(
            f"{MANIFEST}: contract {contract!r}; this kit writes contracts "
            f"{[c for c in appconfig.CONTRACTS if c >= 2]} (update nexpatch-app)"
        )
    return Manifest(root, str(data.get("version") or ""), templates, overlays, contract)


def template_pages(
    manifest: Manifest, template: str, overlays: tuple[str, ...] | list[str] = ()
) -> dict:
    """The [nav] and [[pages]] of a template's layers and overlays
    (``pages.toml`` in each, in order): a later page with the same path
    replaces an earlier one, groups are kept in order of first mention. Also
    the agent's face (plan 049): ``[agent]``, ``[[views]]`` and
    ``[[provides]]``, ``[look]`` (plan 051) and ``[[role]]`` (plan 059), each
    taken whole from the last layer that names it."""
    folders = list(manifest.templates[template].layers)
    folders += [o.path for n, o in manifest.overlays.items() if n in overlays]
    pages: dict[str, dict] = {}
    groups: list[str] = []
    face: dict[str, object] = {}
    for folder in folders:
        path = manifest.root / folder / PAGES_FILE
        if not path.is_file():
            continue
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            raise appconfig.AppTomlError(f"{folder}/{PAGES_FILE} is not valid TOML: {e}") from None
        for group in (data.get("nav") or {}).get("groups", []):
            if group not in groups:
                groups.append(group)
        for page in data.get("pages", []):
            if isinstance(page, dict) and isinstance(page.get("path"), str):
                pages.pop(page["path"], None)
                pages[page["path"]] = page
        for key in LAYER_KEYS:
            if key in data:
                face[key] = data[key]
    out: dict = {}
    if pages:
        out["pages"] = list(pages.values())
    if groups:
        out["nav"] = {"groups": groups}
    out |= {key: value for key, value in face.items() if value}
    return out


def _layer_files(base: Path, values: dict[str, str]) -> dict[str, tuple[bytes, bool]]:
    """{app path: (content, executable)} of one layer, placeholders filled."""
    files: dict[str, tuple[bytes, bool]] = {}
    for path in sorted(base.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts or path.name == ".DS_Store":
            continue
        rel = _target(path.relative_to(base))
        if rel in ("app.toml", PAGES_FILE):
            continue  # the CLI writes app.toml, never a layer (pages.toml goes into it)
        data = path.read_bytes()
        if path.suffix.lower() not in BINARY_SUFFIXES:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                pass
            else:
                for key, value in values.items():
                    text = text.replace(key, value)
                data = text.encode("utf-8")
        files[rel] = (data, bool(path.stat().st_mode & 0o111))
    return files


def template_files(
    cfg: appconfig.AppConfig, manifest: Manifest, overlays: tuple[str, ...] | list[str] = ()
) -> dict[str, tuple[bytes, bool]]:
    """Every file ``new`` writes for this app, by path, with its executable bit
    (app.toml included): the template's layers in order, then the overlays in
    template.toml's order; a later layer's file replaces an earlier one."""
    template = manifest.templates.get(cfg.template)
    if template is None:
        raise appconfig.AppTomlError(f"app-template {manifest.version} has no {cfg.template!r}")
    for name in overlays:
        overlay = manifest.overlays.get(name)
        if overlay is None:
            raise appconfig.AppTomlError(f"app-template {manifest.version} has no overlay {name!r}")
        if cfg.template not in overlay.templates:
            raise appconfig.AppTomlError(
                f"--{name} is for the templates {list(overlay.templates)}, not {cfg.template!r}"
            )
    values = {
        "@@NAME@@": cfg.name,
        "@@ID@@": cfg.id,
        "@@OWNER@@": cfg.owner,
        "@@TITLE@@": cfg.title,
        "@@DESCRIPTION@@": cfg.description,
        "@@KIT_VERSION@@": __version__,
        "@@TEMPLATE@@": cfg.template,
    }
    files: dict[str, tuple[bytes, bool]] = {}
    for layer in template.layers:
        files |= _layer_files(manifest.root / layer, values)
    for name, overlay in manifest.overlays.items():
        if name in overlays:
            files |= _layer_files(manifest.root / overlay.path, values)
    files["app.toml"] = (app_toml(cfg).encode("utf-8"), False)
    return files


# --- where the templates come from ---------------------------------------------


def _http_get(url: str, accept: str = "*/*") -> bytes:
    """GET a public URL (GitHub), following redirects; httpx if installed."""
    headers = {"Accept": accept, "User-Agent": f"nexpatch-app/{__version__}"}
    try:
        import httpx
    except ImportError:
        httpx = None
    if httpx is not None:
        try:
            response = httpx.get(url, headers=headers, follow_redirects=True, timeout=60)
        except httpx.HTTPError as e:
            raise appconfig.AppTomlError(f"{url}: {type(e).__name__}") from None
        if response.status_code != 200:
            raise appconfig.AppTomlError(f"{url} answered {response.status_code}")
        return response.content
    if not url.startswith("https://"):
        raise appconfig.AppTomlError(f"{url}: only https")
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 - https only, above
    try:
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
            return response.read(DOWNLOAD_LIMIT + 1)
    except urllib.error.HTTPError as e:
        raise appconfig.AppTomlError(f"{url} answered {e.code}") from None
    except OSError as e:
        raise appconfig.AppTomlError(f"{url}: {type(e).__name__}") from None


def latest_ref() -> str:
    """The tag of app-template's newest release (GitHub API, no token)."""
    data = json.loads(_http_get(RELEASES_API, "application/vnd.github+json"))
    tag = data.get("tag_name") if isinstance(data, dict) else None
    if not isinstance(tag, str) or not REF_RE.match(tag):
        raise appconfig.AppTomlError(f"{TEMPLATE_REPO}'s newest release has no tag vX.Y.Z")
    return tag


def download_release(ref: str, into: Path) -> Path:
    """app-template's release asset of ``ref``, checked against its .sha256."""
    match = REF_RE.match(ref)
    if not match:
        raise appconfig.AppTomlError(f"--ref {ref!r}: a release tag such as v1.0.0")
    url = RELEASE_ASSET.format(ref=ref, version=match.group(1))
    data = _http_get(url)
    if len(data) > DOWNLOAD_LIMIT:
        raise appconfig.AppTomlError(f"{url} is larger than {DOWNLOAD_LIMIT} bytes")
    sums = _http_get(url + ".sha256").decode("utf-8", errors="replace").split()
    want = sums[0].lower() if sums else ""
    if not re.fullmatch(r"[0-9a-f]{64}", want):
        raise appconfig.AppTomlError(f"{url}.sha256 holds no sha256")
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        raise appconfig.AppTomlError(f"{url}: sha256 {got}, its .sha256 says {want}")
    path = into / url.rsplit("/", 1)[1]
    path.write_bytes(data)
    return path


def _unpack(tarball: Path, into: Path) -> Path:
    """Unpack a release tarball; return the folder holding template.toml."""
    try:
        with tarfile.open(tarball, "r:gz") as tar:
            tar.extractall(into, filter="data")
    except (tarfile.TarError, OSError) as e:
        raise appconfig.AppTomlError(f"{tarball}: not an app-template tarball ({e})") from None
    if (into / MANIFEST).is_file():
        return into
    found = [p.parent for p in into.glob(f"*/{MANIFEST}")]
    if len(found) != 1:
        raise appconfig.AppTomlError(f"{tarball}: no app-template-<version>/{MANIFEST} in it")
    return found[0]


def _local_source(source: Path, work: Path) -> Path:
    if source.is_dir():
        return source
    if source.is_file():
        return _unpack(source, work)
    raise appconfig.AppTomlError(f"{source}: no such folder or tarball")


def template_source(source: str | None, ref: str | None, work: Path) -> tuple[Path, str]:
    """(the app-template folder, where it came from), first found: ``source``,
    $NEXPATCH_APP_TEMPLATES, /opt/nexpatch/app-template, else the release
    ``ref`` (default: the newest) from GitHub. ``work`` holds what is unpacked."""
    if source:
        return _local_source(Path(source), work), source
    env = os.environ.get(TEMPLATES_ENV, "").strip()
    if env:
        return _local_source(Path(env), work), f"${TEMPLATES_ENV} ({env})"
    if TEMPLATES_DIR.is_dir():
        return TEMPLATES_DIR, str(TEMPLATES_DIR)
    ref = ref or latest_ref()
    return _unpack(download_release(ref, work), work / "unpacked"), f"{TEMPLATE_REPO} {ref}"


# What a briefing app is the source of truth for (its [data] owns).
BRIEFING_OWNS = "each person's Today page: pins, hidden cards, ticks, own items"


def new_config(
    name: str,
    owner: str,
    template: str = "web",
    title: str | None = None,
    description: str | None = None,
    app_id: str | None = None,
    needs: list[str] | tuple[str, ...] | None = None,
    contract: int = MANIFEST_DEFAULT_CONTRACT,
    briefing: bool = False,
    pages: dict | None = None,
) -> appconfig.AppConfig:
    """A new app's app.toml for ``template``, of ``contract`` (2 or 3; 3 gets
    tier internal, review_by today + 180 days and an empty [data]; a briefing
    app keeps each person's page, so its [data] is personal, D258). ``pages``:
    the template's [nav] and [[pages]] and its agent's face (``template_pages``,
    contract 3)."""
    if template not in appconfig.TEMPLATES:
        raise appconfig.AppTomlError(f"template {template!r}: one of {list(appconfig.TEMPLATES)}")
    kind = "static" if template == "page" else "container"
    title = title or name.replace("-", " ").capitalize()
    data: dict = {
        "contract": contract,
        "id": app_id or appconfig.new_id(),
        "name": name,
        "kind": kind,
        "template": template,
        "owner": owner,
        "title": title,
        "description": description or f"{title}, a NexPatch app",
        "design": appconfig.DESIGNS[0],
    }
    if kind == "container":
        wanted = [*(needs or ()), *appconfig.TEMPLATE_NEEDS.get(template, ())]
        data |= {"port": appconfig.DEFAULT_PORT, "needs": list(dict.fromkeys(wanted))}
    else:
        data |= {
            "audience": "members",
            "recipient": f"mail:{owner}@nexpatch.ai",
            "fields": "fields.json",
        }
    if contract >= 3 and kind == "container" and pages:
        data |= pages
    if contract >= 3:
        review_by = today() + dt.timedelta(days=appconfig.REVIEW_NEW_DAYS)
        data |= {
            "tier": appconfig.DEFAULT_TIER,
            "review_by": review_by.isoformat(),
            "data": {"personal": False, "owns": [], "reads_from": []},
        }
        if briefing:
            data["data"] = {"personal": True, "owns": [BRIEFING_OWNS], "reads_from": []}
    return appconfig.parse(data)


def _chosen_template(args: argparse.Namespace) -> str:
    """--template, or its aliases --kind and --briefing (default web)."""
    template = args.template
    if args.kind:
        fits = appconfig.KIND_TEMPLATES[args.kind]
        if template and template not in fits:
            raise appconfig.AppTomlError(f"--kind {args.kind} and --template {template} disagree")
        template = template or fits[0]
    if args.briefing:
        if template not in (None, "web"):
            raise appconfig.AppTomlError(
                "--briefing is a web app (a container app): --template web"
            )
        template = "web"
    return template or "web"


def cmd_new(args: argparse.Namespace) -> int:
    template = _chosen_template(args)
    overlays = tuple(
        o for o, on in (("frontend", args.frontend), ("briefing", args.briefing)) if on
    )
    if args.ref and not REF_RE.match(args.ref):
        raise appconfig.AppTomlError(f"--ref {args.ref!r}: a release tag such as v1.0.0")
    with tempfile.TemporaryDirectory(prefix="nexpatch-app-") as work:
        root, origin = template_source(args.source, args.ref, Path(work))
        if args.ref and not origin.startswith(TEMPLATE_REPO):
            print(
                f"nexpatch-app: --ref {args.ref} not used: templates from {origin}", file=sys.stderr
            )
        manifest = load_manifest(root)
        if template not in manifest.templates:
            raise appconfig.AppTomlError(f"{origin} has no template {template!r}")
        cfg = new_config(
            args.name,
            args.owner,
            template,
            args.title,
            args.description,
            needs=manifest.templates[template].needs,
            contract=manifest.contract,
            briefing=bool(args.briefing),
            pages=template_pages(manifest, template, overlays),
        )
        into = Path(args.into or (f"app-{cfg.name}" if cfg.kind == "container" else cfg.name))
        if into.exists() and any(into.iterdir()):
            raise appconfig.AppTomlError(f"{into} exists and is not empty")
        files = template_files(cfg, manifest, overlays)
    for rel, (data, executable) in files.items():
        path = into / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if executable or rel.startswith(".githooks/"):
            path.chmod(0o755)
    extra = "".join(f" + {o}" for o in overlays)
    version = f" {manifest.version}" if manifest.version else ""
    print(
        f"{into}: {template}{extra} app {cfg.name} ({cfg.id}), owner {cfg.owner}, "
        f"contract {cfg.contract} (app-template{version} from {origin})"
    )
    if args.briefing:
        print(
            "Next: cd into it, `git init`, write week.toml, then see its README.md (uv.lock is included)."
        )
    elif cfg.kind == "container":
        print("Next: cd into it, `git init`, then see its README.md (uv.lock is included).")
    else:
        print("Next: edit index.html and fields.json, set recipient in app.toml.")
    return 0


# --- check ---------------------------------------------------------------------


class _Page(HTMLParser):
    """What check looks at in a static page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = False
        self.remote: list[str] = []
        self.app_ids: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self.title = True
        for key in ("src", "href", "action"):
            value = (a.get(key) or "").strip()
            if tag == "a" and key == "href":
                continue  # a link a person follows loads nothing
            if re.match(r"^(https?:)?//", value, re.I) and not (tag == "form" and key == "action"):
                self.remote.append(f"<{tag} {key}={value!r}>")
        if "data-app" in a:
            self.app_ids.append(a["data-app"] or "")


def _check_container(folder: Path, cfg: appconfig.AppConfig) -> list[str]:
    problems = [f"{name} is missing" for name in CONTAINER_FILES if not (folder / name).is_file()]
    dockerfile = folder / "Dockerfile"
    if dockerfile.is_file():
        text = dockerfile.read_text(encoding="utf-8")
        for must in DOCKERFILE_MUST:
            if must not in text:
                problems.append(f"Dockerfile does not run `python -m {must}`")
        for label in cfg.labels():
            if label not in text:
                problems.append(f"Dockerfile does not set the label {label}")
    pyproject = folder / "pyproject.toml"
    if pyproject.is_file():
        deps = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
        if not any(
            re.match(r"^nexpatch-app\b", d.replace("_", "-")) for d in deps.get("dependencies", [])
        ):
            problems.append("pyproject.toml does not depend on nexpatch-app")
    if (folder / "week.toml").is_file():
        from nexpatch_app.briefing import week as briefing_week

        try:
            briefing_week.load(folder / "week.toml")
        except briefing_week.WeekError as e:
            problems.append(str(e))
        if dockerfile.is_file() and "week.toml" not in dockerfile.read_text(encoding="utf-8"):
            problems.append("Dockerfile does not copy week.toml into the image")
        dockerignore = folder / ".dockerignore"
        if dockerignore.is_file():
            lines = [line.strip() for line in dockerignore.read_text(encoding="utf-8").splitlines()]
            if "*" in lines and "!week.toml" not in lines:
                problems.append(
                    ".dockerignore keeps week.toml out of the image build (add !week.toml)"
                )
    return problems


def _in_image(folder: Path, rel: str) -> str | None:
    """A problem when a file outside app/ is not copied into the image."""
    if rel.startswith("app/"):
        return None
    dockerfile = folder / "Dockerfile"
    if dockerfile.is_file() and rel not in dockerfile.read_text(encoding="utf-8"):
        return f"Dockerfile does not copy {rel} into the image"
    dockerignore = folder / ".dockerignore"
    if dockerignore.is_file():
        lines = [line.strip() for line in dockerignore.read_text(encoding="utf-8").splitlines()]
        if "*" in lines and f"!{rel}" not in lines:
            return f".dockerignore keeps {rel} out of the image build (add !{rel})"
    return None


def check_agent(folder: Path, cfg: appconfig.AppConfig) -> tuple[list[str], list[str]]:
    """(problems, warnings) of the agent's face (plan 049): agent.md and the
    views' templates exist, fit their limits and reach the image; a provided
    tool without ``effect`` is a warning (agents wait for a person on it)."""
    problems: list[str] = []
    warnings: list[str] = []
    if cfg.kind != "container" or not cfg.has_agent_face:
        return problems, warnings
    if cfg.agent is not None and cfg.agent.guide:
        guide = folder / cfg.agent.guide
        if not guide.is_file():
            problems.append(f"agent.guide: {cfg.agent.guide} is missing")
        else:
            text = guide.read_text(encoding="utf-8")
            problems += [f"{cfg.agent.guide}: {p}" for p in appconfig.guide_problems(text)]
            copied = _in_image(folder, cfg.agent.guide)
            if copied:
                problems.append(copied)
    for view in cfg.views:
        if not view.template:
            continue
        if not (folder / view.template).is_file():
            problems.append(f"views {view.name}: {view.template} is missing")
            continue
        text = (folder / view.template).read_text(encoding="utf-8")
        problems += [
            f"views {view.name}: {view.template} {p}" for p in viewcheck.template_problems(text)
        ]
        copied = _in_image(folder, view.template)
        if copied:
            problems.append(copied)
    for tool in cfg.provides:
        if not tool.effect:
            warnings.append(
                f"warning: [[provides]] {tool.name} has no effect (read, change or outside): "
                "an agent's call waits for a person every time (plan 049, D347)"
            )
    if cfg.agent is not None and cfg.agent.panel:
        warnings += panel_warnings(cfg)
    return problems, warnings


def role_warnings(cfg: appconfig.AppConfig) -> list[str]:
    """What nobody may do in an app with roles because no role says so (plan 059)."""
    if not cfg.roles:
        return []
    found = []
    if appconfig.window_on(cfg) and "agents" in cfg.needs and not (cfg.agent and cfg.agent.role):
        found.append(
            "warning: the app has roles, but [agent] role names none for the agent window: "
            'nobody gets it. Say who may ask the agent (role = "<id>"), or window = false'
        )
    if cfg.template == "jobs" and not any("job_cancel" in r.tools for r in cfg.roles):
        found.append(
            "warning: no [[role]] names the tool job_cancel: nobody may cancel, restart or "
            "dismiss a job on its page"
        )
    return found


def panel_warnings(cfg: appconfig.AppConfig) -> list[str]:
    """What the agent panel (``[agent] panel = true``, plan 051, D368) needs
    beyond the state (rule S9): the relay its questions go through, the
    database its thread and questions are kept in."""
    found = []
    for need, why in (
        ("agents", "the questions go to the agent through the relay"),
        ("database", "the thread and the questions' jobs are kept there"),
    ):
        if need not in cfg.needs:
            found.append(f'warning: [agent] panel = true needs "{need}": {why} (plan 051)')
    return found


def _check_static(folder: Path, cfg: appconfig.AppConfig) -> list[str]:
    problems = []
    fields = folder / cfg.fields
    if not fields.is_file():
        problems.append(f"fields: {cfg.fields} is missing")
    else:
        try:
            schema = json.loads(fields.read_text(encoding="utf-8"))
        except ValueError as e:
            problems.append(f"{cfg.fields} is not JSON: {e}")
        else:
            if not (
                isinstance(schema, dict)
                and schema.get("type") == "object"
                and isinstance(schema.get("properties"), dict)
                and schema["properties"]
            ):
                problems.append(
                    f'{cfg.fields}: a JSON Schema with "type": "object" and its "properties"'
                )
    page = folder / "index.html"
    if not page.is_file():
        problems.append("index.html is missing")
    else:
        parser = _Page()
        parser.feed(page.read_text(encoding="utf-8"))
        if not parser.title:
            problems.append("index.html has no <title>")
        for remote in parser.remote:
            problems.append(
                f"index.html loads from elsewhere: {remote} (use /_brand/, /_kit/ or inline)"
            )
        for app_id in parser.app_ids:
            if app_id != cfg.id:
                problems.append(f"index.html: data-app={app_id!r} is not this app's id {cfg.id}")
    return problems


def _site_apps(path: Path) -> list[dict]:
    with path.open("rb") as f:
        data = tomllib.load(f)
    return list((data.get("apps") or {}).get("app") or [])


def _check_site(cfg: appconfig.AppConfig, apps: list[dict]) -> tuple[list[str], list[str]]:
    """(problems, notes) of the app against site.toml's [[apps.app]]."""
    problems, notes = [], []
    entry = next((a for a in apps if a.get("name") == cfg.name), None)
    if entry is None:
        notes.append(f"{cfg.name} is not in [[apps.app]] yet (a person adds it to deploy)")
    else:
        if "id" in entry and entry["id"] != cfg.id:
            problems.append(
                f"site.toml lists {cfg.name} with id {entry['id']}, app.toml has {cfg.id}"
            )
        if "owner" in entry and entry["owner"] != cfg.owner:
            problems.append(
                f"site.toml lists {cfg.name} with owner {entry['owner']}, app.toml has {cfg.owner}"
            )
        if "id" not in entry:
            notes.append(f"site.toml's entry for {cfg.name} has no id yet")
    others = [a.get("name") for a in apps if a.get("id") == cfg.id and a.get("name") != cfg.name]
    if others:
        problems.append(f"id {cfg.id} belongs to {others} in site.toml")
    return problems, notes


def app_folders(folder: Path) -> list[Path]:
    """The app folders under ``folder``: itself, or each ``*/`` with app.toml."""
    if (folder / "app.toml").is_file():
        return [folder]
    return sorted(p.parent for p in folder.glob("*/app.toml"))


def check_dates(cfg: appconfig.AppConfig, on: dt.date | None = None) -> tuple[list[str], list[str]]:
    """(problems, warnings) that depend on the day: contract 1's end, contract 2
    (still accepted), contract 3's review_by window."""
    on = on or today()
    problems: list[str] = []
    warnings: list[str] = []
    if cfg.contract == 1:
        if on > appconfig.CONTRACT_1_UNTIL:
            problems.append(
                f"contract 1 ended on {appconfig.CONTRACT_1_UNTIL}: move to contract 3 "
                "(contract/CONTRACT.md, 'Migrate')"
            )
        else:
            warnings.append(
                f"warning: contract 1 is accepted until {appconfig.CONTRACT_1_UNTIL}; "
                "move to contract 3 (contract/CONTRACT.md, 'Migrate')"
            )
    elif cfg.contract == 2:
        warnings.append(
            "warning: contract 2 is still accepted; move to contract 3 (tier, review_by, "
            "[data]; contract/CONTRACT.md, 'Migrate')"
        )
    else:
        review_by = appconfig.parse_date(cfg.review_by)
        limit = on + dt.timedelta(days=appconfig.REVIEW_MAX_DAYS)
        if review_by < on:
            problems.append(
                f"review_by {cfg.review_by} has passed: the owner confirms the app is still "
                f"needed by setting a new day, at most {appconfig.REVIEW_MAX_DAYS} days ahead "
                f"(by {limit})"
            )
        elif review_by > limit:
            problems.append(
                f"review_by {cfg.review_by} is more than {appconfig.REVIEW_MAX_DAYS} days "
                f"ahead: {limit} at the latest"
            )
    return problems, warnings


def _check_code(folder: Path, cfg: appconfig.AppConfig) -> list[str]:
    """What a look at the code can tell: data handlers for personal = true.
    ``check --live`` is the real test; this only catches the obvious miss."""
    if cfg.kind != "container" or not cfg.personal:
        return []
    code = "".join(
        p.read_text(encoding="utf-8", errors="replace")
        for p in sorted(folder.glob("app/**/*.py"))
        if "__pycache__" not in p.parts
    )
    missing = [f for f in ("data_export", "data_delete") if f not in code]
    if not code or not missing:
        return []
    return [
        f"[data] personal = true, but app/ never calls {['platform.' + m for m in missing]}: "
        f"the app must answer {appconfig.DATA_EXPORT_PATH} and {appconfig.DATA_DELETE_PATH}"
    ]


def check_folder(folder: Path, site_apps: list[dict] | None = None) -> tuple[list[str], list[str]]:
    """(problems, notes) of one app folder; notes starting with "warning:" are warnings."""
    try:
        cfg = appconfig.load(folder / "app.toml")
    except appconfig.AppTomlError as e:
        return [f"app.toml: {e}"], []
    problems = (_check_container if cfg.kind == "container" else _check_static)(folder, cfg)
    problems += _check_code(folder, cfg)
    agent_problems, agent_warnings = check_agent(folder, cfg)
    problems += agent_problems
    styled = design.style_problems(folder, cfg.kind)
    if cfg.contract >= 3:
        problems += styled
    dated, warnings = check_dates(cfg)
    warnings = [*warnings, *agent_warnings, *role_warnings(cfg)]
    if cfg.contract < 3:
        warnings = [
            *warnings,
            *(f"warning: style (an error from contract 3): {s}" for s in styled),
        ]
    # The UX rules (contract/UX.md, plan 042): warnings for now; the firm ones
    # become errors for contract 3 with the kit release of plan 042 step 9.
    warnings += [
        f"warning: UX {f}"
        + (f" (an error for contract 3 from {uxcheck.FIRM_FROM})" if f.firm else "")
        for f in uxcheck.ux_findings(folder, cfg.kind)
    ]
    # The frame (plan 045, D316): pages and navigation in app.toml, the kit's
    # layouts, no frame of its own. Warnings in this minor; errors for
    # contract 3 from uxcheck.FIRM_FROM, with plan 042's.
    warnings += [
        f"warning: UX {f} (an error for contract 3 from {uxcheck.FIRM_FROM})"
        for f in uxcheck.frame_findings(folder, cfg)
    ]
    # The layouts gallery and workspace and the agent panel (plan 051, D370):
    # the same strictness.
    warnings += [
        f"warning: UX {f} (an error for contract 3 from {uxcheck.FIRM_FROM})"
        for f in uxcheck.layout_findings(folder, cfg)
    ]
    # The agent window (plan 057): plan 051's panel macros can go, and the
    # start tiles' words exist.
    warnings += [
        f"warning: UX {f}"
        + (f" (an error for contract 3 from {uxcheck.FIRM_FROM})" if f.firm else "")
        for f in uxcheck.agent_window_findings(folder, cfg)
    ]
    problems += dated
    about = f"{cfg.kind} app {cfg.name} ({cfg.id}), owner {cfg.owner}, contract {cfg.contract}"
    if cfg.contract >= 3:
        about += f", tier {cfg.tier}, review by {cfg.review_by}"
        if cfg.provides:
            about += f", provides {list(cfg.tool_names)}"
        if cfg.has_agent_face:
            face = [
                k
                for k in appconfig.AGENT_KEYS
                if k != "waits" and cfg.agent and getattr(cfg.agent, k)
            ]
            about += f", agent {face}, views {list(cfg.view_names)}"
        if cfg.look:
            about += f", look {cfg.look.label}"
        if cfg.roles:
            about += f", roles {list(cfg.role_ids)}"
    notes = [about, *warnings]
    if site_apps is not None:
        more, extra = _check_site(cfg, site_apps)
        problems += more
        notes += extra
    return problems, notes


# --- check --live ------------------------------------------------------------

LIVE_TIMEOUT = 5.0
# Who `check --live` calls the tools of an app with roles as (plan 059).
LIVE_AGENT = "agent:nexpatch-app-check"
READY_STATUSES = ("ok", "degraded", "down")
CHECK_STATUSES = ("ok", "degraded", "down")
REQUIRED_METRICS = {
    "app_info": "gauge",
    "app_http_requests_total": "counter",
    "app_http_request_duration_seconds": "histogram",
    "app_ready": "gauge",
}
JOBS_METRICS = {"app_jobs": "gauge", "app_job_duration_seconds": "histogram"}
WELL_KNOWN_KEYS = ("contract", "id", "name", "owner", "kind", "version", "revision")
WELL_KNOWN_KEYS_V3 = ("tier", "review_by", "personal", "provides")
# Who check --live asks the data endpoints about: nobody's address (RFC 2606).
LIVE_DATA_USER = "nexpatch-app-check@example.invalid"
_SAMPLE_RE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{(.*)\})?\s+(\S+)")
_LABEL_RE = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"')


def _live_get(url: str) -> tuple[int, str, bytes]:
    """(status, content type, body) of a GET; status 0 when unreachable."""
    request = urllib.request.Request(url, headers={"User-Agent": f"nexpatch-app/{__version__}"})  # noqa: S310 - http(s) checked by the caller
    try:
        with urllib.request.urlopen(request, timeout=LIVE_TIMEOUT) as response:  # noqa: S310
            return response.status, response.headers.get("Content-Type", ""), response.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()
    except (OSError, ValueError) as e:
        return 0, "", type(e).__name__.encode()


def _live_post(
    url: str, body: bytes, headers: dict[str, str] | None = None
) -> tuple[int, str, bytes]:
    """(status, content type, body) of a POST of JSON; status 0 when unreachable."""
    request = urllib.request.Request(  # noqa: S310 - http(s) checked by the caller
        url,
        data=body,
        method="POST",
        headers={"User-Agent": f"nexpatch-app/{__version__}", "Content-Type": "application/json"}
        | (headers or {}),
    )
    try:
        with urllib.request.urlopen(request, timeout=LIVE_TIMEOUT) as response:  # noqa: S310
            return response.status, response.headers.get("Content-Type", ""), response.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()
    except (OSError, ValueError) as e:
        return 0, "", type(e).__name__.encode()


def _json_of(problems: list[str], path: str, body: bytes) -> object:
    try:
        return json.loads(body)
    except ValueError:
        problems.append(f"{path}: not JSON")
        return None


def parse_metrics(text: str) -> tuple[dict[str, str], list[tuple[str, dict[str, str]]]]:
    """({family: type} from the # TYPE lines, [(sample name, labels)])."""
    types: dict[str, str] = {}
    samples: list[tuple[str, dict[str, str]]] = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("# TYPE "):
            parts = line.split()
            if len(parts) >= 4:
                types[parts[2]] = parts[3]
        elif line and not line.startswith("#"):
            match = _SAMPLE_RE.match(line)
            if match:
                labels = {
                    k: v.replace('\\"', '"').replace("\\\\", "\\")
                    for k, v in _LABEL_RE.findall(match.group(3) or "")
                }
                samples.append((match.group(1), labels))
    return types, samples


def check_live(base_url: str, cfg: appconfig.AppConfig | None = None) -> list[str]:
    """The problems of a running app against the contract's endpoints (v2 and v3).
    With ``cfg`` (the app's app.toml), also that the app is that app and serves
    the tools and data endpoints app.toml declares."""
    base = base_url.rstrip("/")
    if not re.match(r"^https?://[^/\s]+", base):
        return [f"{base_url}: an http:// or https:// address"]
    problems: list[str] = []

    status, _, body = _live_get(base + appconfig.LIVE_PATH)
    if status != 200:
        problems.append(f"{appconfig.LIVE_PATH}: answered {status or body.decode()}, not 200")
    elif _json_of(problems, appconfig.LIVE_PATH, body) not in ({"status": "ok"}, None):
        problems.append(f'{appconfig.LIVE_PATH}: the answer is not {{"status": "ok"}}')

    status, _, body = _live_get(base + appconfig.READY_PATH)
    ready = None
    if status not in (200, 503):
        problems.append(
            f"{appconfig.READY_PATH}: answered {status or body.decode()}, not 200 or 503"
        )
    else:
        ready = _json_of(problems, appconfig.READY_PATH, body)
    if ready is not None:
        problems += _ready_problems(ready, status)

    status, _, body = _live_get(base + "/.well-known/nexpatch-app")
    about = None
    if status != 200:
        problems.append(f"/.well-known/nexpatch-app: answered {status or body.decode()}, not 200")
    else:
        about = _json_of(problems, "/.well-known/nexpatch-app", body)
        if not isinstance(about, dict):
            problems.append("/.well-known/nexpatch-app: not a JSON object")
            about = None
        else:
            missing = [k for k in (*WELL_KNOWN_KEYS, "template") if k not in about]
            if missing:
                problems.append(f"/.well-known/nexpatch-app: {missing} missing")
            if about.get("contract") not in appconfig.CONTRACTS:
                problems.append(f"/.well-known/nexpatch-app: contract {about.get('contract')!r}")
            elif about.get("contract") >= 2 and about.get("template") not in appconfig.TEMPLATES:
                problems.append(
                    f"/.well-known/nexpatch-app: template {about.get('template')!r} "
                    f"(contract {about.get('contract')}: one of {list(appconfig.TEMPLATES)})"
                )
            elif about.get("contract") == 3:
                missing = [k for k in WELL_KNOWN_KEYS_V3 if k not in about]
                if missing:
                    problems.append(f"/.well-known/nexpatch-app: {missing} missing (contract 3)")

    status, content_type, body = _live_get(base + appconfig.METRICS_PATH)
    if status != 200:
        problems.append(f"{appconfig.METRICS_PATH}: answered {status or body.decode()}, not 200")
    else:
        if not content_type.startswith("text/plain"):
            problems.append(
                f"{appconfig.METRICS_PATH}: content type {content_type!r}, not text/plain"
            )
        problems += _metrics_problems(body.decode("utf-8", errors="replace"), about)
    if isinstance(ready, dict) and about is not None:
        for key in ("version", "revision", "contract", "template"):
            if key in ready and ready[key] != about.get(key):
                problems.append(
                    f"{appconfig.READY_PATH}: {key} {ready[key]!r}, well-known says {about.get(key)!r}"
                )
    if cfg is not None and about is not None:
        problems += _app_toml_problems(cfg, about)
    contract = cfg.contract if cfg is not None else (about or {}).get("contract")
    if contract == 3:
        problems += _v3_live_problems(base, cfg, about)
    return problems


def look_artwork(cfg: object) -> str:
    """app.toml's ``[look] artwork`` ("" for none). ``[look]`` is plan 051's
    (D365, D367): until the kit reads it there is nothing to check."""
    look = getattr(cfg, "look", None)
    artwork = getattr(look, "artwork", "") if look is not None else ""
    return artwork if isinstance(artwork, str) else ""


def check_live_look(base_url: str, cfg: object) -> list[str]:
    """Rule S10 (plan 051, D370): ``[look] artwork`` is one of the
    installation's, as ``/_brand/brand.json`` lists them (apphost serves it on
    the apps' host). Lines to print: a warning until uxcheck.FIRM_FROM, or a
    note when no brand is served (a local run); never a problem."""
    artwork = look_artwork(cfg)
    if not artwork:
        return []
    path = "/_brand/brand.json"
    status, _, body = _live_get(base_url.rstrip("/") + path)
    if status != 200:
        return [
            f"note: [look] artwork {artwork!r} not checked: {path} answered"
            f" {status or body.decode()} (the installation serves it; a local run has none)"
        ]
    try:
        brand = json.loads(body)
    except ValueError:
        return [f"note: [look] artwork {artwork!r} not checked: {path} is not JSON"]
    return [
        f"warning: UX {f} (an error for contract 3 from {uxcheck.FIRM_FROM})"
        for f in uxcheck.artwork_findings(artwork, brand)
    ]


def _app_toml_problems(cfg: appconfig.AppConfig, about: dict) -> list[str]:
    """The running app is the one app.toml describes."""
    want: dict[str, object] = {"id": cfg.id, "contract": cfg.contract}
    if cfg.contract >= 3:
        want |= {
            "tier": cfg.tier,
            "review_by": cfg.review_by,
            "personal": cfg.personal,
            "provides": list(cfg.tool_names),
        }
    return [
        f"/.well-known/nexpatch-app: {key} {about.get(key)!r}, app.toml says {value!r}"
        for key, value in want.items()
        if key in about and about.get(key) != value
    ]


def _v3_live_problems(base: str, cfg: appconfig.AppConfig | None, about: dict | None) -> list[str]:
    """Contract 3: /_app/tools names what app.toml provides, each tool's schemas,
    and the data endpoints when the app stores personal data."""
    problems: list[str] = []
    about = about or {}
    app_id = cfg.id if cfg is not None else about.get("id")
    declared = list(cfg.tool_names) if cfg is not None else about.get("provides")
    personal = cfg.personal if cfg is not None else about.get("personal") is True

    path = appconfig.TOOLS_PATH
    status, _, body = _live_get(base + path)
    served: list[str] = []
    reserved: list[str] = []
    if status != 200:
        problems.append(f"{path}: answered {status or body.decode()}, not 200 (contract 3)")
    else:
        listing = _json_of(problems, path, body)
        if not isinstance(listing, dict) or not isinstance(listing.get("tools"), list):
            problems.append(f'{path}: not {{"contract": 3, "app", "tools": [...]}}')
        else:
            if listing.get("contract") != 3:
                problems.append(f"{path}: contract {listing.get('contract')!r}, not 3")
            if listing.get("app") != app_id:
                problems.append(f"{path}: app {listing.get('app')!r}, not {app_id!r}")
            for tool in listing["tools"]:
                problem = _tool_problem(tool)
                if problem:
                    problems.append(f"{path}: {problem}")
                elif tool.get("reserved") is True:
                    reserved.append(tool["name"])
                else:
                    served.append(tool["name"])
                    problems += [f"{path}: {p}" for p in _declared_problems(tool, cfg)]
    if status == 200 and cfg is not None:
        problems += _reserved_problems(cfg, reserved)
    if status == 200 and isinstance(declared, list):
        if sorted(served) != sorted(declared):
            only_served = sorted(set(served) - set(declared))
            only_declared = sorted(set(declared) - set(served))
            problems.append(
                f"{path}: the served tools and app.toml's [[provides]] differ: "
                f"served only {only_served}, declared only {only_declared}"
            )
        if served:
            # Neither call runs a tool: an unknown name, then a body that is not JSON.
            status, _, _ = _live_post(base + f"{path}/nexpatch_app_check_unknown", b"{}")
            if status != 404:
                problems.append(f"{path}/<unknown tool>: answered {status}, not 404")
            status, _, _ = _live_post(base + f"{path}/{served[0]}", b"{not json")
            if status != 400:
                problems.append(
                    f"{path}/{served[0]}: a body that is not JSON got {status}, not 400"
                )

    if cfg is not None and cfg.roles:
        problems += _roles_live_problems(base, cfg)
    if personal:
        problems += _data_live_problems(base, app_id)
    problems += _agent_live_problems(base, cfg, app_id, reserved)
    return problems


def _roles_live_problems(base: str, cfg: appconfig.AppConfig) -> list[str]:
    """Plan 059: /_app/roles says what app.toml's [[role]] says."""
    problems: list[str] = []
    path = appconfig.ROLES_PATH
    status, _, body = _live_get(base + path)
    if status != 200:
        return [f"{path}: answered {status or body.decode()}, not 200 (the app has [[role]])"]
    served = _json_of(problems, path, body)
    if not problems and served != cfg.describe_roles():
        problems.append(f"{path}: differs from app.toml's [[role]] {list(cfg.role_ids)}")
    return problems


def _live_roles(base: str, cfg: appconfig.AppConfig | None) -> list[dict]:
    """The app's roles: app.toml's, else what /_app/roles serves; [] for none."""
    if cfg is not None:
        return cfg.describe_roles()["roles"] if cfg.roles else []
    status, _, body = _live_get(base + appconfig.ROLES_PATH)
    served = _json_of([], appconfig.ROLES_PATH, body) if status == 200 else None
    found = served.get("roles") if isinstance(served, dict) else None
    if not isinstance(found, list):
        return []
    return [r for r in found if isinstance(r, dict) and isinstance(r.get("id"), str)]


def _agent_headers(roles: list[dict]) -> dict[str, str] | None:
    """A tool call's headers as the relay sends them for an agent with the
    first role an agent may have, includes expanded; None without one."""
    first = next((r["id"] for r in roles if not r.get("people_only")), None)
    if first is None:
        return None
    includes = {r["id"]: r.get("includes") or [] for r in roles}
    mine: list[str] = []
    waiting = [first]
    while waiting:
        role = waiting.pop()
        if role in includes and role not in mine:
            mine.append(role)
            waiting += includes[role]
    return {"X-NexPatch-Caller": LIVE_AGENT, "X-NexPatch-Roles": ",".join(sorted(mine))}


def check_live_access(
    base_url: str, cfg: appconfig.AppConfig | None
) -> tuple[list[str], list[str]]:
    """(problems, notes) of an app with roles: it refuses an agent without a
    role every tool (403). No tool runs: the body is no input of any. Agents
    on ``log`` are let through; from outside that looks like a rule that does
    not hold, so it is a problem only when ``NEXPATCH_ACCESS`` is set here too
    (what the app got) and says ``enforce``, else a note."""
    base = base_url.rstrip("/")
    if not _live_roles(base, cfg):
        return [], []
    path = appconfig.TOOLS_PATH
    status, _, body = _live_get(base + path)
    listing = _json_of([], path, body) if status == 200 else None
    listed = listing.get("tools") if isinstance(listing, dict) else None
    problems, open_to_all = [], []
    for tool in listed if isinstance(listed, list) else []:
        name = tool.get("name") if isinstance(tool, dict) else None
        if not isinstance(name, str):
            continue  # check_live says what is wrong with the listing
        status, _, _ = _live_post(base + f"{path}/{name}", b"[]", {"X-NexPatch-Caller": LIVE_AGENT})
        if status == 400:
            open_to_all.append(name)
        elif status != 403:
            problems.append(f"{path}/{name}: an agent without a role got {status}, not 403")
    if not open_to_all:
        return problems, []
    text = os.environ.get(roles.ACCESS_ENV, "").strip()
    try:
        enforced = bool(text) and roles.parse(text).agents == roles.ENFORCE
    except roles.AccessError:
        enforced = True  # as the kit reads it: closed
    if enforced:
        problems.append(
            f"{path}: an agent without a role may call {open_to_all}, but "
            f"{roles.ACCESS_ENV} says agents enforce"
        )
        return problems, []
    return problems, [
        f"note: an agent without a role may call {open_to_all}: right only while agents are on "
        f"log (set {roles.ACCESS_ENV} as the app has it to check that)"
    ]


def _declared_problems(tool: dict, cfg: appconfig.AppConfig | None) -> list[str]:
    """An app's own tool says the effect and view app.toml declares (plan 049)."""
    declared = cfg.provided(tool["name"]) if cfg is not None else None
    if declared is None:
        return []
    return [
        f"tool {tool['name']}: {key} {tool.get(key, '')!r}, app.toml says {getattr(declared, key)!r}"
        for key in ("effect", "view")
        if tool.get(key, "") != getattr(declared, key)
    ]


def _reserved_problems(cfg: appconfig.AppConfig, reserved: list[str]) -> list[str]:
    """The kit's tools are there when they apply (plan 049); `guide` depends on
    agent.md's long part and is checked through /_app/agent."""
    path = appconfig.TOOLS_PATH
    want = set()
    if cfg.agent is not None and cfg.agent.state:
        want.add("state")
    if cfg.jobs_offered:
        want |= {"job_status", "job_cancel"}
    missing = sorted(want - set(reserved))
    return [f"{path}: the kit's tools {missing} are missing"] if missing else []


def state_problems(state: object) -> list[str]:
    """What breaks the state's shape (plan 049, D346); standard library only."""
    if not isinstance(state, dict):
        return ["not a JSON object"]
    problems = []
    unknown = sorted(set(state) - {"summary", "attention", "counts", "updated"})
    if unknown:
        problems.append(f"unknown keys {unknown}")
    summary = state.get("summary")
    if not isinstance(summary, str) or not summary.strip() or "\n" in summary:
        problems.append("summary is not one line of text")
    elif len(summary) > appconfig.STATE_SUMMARY_MAX:
        problems.append(f"summary is longer than {appconfig.STATE_SUMMARY_MAX} characters")
    attention = state.get("attention")
    if not isinstance(attention, list) or len(attention) > appconfig.STATE_ATTENTION_MAX:
        problems.append(f"attention is not a list of at most {appconfig.STATE_ATTENTION_MAX}")
    else:
        for item in attention:
            if not isinstance(item, dict) or not isinstance(item.get("title"), str):
                problems.append("an attention item has no title")
            else:
                href = str(item.get("href") or "")
                if href and (not href.startswith("/") or href.startswith("//")):
                    problems.append(f"attention {item['title']!r}: href is not a path of the app")
                if item.get("kind", "needs") not in ("needs", "failed"):
                    problems.append(f"attention {item['title']!r}: kind is not needs or failed")
    counts = state.get("counts")
    if not isinstance(counts, dict) or len(counts) > appconfig.STATE_COUNTS_MAX:
        problems.append(f"counts is not an object of at most {appconfig.STATE_COUNTS_MAX}")
    elif not all(isinstance(v, int) and not isinstance(v, bool) for v in counts.values()):
        problems.append("counts holds something that is not a whole number")
    if not isinstance(state.get("updated"), str):
        problems.append("updated is missing")
    return problems


def _agent_live_problems(
    base: str, cfg: appconfig.AppConfig | None, app_id: object, reserved: list[str]
) -> list[str]:
    """Plan 049: /_app/agent, and /_app/state and the tools `state` and `guide`
    where they apply."""
    problems: list[str] = []
    path = appconfig.AGENT_PATH
    status, _, body = _live_get(base + path)
    face = cfg is not None and cfg.has_agent_face
    if status == 404 and not face:
        return problems  # a kit from before plan 049
    if status != 200:
        problems.append(f"{path}: answered {status or body.decode()}, not 200")
        return problems
    agent = _json_of(problems, path, body)
    if not isinstance(agent, dict):
        problems.append(f"{path}: not a JSON object")
        return problems
    for key, kind in (("instructions", str), ("guide", bool), ("state", bool), ("views", list)):
        if not isinstance(agent.get(key), kind):
            problems.append(f"{path}: {key} is not a {kind.__name__}")
    if agent.get("app") != app_id:
        problems.append(f"{path}: app {agent.get('app')!r}, not {app_id!r}")
    if len(agent.get("instructions") or "") > appconfig.GUIDE_SHORT_MAX:
        problems.append(f"{path}: instructions longer than {appconfig.GUIDE_SHORT_MAX} characters")
    if cfg is not None:
        if bool(agent.get("state")) != bool(cfg.agent and cfg.agent.state):
            problems.append(f"{path}: state {agent.get('state')!r}, app.toml says otherwise")
        if agent.get("views") != list(cfg.view_names):
            problems.append(
                f"{path}: views {agent.get('views')!r}, app.toml has {list(cfg.view_names)}"
            )
        if cfg.agent is not None and cfg.agent.guide and not agent.get("instructions"):
            problems.append(f"{path}: no instructions, but app.toml names {cfg.agent.guide}")
    # An app with roles answers an agent only with one (plan 059).
    roles = _live_roles(base, cfg)
    caller = _agent_headers(roles)
    may_call = not roles or caller is not None
    if agent.get("state") is True:
        answers = [(appconfig.STATE_PATH, _live_get(base + appconfig.STATE_PATH))]
        if may_call:
            where = f"{appconfig.TOOLS_PATH}/state"
            answers.append((where, _live_post(base + where, b"{}", caller)))
        for where, (status, _, body) in answers:
            if status != 200:
                problems.append(f"{where}: answered {status or body.decode()}, not 200")
                continue
            found = _json_of(problems, where, body)
            if found is not None:
                problems += [f"{where}: {p}" for p in state_problems(found)]
    else:
        status, _, _ = _live_get(base + appconfig.STATE_PATH)
        if status != 404:
            problems.append(
                f"{appconfig.STATE_PATH}: answered {status}, not 404 (no [agent] state)"
            )
    if agent.get("guide") is True and may_call:
        where = f"{appconfig.TOOLS_PATH}/guide"
        status, _, body = _live_post(base + where, b"{}", caller)
        found = _json_of(problems, where, body) if status == 200 else None
        if status != 200:
            problems.append(f"{where}: answered {status or body.decode()}, not 200")
        elif not isinstance(found, dict) or not isinstance(found.get("guide"), str):
            problems.append(f'{where}: not {{"guide": "<the long part>"}}')
    elif "guide" in reserved and agent.get("guide") is not True:
        problems.append(f"{appconfig.TOOLS_PATH}: lists `guide`, but {path} says there is none")
    names = list(cfg.view_names) if cfg is not None else agent.get("views")
    if names:
        problems += _views_live_problems(base, names)
    return problems


def _views_live_problems(base: str, names: list) -> list[str]:
    """Plan 049, D349: /_app/views names the views, and each is one
    self-contained text/html;profile=mcp-app document that keeps the rules."""
    problems: list[str] = []
    path = appconfig.VIEWS_PATH
    status, _, body = _live_get(base + path)
    if status != 200:
        return [f"{path}: answered {status or body.decode()}, not 200"]
    listing = _json_of(problems, path, body)
    served = (
        [v.get("name") for v in listing["views"] if isinstance(v, dict)]
        if isinstance(listing, dict) and isinstance(listing.get("views"), list)
        else None
    )
    if served != list(names):
        problems.append(f"{path}: views {served!r}, app.toml has {list(names)}")
    for name in names:
        where = f"{path}/{name}"
        status, content_type, body = _live_get(base + where)
        if status != 200:
            problems.append(f"{where}: answered {status}, not 200")
            continue
        if not content_type.replace(" ", "").startswith(appconfig.VIEW_MIME):
            problems.append(f"{where}: content type {content_type!r}, not {appconfig.VIEW_MIME}")
        document = body.decode("utf-8", errors="replace")
        problems += [f"{where}: {p}" for p in viewcheck.document_problems(document)]
    return problems


def _tool_problem(tool: object) -> str | None:
    if not isinstance(tool, dict):
        return "a tool is not an object"
    name = tool.get("name")
    if not isinstance(name, str) or not appconfig.TOOL_NAME_RE.match(name):
        return f"tool name {name!r}"
    description = tool.get("description")
    if not isinstance(description, str) or not description.strip() or len(description) > 200:
        return f"tool {name}: description is not a text of 1 to 200 characters"
    for key in ("input_schema", "output_schema"):
        schema = tool.get(key)
        if not isinstance(schema, dict) or schema.get("type") != "object":
            return f'tool {name}: {key} is not a JSON Schema with "type": "object"'
    if "effect" in tool and tool["effect"] not in appconfig.EFFECTS:
        return f"tool {name}: effect {tool['effect']!r}, not one of {list(appconfig.EFFECTS)}"
    visibility = tool.get("visibility", ["model", "app"])
    if not isinstance(visibility, list) or not set(visibility) <= {"model", "app"}:
        return f"tool {name}: visibility {visibility!r}: a list of 'model' and 'app'"
    if tool.get("reserved") is True and name not in appconfig.RESERVED_TOOLS:
        return f"tool {name}: reserved, but not one of the kit's {list(appconfig.RESERVED_TOOLS)}"
    if tool.get("reserved") is not True and name in appconfig.RESERVED_TOOLS:
        return f"tool {name}: the kit's name, not marked reserved"
    return None


def _data_live_problems(base: str, app_id: object) -> list[str]:
    """personal = true: both data endpoints answer, for nobody's address."""
    problems: list[str] = []
    query = "?user=" + urllib.parse.quote(LIVE_DATA_USER)
    path = appconfig.DATA_EXPORT_PATH
    status, _, body = _live_get(base + path + query)
    if status != 200:
        problems.append(f"{path}: answered {status or body.decode()}, not 200 (personal = true)")
    else:
        answer = _json_of(problems, path, body)
        if not (
            isinstance(answer, dict)
            and answer.get("user") == LIVE_DATA_USER
            and answer.get("app") == app_id
            and isinstance(answer.get("records"), list)
        ):
            problems.append(
                f'{path}: not {{"user": "<email>", "app": "{app_id}", "records": [...]}}'
            )
    path = appconfig.DATA_DELETE_PATH
    status, _, body = _live_post(base + path + query, b"")
    if status != 200:
        problems.append(f"{path}: answered {status or body.decode()}, not 200 (personal = true)")
    else:
        answer = _json_of(problems, path, body)
        deleted = answer.get("deleted") if isinstance(answer, dict) else None
        if (
            not isinstance(answer, dict)
            or answer.get("user") != LIVE_DATA_USER
            or isinstance(deleted, bool)
            or not isinstance(deleted, int)
        ):
            problems.append(f'{path}: not {{"user": "<email>", "deleted": <int>}}')
    return problems


def _ready_problems(ready: object, status: int) -> list[str]:
    path = appconfig.READY_PATH
    if not isinstance(ready, dict):
        return [f"{path}: not a JSON object"]
    problems = []
    state = ready.get("status")
    if state not in READY_STATUSES:
        problems.append(f"{path}: status {state!r}, not one of {list(READY_STATUSES)}")
    elif (status == 503) != (state == "down"):
        problems.append(f"{path}: status {state!r} with HTTP {status} (503 only for down)")
    checks = ready.get("checks")
    if not isinstance(checks, dict):
        problems.append(f"{path}: checks is not an object")
    else:
        for name, check in checks.items():
            if not isinstance(check, dict) or check.get("status") not in CHECK_STATUSES:
                problems.append(f"{path}: check {name}: status not one of {list(CHECK_STATUSES)}")
                continue
            ms = check.get("ms")
            if isinstance(ms, bool) or not isinstance(ms, int | float) or ms < 0:
                problems.append(f"{path}: check {name}: ms {ms!r} is not a duration")
            detail = check.get("detail")
            if detail is not None and (not isinstance(detail, str) or len(detail) > 200):
                problems.append(f"{path}: check {name}: detail is not a text of up to 200")
    for key in ("version", "revision"):
        if not isinstance(ready.get(key), str):
            problems.append(f"{path}: {key} missing")
    if ready.get("contract") not in appconfig.CONTRACTS:
        problems.append(f"{path}: contract {ready.get('contract')!r}")
    if "template" not in ready:
        problems.append(f"{path}: template missing")
    return problems


def _metrics_problems(text: str, about: dict | None) -> list[str]:
    path = appconfig.METRICS_PATH
    types, samples = parse_metrics(text)
    required = dict(REQUIRED_METRICS)
    if about is not None and about.get("template") == "jobs":
        required |= JOBS_METRICS
    problems = []
    for name, kind in required.items():
        if name not in types:
            problems.append(f"{path}: {name} ({kind}) is missing")
        elif types[name] != kind:
            problems.append(f"{path}: {name} is a {types[name]}, not a {kind}")
    infos = [labels for name, labels in samples if name == "app_info"]
    if "app_info" in types and len(infos) != 1:
        problems.append(f"{path}: app_info has {len(infos)} samples, not 1")
    elif infos and about is not None:
        info = infos[0]
        want = {
            "version": str(about.get("version")),
            "revision": str(about.get("revision")),
            "contract": str(about.get("contract")),
            "template": about.get("template") or "",
        }
        for key, value in want.items():
            if info.get(key) != value:
                problems.append(
                    f"{path}: app_info {key}={info.get(key)!r}, well-known says {value!r}"
                )
    return problems


def cmd_check(args: argparse.Namespace) -> int:
    if args.live:
        if len(args.dirs) > 1 or args.site:
            raise appconfig.AppTomlError("check --live takes the app's address and one folder")
        folder = Path(args.dirs[0] if args.dirs else ".")
        cfg = None
        if (folder / "app.toml").is_file():
            cfg = appconfig.load(folder / "app.toml")
        elif args.dirs:
            raise appconfig.AppTomlError(f"{folder}: no app.toml")
        problems = check_live(args.live, cfg)
        refusals, notes = check_live_access(args.live, cfg)
        problems += refusals
        for line in [*check_live_look(args.live, cfg), *notes]:
            print(line)
        for problem in problems:
            print(problem, file=sys.stderr)
        if not problems:
            against = f", as {folder / 'app.toml'} says" if cfg else ""
            print(f"ok: {args.live.rstrip('/')} follows the contract's endpoints{against}")
        return 1 if problems else 0
    site_apps = _site_apps(Path(args.site)) if args.site else None
    failed = False
    folders = [Path(d) for d in args.dirs or ["."]]
    seen_ids: dict[str, Path] = {}  # one id per app across all the folders given
    for top in folders:
        found = app_folders(top)
        if not found:
            print(f"{top}: no app.toml here nor in a folder below", file=sys.stderr)
            failed = True
        for folder in found:
            problems, notes = check_folder(folder, site_apps)
            try:
                app_id = appconfig.load(folder / "app.toml").id
            except appconfig.AppTomlError:
                app_id = None
            if app_id and app_id in seen_ids:
                problems.append(f"id {app_id} is also {seen_ids[app_id]}'s")
            elif app_id:
                seen_ids[app_id] = folder
            for note in notes:
                print(f"{folder}: {note}")
            for problem in problems:
                print(f"{folder}: {problem}", file=sys.stderr)
            failed = failed or bool(problems)
    if not failed:
        print("ok")
    return 1 if failed else 0


# --- labels, kind, bundle --------------------------------------------------------


def kit_labels(folder: Path) -> dict[str, str]:
    """The labels app.yml adds to the image (plan 045, D315): the kit's
    version and the number of ``check`` warnings, so /_status/ shows drift."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        kit = version("nexpatch-app")
    except PackageNotFoundError:  # pragma: no cover - the kit runs from a checkout
        from nexpatch_app import __version__ as kit
    _, notes = check_folder(folder)
    warnings = sum(1 for n in notes if n.startswith("warning:"))
    return {"ai.nexpatch.app.kit": kit, "ai.nexpatch.app.warnings": str(warnings)}


def cmd_labels(args: argparse.Namespace) -> int:
    if args.kit:
        for key, value in kit_labels(Path(".")).items():
            print(f"{key}={value}")
        return 0
    if args.json:
        print(json.dumps(appconfig.load().labels(), indent=2))
        return 0
    return appconfig.main([args.mode] if args.mode else [])


def cmd_page_add(args: argparse.Namespace) -> int:
    from nexpatch_app import pageadd

    folder = Path(args.dir)
    result = pageadd.plan(
        folder,
        args.path,
        args.words,
        args.layout,
        args.group,
        False if args.no_nav else None,
        args.icon,
    )
    for path in pageadd.write(result):
        print(f"{'new' if path in result.new else 'changed'}: {path.relative_to(folder)}")
    if result.route:
        print(
            f"{result.route} answers {args.path} already: its page should extend "
            f"nexpatch/layouts/{args.layout}.html"
        )
    if result.hint:
        print(result.hint)
    print(
        f"ok: {args.path} ({args.layout}); improve the words in app/words.py, then "
        "`nexpatch-app check` and the tests"
    )
    return 0


def folder_kind(folder: Path) -> str:
    """container or static (app.toml here), folders (static apps below), else error."""
    if (folder / "app.toml").is_file():
        return appconfig.load(folder / "app.toml").kind
    if app_folders(folder):
        return "folders"
    raise appconfig.AppTomlError(f"{folder}: no app.toml here nor in a folder below")


def cmd_kind(args: argparse.Namespace) -> int:
    print(folder_kind(Path(args.dir)))
    return 0


def cmd_bundle(args: argparse.Namespace) -> int:
    folder = Path(args.dir)
    cfg = appconfig.load(folder / "app.toml")
    if cfg.kind != "static":
        raise appconfig.AppTomlError("bundle is for static apps")
    brand = args.brand or os.environ.get(design.BRAND_DIR_ENV, "").strip()
    if brand and not (Path(brand) / "tokens.css").is_file():
        raise appconfig.AppTomlError(f"bundle: no tokens.css in the brand folder {brand}")
    if not brand:
        print(
            "note: no brand (--brand, or NEXPATCH_BRAND_DIR): the page gets the kit's neutral look",
            file=sys.stderr,
        )
    html = design.bundle(
        (folder / "index.html").read_text(encoding="utf-8"),
        title=cfg.title,
        brand=Path(brand) if brand else None,
    )
    if args.output:
        Path(args.output).write_text(html, encoding="utf-8")
    else:
        sys.stdout.write(html)
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="nexpatch-app", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)

    n = sub.add_parser("new", help="start an app from the kit's files")
    n.add_argument("name")
    n.add_argument("--owner", required=True, help="the accountable person's Keycloak username")
    n.add_argument(
        "--template",
        choices=appconfig.TEMPLATES,
        help="page (static), web (the default) or jobs (web with a job queue)",
    )
    n.add_argument(
        "--kind",
        choices=appconfig.KINDS,
        help="the old way to say it: static = --template page, container = --template web",
    )
    n.add_argument(
        "--frontend", action="store_true", help="web or jobs with a Vite + React front end"
    )
    n.add_argument(
        "--briefing",
        action="store_true",
        help="a briefing app: web with a department's week and a Today page (infra plan 031)",
    )
    n.add_argument("--title")
    n.add_argument("--description")
    n.add_argument("--into", help="the folder (default app-<name>, or <name> for page)")
    n.add_argument(
        "--source",
        help=f"an app-template folder or release tarball (else ${TEMPLATES_ENV}, "
        f"{TEMPLATES_DIR}, or the GitHub release)",
    )
    n.add_argument("--ref", help="the app-template release to download, vX.Y.Z (default: newest)")
    n.set_defaults(func=cmd_new)

    i = sub.add_parser("id", help="print a fresh app id")
    i.set_defaults(func=lambda _: print(appconfig.new_id()) or 0)

    c = sub.add_parser("check", help="check app folders against the contract")
    c.add_argument("dirs", nargs="*")
    c.add_argument("--site", help="site.toml: also check id and owner against [[apps.app]]")
    c.add_argument(
        "--live",
        metavar="BASE_URL",
        help="check a running app's /_app/ endpoints, metrics and well-known (contracts 2 "
        "and 3); with a folder (default: the current one, if it has app.toml), against its app.toml",
    )
    c.set_defaults(func=cmd_check)

    labels = sub.add_parser("labels", help="the image's labels from app.toml")
    mode = labels.add_mutually_exclusive_group()
    for flag in ("--build-args", "--docker-args", "--check"):
        mode.add_argument(flag, dest="mode", action="store_const", const=flag)
    mode.add_argument("--json", action="store_true")
    mode.add_argument(
        "--kit",
        action="store_true",
        help="the kit's version and the number of check warnings, as labels (app.yml adds them)",
    )
    labels.set_defaults(func=cmd_labels, mode=None)

    pg = sub.add_parser("page", help="add a page the declared way ([[pages]] in app.toml)")
    pg_sub = pg.add_subparsers(dest="page_command", required=True)
    add = pg_sub.add_parser(
        "add", help="the [[pages]] entry, a route, the page on a kit layout, its words, a test"
    )
    add.add_argument("path", help="the page's path, such as /posts or /posts/{id}")
    add.add_argument(
        "--layout", required=True, choices=[x for x in appconfig.LAYOUTS if x != "job"]
    )
    add.add_argument("--words", required=True, help="the word key: label and title (de and en)")
    add.add_argument("--group", default="", help="one of [nav] groups (added when new)")
    add.add_argument(
        "--no-nav", action="store_true", help="no side bar entry (a page reached from another)"
    )
    add.add_argument("--icon", default="", help="a Lucide icon's name for the side bar")
    add.add_argument("--dir", default=".", help="the app's folder (default: here)")
    add.set_defaults(func=cmd_page_add)

    k = sub.add_parser("kind", help="container, static or folders")
    k.add_argument("dir", nargs="?", default=".")
    k.set_defaults(func=cmd_kind)

    b = sub.add_parser("bundle", help="a static app's page as one HTML file")
    b.add_argument("dir")
    b.add_argument("-o", "--output")
    b.add_argument(
        "--brand",
        metavar="FOLDER",
        help="the installation's brand kit (tokens.css, logo.svg, ...); "
        "default NEXPATCH_BRAND_DIR, else the neutral fallback",
    )
    b.set_defaults(func=cmd_bundle)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except appconfig.AppTomlError as e:
        print(f"nexpatch-app: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
