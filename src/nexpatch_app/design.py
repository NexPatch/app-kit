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
| ``/_brand/`` | ``tokens.css`` | the ``--np-*`` colours, light and dark. apphost serves the installation's here; the app's own copy is the fallback, **generated** from NexPatch's site.toml ``[brand]`` (``scripts/gen_tokens.py``) |
| ``/_brand/`` | ``logo.svg``, ``logo-dark.svg``, ``icon.svg`` | the brand's marks, same rule |
| ``/_kit/`` | ``shell.css`` | the top bar and footer every NexPatch tool shares (D133) |
| ``/_kit/`` | ``app.css`` | the page: type, cards, forms, buttons, lists, only ``var(--np-*)`` |
| ``/_kit/`` | ``inter.woff2`` | Inter (SIL OFL, ``inter-OFL.txt``) |
| ``/_kit/`` | ``send.js`` | the send button of static apps (``nexpatch_app.send``) |

Static apps link the same paths and ``nexpatch-app bundle`` inlines them
(tokens included) into one HTML file for an AgenticOS page. Standard library only, except
``templates()`` (Jinja2, the ``web`` extra).
"""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastapi.templating import Jinja2Templates

DESIGN = "nexpatch/1"
HERE = Path(__file__).resolve().parent
KIT_DIR = HERE / "kit"
KIT_PATH = "/_kit"
BRAND_DIR = HERE / "brand"
BRAND_PATH = "/_brand"
TEMPLATES_DIR = HERE / "templates"

# Where the shell's links go; an installation sets its own in the app's environment.
SHELL_DEFAULTS = {
    "home": ("NEXPATCH_HOME_URL", "https://home.nexpatch.ai/"),
    "docs": ("NEXPATCH_DOCS_URL", "https://docs.nexpatch.ai/"),
    "account": ("NEXPATCH_ACCOUNT_URL", ""),
}


def shell() -> dict[str, str]:
    """The shell's links: Home, Docs and the person's account (empty: not shown)."""
    return {key: os.environ.get(var, default) for key, (var, default) in SHELL_DEFAULTS.items()}


def templates(directory: Path | str) -> Jinja2Templates:
    """Jinja2 templates from the app's ``directory``, with the kit's
    ``nexpatch/base.html`` next to them. Autoescape is on, as always."""
    from fastapi.templating import Jinja2Templates
    from jinja2 import ChoiceLoader, FileSystemLoader

    result = Jinja2Templates(directory=directory)
    result.env.loader = ChoiceLoader(
        [FileSystemLoader(str(directory)), FileSystemLoader(str(TEMPLATES_DIR))]
    )
    result.env.globals["kit"] = {
        "path": KIT_PATH,
        "brand": BRAND_PATH,
        "design": DESIGN,
        "shell": shell(),
    }
    return result


# --- static pages: one file ---------------------------------------------------

_DIRS = {"_kit": KIT_DIR, "_brand": BRAND_DIR}
_LINK_RE = re.compile(r'<link\s+rel="stylesheet"\s+href="/(_kit|_brand)/([a-z-]+\.css)"\s*/?>')
_SCRIPT_RE = re.compile(r'<script\s+src="/(_kit|_brand)/([a-z-]+\.js)"\s*>\s*</script>')
_SVG_RE = re.compile(r'src="/(_kit|_brand)/([a-z-]+\.svg)"')
_FONT_FACE_RE = re.compile(r"@font-face\s*\{[^}]*\}\s*")


def kit_file(name: str, folder: str = "_kit") -> str:
    """A text file of the kit (``_kit``: ``app.css``, ``send.js``, ...) or of the
    fallback brand (``_brand``: ``tokens.css``, the logos)."""
    base = _DIRS[folder]
    path = (base / name).resolve()
    if path.parent != base or not path.is_file():
        raise FileNotFoundError(f"the kit has no file /{folder}/{name}")
    return path.read_text(encoding="utf-8")


def bundle(html: str) -> str:
    """The page with the kit's stylesheets and scripts inlined, for a host that
    serves one HTML file and nothing else (an AgenticOS page: sandboxed, no
    outside CSS). ``<link rel="stylesheet" href="/_brand/tokens.css">`` and
    ``/_kit/x.css`` become ``<style>`` (the generated tokens are inlined at
    build time), ``<script src="/_kit/x.js">`` becomes ``<script>``,
    ``src="/_brand/x.svg"`` a ``data:`` URL; the font is left out (the page
    falls back to the system font)."""

    def style(match: re.Match) -> str:
        css = _FONT_FACE_RE.sub("", kit_file(match.group(2), match.group(1)))
        return f"<style>\n{css}</style>"

    def script(match: re.Match) -> str:
        return f"<script>\n{kit_file(match.group(2), match.group(1))}</script>"

    def svg(match: re.Match) -> str:
        data = base64.b64encode(kit_file(match.group(2), match.group(1)).encode()).decode()
        return f'src="data:image/svg+xml;base64,{data}"'

    return _SVG_RE.sub(svg, _SCRIPT_RE.sub(script, _LINK_RE.sub(style, html)))
