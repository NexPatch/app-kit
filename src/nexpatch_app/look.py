"""The look of an app's pages (NexPatch/infra plan 051, D365, D367).

The style guide's parts are kit parts (``nexpatch/look.html``, ``/_kit/look.css``):
a picture band from the installation's artwork, Lucide icons in the guide's
square tile, the hex motif, agent-state accents and media-first cards. The
app **declares** in app.toml which artwork fits its pages and how dense its
tables are; the **installation** decides what that artwork is; the kit draws.

    # app.toml (contract 3, container apps, optional)
    [look]
    artwork = "bioai-flock"    # a key of the installation's [[brand.artwork]]
    density = "comfortable"    # or "compact" for tables of many rows

apphost reads the image's label ``ai.nexpatch.app.look`` (``artwork=bioai-flock``),
looks the key up in the installation's ``[[brand.artwork]]`` and gives the app
what it found as ``NEXPATCH_LOOK``, one line of JSON::

    {"artwork": {"src": "/_brand/artwork/bioai-flock.webp",
                 "alt": "Silhouetted birds on pixelated branches",
                 "credit": "Georgina Leeuwendal / Better Images of AI / ... / CC BY 4.0"},
     "density": "comfortable"}

``artwork`` is left out (or null) when the app names none or the installation
has no such key: the band then falls back to the glow. ``density`` is the
app's ``[look] density``; without it, app.toml's is used, then
``comfortable``. A value that breaks the shape is ignored, never put into the
page. Pages read it as ``kit.look`` (``current()``), on every page, so a test
that changes the environment sees it.

Standard library only: ``config`` may use ``ICONS``.
"""

from __future__ import annotations

import functools
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

LOOK_ENV = "NEXPATCH_LOOK"
DENSITIES = ("comfortable", "compact")
DEFAULT_DENSITY = DENSITIES[0]
# The artwork apphost serves from the installation's brand kit (/_brand/artwork/).
ARTWORK_SRC_RE = re.compile(
    r"^/_brand/artwork/[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.(webp|avif|jpe?g|png)$"
)
ALT_MAX = 300
CREDIT_MAX = 300

# The icons the kit draws: Lucide line icons (ISC, kit/icons-lucide-LICENSE.txt),
# one sprite at /_kit/icons.svg. scripts/gen_icons.py writes the sprite from
# exactly these names; add a name here and run it to offer another icon.
ICONS = (
    # places and pages
    "house",
    "layout-dashboard",
    "layout-template",
    "layout-grid",
    "library",
    "images",
    "image",
    "film",
    "video",
    "clapperboard",
    "palette",
    "book-open",
    "file-text",
    "folder",
    "inbox",
    "list-checks",
    "list",
    "table",
    "calendar",
    "calendar-days",
    "newspaper",
    "sun",
    "users",
    "user",
    "building-2",
    "briefcase",
    "receipt",
    "chart-column",
    "trending-up",
    "package",
    "globe",
    "music",
    "mic",
    "mail",
    "bell",
    "settings",
    # agents and work
    "hexagon",
    "sparkles",
    "wand-sparkles",
    "message-square",
    "message-circle",
    "send",
    "shield-check",
    "clipboard-check",
    "hand",
    "loader-circle",
    "clock",
    "circle-check",
    "circle-alert",
    # actions
    "search",
    "plus",
    "square-pen",
    "pencil",
    "check",
    "x",
    "trash-2",
    "upload",
    "download",
    "play",
    "pause",
    "refresh-cw",
    "arrow-right",
    "external-link",
    "link",
    "tag",
    "eye",
    "lock",
)
ICON_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
SPRITE = Path(__file__).resolve().parent / "kit" / "icons.svg"


@dataclass(frozen=True)
class Artwork:
    """The picture of the app's band: its path, its alt text and its credit
    line (D242: a picture is always shown with its credit)."""

    src: str
    alt: str
    credit: str


def _text(value: object, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    return value if 0 < len(value) <= limit else None


def artwork(raw: object) -> Artwork | None:
    """``NEXPATCH_LOOK``'s ``artwork``, checked; None when it breaks the shape."""
    if not isinstance(raw, dict):
        return None
    src, alt, credit = (
        raw.get("src"),
        _text(raw.get("alt"), ALT_MAX),
        _text(raw.get("credit"), CREDIT_MAX),
    )
    if not isinstance(src, str) or not ARTWORK_SRC_RE.match(src) or alt is None or credit is None:
        return None
    return Artwork(src, alt, credit)


def app_density() -> str:
    """app.toml's ``[look] density``, else "" (no app.toml: a test, a tool).
    ``design.templates()`` reads it once, as the frame reads the pages."""
    from nexpatch_app import config as appconfig

    try:
        cfg = appconfig.load()
    except (OSError, ValueError):
        return ""
    return cfg.look.density if cfg.look else ""


@functools.lru_cache(maxsize=8)
def _parse(value: str, app_density: str) -> dict[str, object]:
    try:
        data = json.loads(value) if value.strip() else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    density = data.get("density")
    if density not in DENSITIES:
        density = app_density if app_density in DENSITIES else DEFAULT_DENSITY
    art = artwork(data.get("artwork"))
    return {
        "artwork": None if art is None else {"src": art.src, "alt": art.alt, "credit": art.credit},
        "density": density,
    }


def current(app_density: str = "") -> dict[str, object]:
    """The page's look: ``{"artwork": {src, alt, credit} or None, "density": ...}``,
    from ``NEXPATCH_LOOK``, else ``app_density`` (app.toml's), else
    comfortable. base.html and look.html read it as ``kit.look``."""
    return _parse(os.environ.get(LOOK_ENV, ""), app_density)


def sprite_names(text: str | None = None) -> tuple[str, ...]:
    """The symbols in the kit's sprite (``/_kit/icons.svg``), in its order."""
    text = SPRITE.read_text(encoding="utf-8") if text is None else text
    return tuple(re.findall(r'<symbol id="([a-z0-9-]+)"', text))
