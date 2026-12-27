"""The design kit ``nexpatch/1``: one base layout and CSS on the brand's tokens.

``nexpatch/1`` is version 1 of the ``--np-*`` token contract (the brand kit of
NexPatch/infra, plan 020, D132), not a palette: the kit has **no colour values
of its own** (D213). Every colour comes from the installation's brand kit at
``/_brand/tokens.css``, which a page loads first; the kit's CSS uses only
``var(--np-*)``.

Container apps:

    from nexpatch_app import design
    templates = design.templates(HERE / "templates")

and every page ``{% extends "nexpatch/base.html" %}`` with the blocks
``title``, ``head`` (the app's own stylesheet), ``content`` and ``scripts``.
``platform.setup(app)`` serves two folders:

| Path | File | What |
|---|---|---|
| ``/_brand/`` | ``tokens.css`` | the ``--np-*`` colours, light and dark. apphost serves the installation's here; the app's own copy is the fallback, neutral and **generated** from NexPatch/brand-template (``scripts/gen_tokens.py``, plan 061 D445) |
| ``/_brand/`` | ``logo.svg``, ``logo-dark.svg``, ``icon.svg`` | the brand's marks, same rule; the fallback writes the app's title and its first letter |
| ``/_brand/`` | ``fonts.css``, ``font-*.woff2`` | the brand's fonts, only the installation's (D241); the fallback uses the device's |
| ``/_brand/skins/`` | ``<skin>.css`` | a skin: more ``--np-*`` values over tokens.css, only the installation's (below) |
| ``/_kit/`` | ``shell.css`` | the top bar, menus, side bar and footer every NexPatch tool shares (D133, plan 045 D309); ``nexpatch/shell.html`` draws them |
| ``/_kit/`` | ``app.css`` | the page: type, cards, forms, buttons, lists, only ``var(--np-*)`` |
| ``/_kit/`` | ``layouts.css`` | the layouts ``gallery`` and ``workspace`` (plan 051, D366), same rule |
| ``/_kit/`` | ``look.css``, ``look.js``, ``icons.svg``, ``hex.svg`` | the style guide's parts (plan 051, D365): icon tiles, the picture band, the hex motif, agent-state accents, media-first cards, the density (``nexpatch/look.html``, ``nexpatch_app.look``) |
| ``/_kit/`` | ``glass.css``, ``glass.js`` | liquid glass (D403): the bar, text on pictures and the agent's launcher bend the light at their rim where the browser draws it (Chromium), frost elsewhere; the agent's panel and window get the light without the bend; loaded by ``base.html`` |
| ``/_kit/`` | ``send.js`` | the send button of static apps (``nexpatch_app.send``) |

**Skins.** Every page takes its whole look from the ``--np-*`` tokens, so a
skin is only another set of them. An installation picks one for an app with
the environment variable ``NEXPATCH_SKIN`` (apphost sets it from site.toml);
``base.html`` then sets ``data-skin="<skin>"`` on ``<html>`` and loads
``/_brand/skins/<skin>.css`` after tokens.css. Without it the page has the
installation's brand as it is. Apps never name a skin themselves.

Static apps link the same paths and ``nexpatch-app bundle`` inlines them
(tokens included) into one HTML file for an AgenticOS page. Standard library only, except
``templates()`` (Jinja2, the ``web`` extra).
"""

from __future__ import annotations

import base64
import json
import os
import re
import tomllib
from dataclasses import asdict, dataclass
from functools import cache
from html import escape
from pathlib import Path
from typing import TYPE_CHECKING

from nexpatch_app import look

if TYPE_CHECKING:
    from fastapi.templating import Jinja2Templates

DESIGN = "nexpatch/1"
HERE = Path(__file__).resolve().parent
KIT_DIR = HERE / "kit"
KIT_PATH = "/_kit"
BRAND_DIR = HERE / "brand"
BRAND_PATH = "/_brand"
TEMPLATES_DIR = HERE / "templates"

# A skin's name (NEXPATCH_SKIN): lowercase words, at most 40 characters.
SKIN_ENV = "NEXPATCH_SKIN"
_SKIN_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")


def skin() -> str:
    """The skin the installation chose for this app, or "" (the brand as it is).
    A name that is not a skin's is ignored, never put into the page."""
    value = os.environ.get(SKIN_ENV, "").strip()
    return value if _SKIN_RE.match(value) else ""


# Where the shell's links go: apphost sets the installation's in the app's
# environment. Without one the app stands alone (infra plan 061, D445): Home is
# its own start page and there are no docs.
SHELL_DEFAULTS = {
    "home": ("NEXPATCH_HOME_URL", "/"),
    "docs": ("NEXPATCH_DOCS_URL", ""),
    "account": ("NEXPATCH_ACCOUNT_URL", ""),
}


def shell() -> dict[str, str]:
    """The shell's links: Home, Docs and the person's account (empty: not shown)."""
    return {key: os.environ.get(var, default) for key, (var, default) in SHELL_DEFAULTS.items()}


# The top bar's Apps menu (NEXPATCH_APPS; apphost writes it from the
# installation's site.toml): every tool of the installation in home's sections,
# each with the groups that see it (none: everyone signed in). The kit shows a
# person the entries of their groups, so the same menu leads from any app to
# every other one and to home's tools. An entry that is not one is left out.
APPS_ENV = "NEXPATCH_APPS"
# The menu's sections, in home's order, and the word that heads each.
MENU_SECTIONS = {"apps": "apps", "custom": "custom_apps", "admin": "admin"}
MENU_MAX = 60


@dataclass(frozen=True)
class MenuEntry:
    """One tool in the Apps menu; ``name`` is a hosted app's, for "current"."""

    section: str
    title: str
    href: str
    name: str = ""
    groups: tuple[str, ...] = ()
    # On the top bar for everyone until a person picks their own (2026-12-20).
    pinned: bool = False
    # The heading it stands under instead of its section's, and what it is
    # for, which the menu's search reads too (infra plan 064, D481).
    group: str = ""
    description: str = ""


def _menu_text(raw: dict, key: str, limit: int) -> str:
    value = raw.get(key)
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def apps_menu() -> tuple[MenuEntry, ...]:
    """The installation's Apps menu from NEXPATCH_APPS, or () (no menu)."""
    try:
        data = json.loads(os.environ.get(APPS_ENV, "") or "[]")
    except ValueError:
        return ()
    if not isinstance(data, list):
        return ()
    out = []
    for raw in data[:MENU_MAX]:
        if not isinstance(raw, dict):
            continue
        section, title, href = raw.get("section"), raw.get("title"), raw.get("href")
        if section not in MENU_SECTIONS or not isinstance(title, str) or not title.strip():
            continue
        if not isinstance(href, str) or not href.startswith("https://"):
            continue
        name = raw.get("name") if isinstance(raw.get("name"), str) else ""
        groups = raw.get("groups") if isinstance(raw.get("groups"), list) else []
        out.append(
            MenuEntry(
                section,
                title.strip()[:60],
                href,
                name,
                tuple(g for g in groups if isinstance(g, str) and g),
                raw.get("pinned") is True,
                _menu_text(raw, "group", 40),
                _menu_text(raw, "description", 200),
            )
        )
    return tuple(out)


PINS_ENV = "NEXPATCH_PINS_URL"


def pins_url() -> str:
    """Where a person's pinned apps are kept (apphost's /_me/pins, synced per
    person, 2026-12-20), from NEXPATCH_PINS_URL; "" when the installation
    keeps none (the bar shows its own pins, without pin buttons)."""
    value = os.environ.get(PINS_ENV, "").strip()
    return value if value.startswith("https://") else ""


def pins_origin() -> str:
    """The scheme and host of pins_url(), for the pages' CSP; "" without one."""
    url = pins_url()
    if not url:
        return ""
    host = url.split("//", 1)[1].split("/", 1)[0]
    return f"https://{host}"


def menu_for(menu, user) -> list[tuple[str, list[MenuEntry]]]:
    """The person's part of ``menu``: [(word of the section, [entries])], the
    sections in home's order, empty ones left out; nobody signed in: []."""
    if user is None:
        return []
    mine = set(user.groups)
    out = []
    for section, word in MENU_SECTIONS.items():
        entries = [
            e for e in menu if e.section == section and (not e.groups or mine & set(e.groups))
        ]
        if entries:
            out.append((word, entries))
    return out


# The shell's own words (kit/shell-words.toml, plan 045, D309): the only copy.
# infra renders the platform's top bar and footer from the same file of the
# kit release it pins, so an app reads exactly like home, docs and people. A
# language the kit does not know falls back to English. German says "Sie".
LANGUAGE_ENV = "NEXPATCH_LANGUAGE"
SHELL_WORDS_FILE = KIT_DIR / "shell-words.toml"


def _shell_words() -> dict[str, dict[str, str]]:
    with SHELL_WORDS_FILE.open("rb") as f:
        return tomllib.load(f)


WORDS = _shell_words()

# nexpatch/shell.html's shell_version (a test compares them): a change to the
# shell's markup that a page around it must follow. A new one never takes the
# kit's low-risk lane (D314).
SHELL_VERSION = 2
SHELL_TEMPLATE = "nexpatch/shell.html"
# The gate's sign-out on every app host; it ends the Keycloak session too
# (infra stacks/apps, --backend-logout-url).
SIGN_OUT_PATH = "/oauth2/sign_out"
BRAND_NAME_ENV = "NEXPATCH_BRAND_NAME"


def _kit_version() -> str:
    from nexpatch_app import __version__

    return __version__


def language() -> str:
    """The installation's language (site.toml [brand] language, apphost sets it)."""
    value = os.environ.get(LANGUAGE_ENV, "").strip().lower()
    return value if value in WORDS else "en"


def words() -> dict[str, str]:
    return WORDS[language()]


def shell_context(menu: tuple[MenuEntry, ...] | None = None) -> dict[str, object]:
    """The shell's ``shell`` value for an app (nexpatch/shell.html): the
    installation's links, brand, language and words, and the Apps menu with
    every entry's groups (the macro shows a person theirs). Read when a page
    is drawn, so a test that changes the environment sees it."""
    links = shell()
    return {
        "brand": BRAND_PATH,
        "brand_name": os.environ.get(BRAND_NAME_ENV, "").strip()[:60],
        "logo": f"{BRAND_PATH}/logo.svg",
        "logo_dark": f"{BRAND_PATH}/logo-dark.svg",
        "home": links["home"],
        "docs": links["docs"],
        "account": links["account"],
        "sign_out": SIGN_OUT_PATH,
        "guide": f"{BRAND_PATH}/guide.html",
        # The side bar's page icons (plan 051): the kit's Lucide sprite.
        "icons": f"{KIT_PATH}/icons.svg",
        "icon_names": list(look.ICONS),
        "language": language(),
        "words": words(),
        "menu": [asdict(e) for e in (apps_menu() if menu is None else menu)],
        "pins_url": pins_url(),
        "languages": [],
    }


class _Kit(dict):
    """The page's ``kit``. Its language and the shell's words are read on every
    page, as ``say`` reads its words, so ``<html lang>``, the top bar and the
    app's words always speak the same language, also in a test that changes
    ``NEXPATCH_LANGUAGE`` after the app was imported. So is ``look``, the
    artwork and density of plan 051 (``nexpatch_app.look``)."""

    _LIVE = {"language": language, "words": words}

    def __getitem__(self, key):
        if key == "look":
            return look.current(super().get("app_density", ""))
        live = self._LIVE.get(key)
        return live() if live else super().__getitem__(key)


@dataclass(frozen=True)
class NavItem:
    """One link of an app's own navigation (the side bar of base.html).

    ``key`` marks it as the page's (``nav_current``); ``children`` are the
    page's parts (``/brand#logos``); ``list_id`` gives the children's ``<ul>``
    an id and ``data`` adds ``data-*`` attributes to a child's link, for an
    app's script (Studio's guide follows its chapters with them)."""

    label: str
    href: str
    key: str = ""
    children: tuple[NavItem, ...] = ()
    list_id: str = ""
    data: tuple[tuple[str, str], ...] = ()
    external: bool = False


@dataclass(frozen=True)
class NavGroup:
    """A group of the side bar; an empty label is a group without a heading."""

    label: str
    items: tuple[NavItem, ...]


def _may(user, role: str) -> bool:
    from nexpatch_app import platform

    return platform.may(user, role)


def _role_info(role: str):
    from nexpatch_app import platform

    return platform.role_info(role)


def _may_act_on_jobs(user) -> bool:
    """For nexpatch/job.html: whether to draw Cancel, Start again and Dismiss."""
    from nexpatch_app import roles

    return bool(user) and roles.person_may(user, roles.JOB_ACTIONS)


def templates(directory: Path | str, app_words=None) -> Jinja2Templates:
    """Jinja2 templates from the app's ``directory``, with the kit's
    ``nexpatch/base.html`` and parts (``nexpatch/ui.html``) next to them.
    Autoescape is on, as always. ``app_words`` (``{"de": {...}, "en": {...}}``)
    are the app's own; every page gets ``say``, ``say_json``, ``|when`` and
    ``|day`` (``nexpatch_app.pages``)."""
    from fastapi.templating import Jinja2Templates
    from jinja2 import ChoiceLoader, FileSystemLoader

    from nexpatch_app import pages

    result = Jinja2Templates(directory=directory)
    result.env.loader = ChoiceLoader(
        [FileSystemLoader(str(directory)), FileSystemLoader(str(TEMPLATES_DIR))]
    )
    result.env.globals["kit"] = _Kit(
        path=KIT_PATH,
        brand=BRAND_PATH,
        design=DESIGN,
        shell=shell(),
        skin=skin(),
        shell_version=SHELL_VERSION,
        # The kit's CSS and scripts carry its version in their address
        # ("?v=1.26.1"): a new kit is never shown with a browser's old copy.
        v=f"?v={_kit_version()}",
        icons=look.ICONS,
        app_density=look.app_density(),
    )
    menu = apps_menu()
    # apps_menu(user): the person's part of the menu (base.html before plan 045).
    result.env.globals["apps_menu"] = lambda user: menu_for(menu, user)
    # may(user, "approver") (plan 059): show a button only to those who may.
    result.env.globals["may"] = _may
    result.env.globals["role_info"] = _role_info
    result.env.globals["may_act_on_jobs"] = _may_act_on_jobs
    pages.install(result, app_words)
    # The frame (plan 045): shell_context(), shell_page() and page_title() for
    # base.html, the side bar from app.toml's [[pages]].
    from nexpatch_app import frame, panel

    frame.install(result, menu)
    # The agent panel (plan 051): agent_panel_data() and agent_kit() for
    # nexpatch/agent.html.
    panel.install(result, app_words)
    return result


# --- static pages: one file ---------------------------------------------------

_DIRS = {"_kit": KIT_DIR, "_brand": BRAND_DIR}
_LINK_RE = re.compile(r'<link\s+rel="stylesheet"\s+href="/(_kit|_brand)/([a-z-]+\.css)"\s*/?>')
_SCRIPT_RE = re.compile(r'<script\s+src="/(_kit|_brand)/([a-z-]+\.js)"\s*>\s*</script>')
_SVG_RE = re.compile(r'src="/(_kit|_brand)/([a-z-]+\.svg)"')
_FONT_FACE_RE = re.compile(r"@font-face\s*\{[^}]*\}\s*")


# --- the fallback brand's marks (infra plan 061, D445) --------------------------
#
# Without an installation's brand kit an app shows no company's logo: its own
# title stands there as text, and its icon is the title's first letter. Both
# are drawn in the fallback tokens' colours, so there is no value here (D213).

MARKS = ("logo.svg", "logo-dark.svg", "icon.svg")
_TITLE_MAX = 28
# A letter's width in ems, on the safe side for the system fonts: an image
# cannot measure its text, and a name cut off is worse than some space after it.
_WIDE, _NARROW, _LETTER = 0.98, 0.36, 0.64


@cache
def _fallback_colours() -> dict[str, tuple[str, str]]:
    """{token: (light, dark)} of the fallback tokens the marks use."""
    css = (BRAND_DIR / "tokens.css").read_text(encoding="utf-8")
    out = {}
    for token in ("fg", "accent", "page"):
        found = re.findall(rf"--np-{token}: ([^;]+);", css)
        out[token] = (found[0], found[1])
    return out


def _text_width(text: str) -> float:
    return sum(
        _WIDE
        if c in "MWmw@%" or ord(c) > 0x2E7F
        else _NARROW
        if c in "iIjl.,:;'|!ftr "
        else _LETTER
        for c in text
    )


def fallback_mark(name: str, title: str) -> str:
    """``logo.svg``, ``logo-dark.svg`` or ``icon.svg`` for an app without a
    brand kit: its ``title`` as text, its first letter as the icon."""
    if name not in MARKS:
        raise FileNotFoundError(f"the fallback brand has no {name}")
    title = " ".join(title.split()) or "App"
    colours = _fallback_colours()
    font = "font-family=\"system-ui, -apple-system, 'Helvetica Neue', Arial, sans-serif\""
    if name == "icon.svg":
        letter = escape(next((c for c in title if c.isalnum()), "A").upper())
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 40 40">'
            f'<rect width="40" height="40" rx="8" fill="{colours["accent"][0]}"/>'
            f'<text x="20" y="28" text-anchor="middle" {font} font-size="23" font-weight="600"'
            f' fill="{colours["page"][0]}">{letter}</text></svg>\n'
        )
    if len(title) > _TITLE_MAX:
        title = title[: _TITLE_MAX - 1].rstrip() + "…"
    size = 20
    width = round(_text_width(title) * size) + 4
    fill = colours["fg"][1 if name == "logo-dark.svg" else 0]
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="40"'
        f' viewBox="0 0 {width} 40"><text x="0" y="27" {font} font-size="{size}"'
        f' font-weight="600" fill="{fill}">{escape(title)}</text></svg>\n'
    )


# --- static pages: the files put into the page -----------------------------------

# A folder with the installation's brand kit (tokens.css, logo.svg, ...) for
# ``bundle``, where no edge serves /_brand/: the agents' sandbox sets it.
BRAND_DIR_ENV = "NEXPATCH_BRAND_DIR"


def kit_file(name: str, folder: str = "_kit", *, brand: Path | None = None, title: str = "") -> str:
    """A text file of the kit (``_kit``: ``app.css``, ``send.js``, ...) or of the
    brand (``_brand``: ``tokens.css``, the logos): the folder ``brand``'s, else
    the neutral fallback, whose logos are drawn from ``title``."""
    if folder == "_brand" and brand is None and name in MARKS:
        return fallback_mark(name, title)
    base = brand.resolve() if folder == "_brand" and brand is not None else _DIRS[folder]
    path = (base / name).resolve()
    if path.parent != base or not path.is_file():
        raise FileNotFoundError(f"no file /{folder}/{name} in {base}")
    return path.read_text(encoding="utf-8")


def bundle(html: str, *, title: str = "", brand: Path | None = None) -> str:
    """The page with the kit's stylesheets and scripts inlined, for a host that
    serves one HTML file and nothing else (an AgenticOS page: sandboxed, no
    outside CSS). ``<link rel="stylesheet" href="/_brand/tokens.css">`` and
    ``/_kit/x.css`` become ``<style>`` (the generated tokens are inlined at
    build time), ``<script src="/_kit/x.js">`` becomes ``<script>``,
    ``src="/_brand/x.svg"`` a ``data:`` URL; the font is left out (the page
    falls back to the system font). The brand's files come from the folder
    ``brand`` (an installation's brand kit); without it the page is neutral,
    with ``title`` for the logo (infra plan 061, D445)."""

    def text(match: re.Match) -> str:
        return kit_file(match.group(2), match.group(1), brand=brand, title=title)

    def style(match: re.Match) -> str:
        css = _FONT_FACE_RE.sub("", text(match))
        return f"<style>\n{css}</style>"

    def script(match: re.Match) -> str:
        return f"<script>\n{text(match)}</script>"

    def svg(match: re.Match) -> str:
        data = base64.b64encode(text(match).encode()).decode()
        return f'src="data:image/svg+xml;base64,{data}"'

    return _SVG_RE.sub(svg, _SCRIPT_RE.sub(script, _LINK_RE.sub(style, html)))


# --- the style rules every app agrees to (nexpatch-app check) -------------------
#
# An app's app.toml names its style kit (design = "nexpatch/1"); by that it
# agrees to take its whole look from the kit and the installation's brand, so
# a brand or a skin changes every app at once. check holds it to that:
#
# - container apps: every page in app/templates/ extends the kit's
#   nexpatch/base.html (directly or through another of the app's pages), no
#   page is a document of its own (<html>) or has a top bar of its own
#   (<header>): the shell is the platform's, the app's navigation is app_nav;
# - the app's own CSS (every .css in the repository but dependencies, builds
#   and tests: app/static/, frontend/src/, web/, ...) and a static app's <style>:
#   no colour value, no font family by name, no @font-face, nothing imported
#   from elsewhere, corners only var(--np-radius) (or 0, 50%);
# - static apps link /_brand/tokens.css and /_kit/app.css.
#
# Contract 3 refuses an app that breaks them; contracts 1 and 2 only warn,
# until the app moves to contract 3 (CONTRACT.md, "The style kit").

COLOUR_RE = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\b(rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(|"
    r":\s*(white|black|red|blue|green|orange|gray|grey|yellow|purple|pink)\b",
    re.I,
)
_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_FONT_FAMILY_RE = re.compile(r"font-family\s*:\s*([^;}]+)", re.I)
_FONT_SHORTHAND_RE = re.compile(r"(?<![-\w])font\s*:\s*([^;}]+)", re.I)
_RADIUS_RE = re.compile(r"border(?:-[a-z]+)*-radius\s*:\s*([^;}]+)", re.I)
_IMPORT_RE = re.compile(r"@import\b|url\(\s*['\"]?\s*(https?:)?//", re.I)
_EXTENDS_RE = re.compile(r"""\{%-?\s*extends\s+["']([^"']+)["']""")
_STYLE_BLOCK_RE = re.compile(r"<style[^>]*>(.*?)</style>", re.I | re.S)
_FONT_OK = re.compile(r"^(var\(--np-font[a-z-]*\b.*\)|inherit|initial|unset)$")
# Corners by size (D401): the brand's three radii (a sheet's or a control's
# may fall back to radius), the kit's names for them, or a circle.
_RADIUS_OK = re.compile(
    r"^((var\(--(?:np-radius(?:-surface|-control)?|kit-(?:surface|control))"
    r"(?:,\s*var\(--np-radius\))?\)|0|0px|50%|inherit)\s*)+$"
)
# The kit's agent window (kit/agent.css, plan 057) draws AgenticOS's corners
# (Tailwind's md, lg, xl, 2xl, full) from its own --kit-ao-r-* measures; only
# the kit's own file may.
_RADIUS_AGENT_OK = re.compile(r"^((var\(--kit-ao-r-(?:md|lg|xl|2xl|full)\)|0|50%)\s*)+$")
BASE_TEMPLATE = "nexpatch/base.html"
# Not the app's own CSS: dependencies, builds, caches and the tests' samples.
SKIP_DIRS = {
    "node_modules",
    ".venv",
    "venv",
    ".git",
    ".next",
    "dist",
    "build",
    "out",
    "ui",
    "tests",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
}


def css_problems(css: str, where: str, *, agent_window: bool = False) -> list[str]:
    """What breaks the style rules in one piece of an app's CSS.
    ``agent_window``: the kit's own kit/agent.css, which may use AgenticOS's
    corners (``--kit-ao-r-*``)."""
    text = _COMMENT_RE.sub("", css)
    problems = []
    found = COLOUR_RE.search(text)
    if found:
        problems.append(
            f"{where}: colour value {found.group(0)!r}: use the brand's tokens (var(--np-*))"
        )
    for value in _FONT_FAMILY_RE.findall(text):
        if not _FONT_OK.match(value.strip()):
            problems.append(
                f"{where}: font-family {value.strip()!r}: use var(--np-font), "
                "var(--np-font-heading) or var(--np-font-mono)"
            )
    for value in _FONT_SHORTHAND_RE.findall(text):
        if "var(--np-font" not in value and value.strip() not in ("inherit", "initial", "unset"):
            problems.append(f"{where}: font {value.strip()!r} names a font: use var(--np-font*)")
    if "@font-face" in text:
        problems.append(f"{where}: @font-face: the fonts come from /_brand/fonts.css")
    if _IMPORT_RE.search(text):
        problems.append(f"{where}: imports from elsewhere: only the app's own files")
    for value in _RADIUS_RE.findall(text):
        if not _RADIUS_OK.match(value.strip()) and not (
            agent_window and _RADIUS_AGENT_OK.match(value.strip())
        ):
            problems.append(
                f"{where}: corner {value.strip()!r}: use var(--np-radius-surface) (sheets,"
                " pictures), var(--np-radius-control) (buttons, fields) or var(--np-radius)"
            )
    return problems


def _kit_pages() -> dict[str, str]:
    """The kit's own templates by name, as an app's pages extend them."""
    return {
        p.relative_to(TEMPLATES_DIR).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(TEMPLATES_DIR.rglob("*.html"))
    }


_JINJA_COMMENT_RE = re.compile(r"\{#.*?#\}", re.S)


def _extends_base(name: str, pages: dict[str, str], seen: set[str]) -> bool:
    # Not in a comment: the kit's job page shows how to extend it in its own.
    found = _EXTENDS_RE.search(_JINJA_COMMENT_RE.sub("", pages.get(name, "")))
    if not found:
        return False
    parent = found.group(1)
    if parent == BASE_TEMPLATE:
        return True
    if parent in seen or parent not in pages:
        return False
    return _extends_base(parent, pages, seen | {parent})


def style_problems(folder: Path, kind: str) -> list[str]:
    """Where an app does not take its look from the kit (``nexpatch-app check``)."""
    problems: list[str] = []
    css_files = [
        p for p in sorted(folder.rglob("*.css")) if not SKIP_DIRS & set(p.relative_to(folder).parts)
    ]
    for path in css_files:
        rel = path.relative_to(folder).as_posix()
        problems += css_problems(path.read_text(encoding="utf-8", errors="replace"), rel)
    if kind == "container":
        root = folder / "app" / "templates"
        pages = (
            {
                p.relative_to(root).as_posix(): p.read_text(encoding="utf-8", errors="replace")
                for p in sorted(root.rglob("*.html"))
            }
            if root.is_dir()
            else {}
        )
        # A parent is looked up as Jinja's loader does: the app's pages first,
        # then the kit's (nexpatch/job.html, nexpatch/error.html, ...).
        lookup = {**_kit_pages(), **pages}
        for name, text in pages.items():
            if re.search(r"<header\b", text, re.I):
                problems.append(
                    f"app/templates/{name}: a top bar of its own (<header>): the shell's is "
                    "the only one; the app's own navigation is app_nav (design.NavGroup)"
                )
            if re.search(r"<html\b", text, re.I):
                problems.append(
                    f"app/templates/{name}: a page of its own (<html>): "
                    f'{{% extends "{BASE_TEMPLATE}" %}} instead'
                )
            elif _EXTENDS_RE.search(text) and not _extends_base(name, lookup, {name}):
                problems.append(
                    f"app/templates/{name}: does not extend {BASE_TEMPLATE} "
                    "(directly or through another page)"
                )
            for i, block in enumerate(_STYLE_BLOCK_RE.findall(text)):
                problems += css_problems(block, f"app/templates/{name} <style> {i + 1}")
    else:
        page = folder / "index.html"
        if page.is_file():
            html = page.read_text(encoding="utf-8", errors="replace")
            for must in ("/_brand/tokens.css", "/_kit/app.css"):
                if f'href="{must}"' not in html:
                    problems.append(f'index.html does not link {must} (<link rel="stylesheet">)')
            for i, block in enumerate(_STYLE_BLOCK_RE.findall(html)):
                problems += css_problems(block, f"index.html <style> {i + 1}")
    return problems
