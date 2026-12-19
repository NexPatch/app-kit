"""The UX rules ``nexpatch-app check`` can see (``contract/UX.md``, infra plan
042, D287): a static read of an app's templates, CSS, front-end sources,
words and routes. No app code is imported or run.

Every finding names its rule (``F4``, ``L1``, ...). There are two kinds:

- **firm**: an error for a contract-3 app from 2027-02-01 (step 9 of plan
  042, a kit release after the canary shows every app green); a warning
  until then;
- **advice**: always a warning; a heuristic a person judges.

``ux_findings(folder, kind)`` returns them; ``cli.check`` reports them.
HTTP errors need no rule here: ``platform.setup`` answers a browser with a
page in its language (``PageError`` names the text).
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from nexpatch_app.design import SKIP_DIRS

FIRM_FROM = "2027-02-01"


@dataclass(frozen=True)
class Finding:
    rule: str
    where: str
    text: str
    firm: bool

    def __str__(self) -> str:
        return f"{self.where}: {self.rule} {self.text}"


# --- CSS -------------------------------------------------------------------------

# Every CSS colour keyword and system colour: an app names none (D213, rule N3).
# transparent, currentColor and inherit stay allowed.
_NAMED = (
    "aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue "
    "blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk "
    "crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki "
    "darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen "
    "darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue "
    "dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite "
    "gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki "
    "lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan "
    "lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen "
    "lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen "
    "magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen "
    "mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream "
    "mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid "
    "palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum "
    "powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown "
    "seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen "
    "steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow "
    "yellowgreen accentcolor accentcolortext activetext buttonborder buttonface buttontext "
    "canvas canvastext field fieldtext graytext highlight highlighttext linktext mark "
    "marktext selecteditem selecteditemtext visitedtext"
).split()
_COLOUR_WORD = re.compile(r"(?<![-\w])(" + "|".join(_NAMED) + r")(?![-\w])", re.I)
_DECL = re.compile(r"([a-z-]+)\s*:\s*([^;{}]+)", re.I)
# Properties whose values are names, not colours (an animation called "red" is fine).
_NAME_PROPS = {
    "animation",
    "animation-name",
    "font-family",
    "grid-area",
    "grid-template-areas",
    "content",
    "counter-reset",
    "view-transition-name",
}
_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_SHADOW = re.compile(r"(?<![-\w])(box-shadow|text-shadow)\s*:\s*([^;}]+)", re.I)
_MOTION = re.compile(r"@keyframes\b|(?<![-\w])animation(-name)?\s*:", re.I)


def css_findings(css: str, where: str) -> list[Finding]:
    """What one piece of an app's CSS does against the UX rules."""
    text = _COMMENT.sub("", css)
    out = []
    for prop, value in _DECL.findall(text):
        name = prop.lower()
        # Names, custom properties, and masks (black and white are alpha there).
        if name in _NAME_PROPS or name.startswith("--") or "mask" in name:
            continue
        found = _COLOUR_WORD.search(value)
        if found:
            out.append(
                Finding(
                    "N3",
                    where,
                    f"colour name {found.group(1)!r} in {prop}: use the brand's tokens"
                    " (var(--np-*)); only transparent and currentColor",
                    True,
                )
            )
            break
    for prop, value in _SHADOW.findall(text):
        # The kit's sheet is the one depth an app may give (D400); no own shadow.
        if value.strip().lower() not in ("none", "var(--kit-sheet)"):
            out.append(
                Finding(
                    "N3",
                    where,
                    f"{prop}: depth is the kit's sheet (var(--kit-sheet)), never a shadow of its own",
                    True,
                )
            )
            break
    if _MOTION.search(text) and "prefers-reduced-motion" not in text:
        out.append(
            Finding(
                "L6",
                where,
                "motion without a prefers-reduced-motion rule in the same file",
                True,
            )
        )
    return out


# --- templates -------------------------------------------------------------------

_STYLE_ATTR = re.compile(r"<[a-z][^>]*\sstyle\s*=", re.I)
_SCRIPT = re.compile(r"<script\b([^>]*)>", re.I)
_REMOTE = re.compile(r"<(script|link|img|iframe)\b[^>]*\s(src|href)\s*=\s*[\"']?(https?:)?//", re.I)
_IMG = re.compile(r"<img\b[^>]*>", re.I)
_STRFTIME = re.compile(r"\.strftime\(")
# job.state, step.state; not say.state (the word "State").
_RAW_STATE = re.compile(r"\{\{\s*(?!say\.)[\w.]+\.state\s*\}\}")
_FORM_POST = re.compile(r"<form\b[^>]*method\s*=\s*[\"']?post[^>]*>", re.I)
_BUTTON = re.compile(r"<button\b[^>]*>", re.I)
_LINK_BUTTON = re.compile(r"<a\b[^>]*class\s*=\s*[\"'][^\"']*\bbutton\b[^\"']*[\"'][^>]*>", re.I)
_LANG_BLOCK = re.compile(r"\{%-?\s*block\s+lang\s*-?%\}")
_REFRESH = re.compile(r"http-equiv\s*=\s*[\"']refresh[\"'][^>]*content\s*=\s*[\"'](\d+)", re.I)
_FIELD = re.compile(r"<(input|select|textarea)\b([^>]*)>", re.I)
_FORM_BLOCK = re.compile(r"<form\b.*?</form>", re.I | re.S)
_JINJA = re.compile(r"\{#.*?#\}|\{%.*?%\}|\{\{.*?\}\}", re.S)
# Blocks of base.html that hold class names, not words.
_CLASS_BLOCKS = re.compile(r"\{%-?\s*block\s+main_(more|class)\s*-?%\}.*?\{%-?\s*endblock", re.S)
_TAG = re.compile(r"<[^>]*>", re.S)
_HTML_BLOCKS = re.compile(r"<(script|style)\b.*?</\1>", re.I | re.S)
_WORD = re.compile(r"[A-Za-zÄÖÜäöüß]{3,}")
_ENTITY = re.compile(r"&#?\w+;")
# Fields that are not a person's input.
_NOT_A_FIELD = re.compile(r"type\s*=\s*[\"']?(hidden|submit|button)", re.I)
MAX_FIELDS = 5


def template_findings(text: str, where: str) -> list[Finding]:
    """What one page template does against the UX rules."""
    out = []
    if _STYLE_ATTR.search(text):
        out.append(Finding("N3", where, 'style="…": the page allows only its CSS files', True))
    for attrs in _SCRIPT.findall(text):
        if "src=" not in attrs and "application/json" not in attrs:
            out.append(
                Finding("N3", where, "inline <script>: the page runs only its own files", True)
            )
            break
    remote = _REMOTE.search(text)
    if remote:
        out.append(Finding("N3", where, f"<{remote.group(1)}> from elsewhere: no app loads", True))
    for img in _IMG.findall(text):
        if not re.search(r"\salt\s*=", img, re.I):
            out.append(Finding("N7", where, "<img> without alt", True))
            break
    if _STRFTIME.search(text):
        out.append(Finding("N8", where, "strftime in a page: use |when or |day", True))
    raw = _RAW_STATE.search(text)
    if raw:
        out.append(
            Finding(
                "F3",
                where,
                f"{raw.group(0)} prints a state code: use state_badge (nexpatch/ui.html)",
                True,
            )
        )
    for form in _FORM_POST.findall(text):
        if "data-np-busy" not in form:
            out.append(
                Finding("F1", where, "a POST form without data-np-busy (no instant feedback)", True)
            )
            break
    if _LANG_BLOCK.search(text):
        out.append(
            Finding("N4", where, "{% block lang %}: the language is the installation's", False)
        )
    refresh = _REFRESH.search(text)
    if refresh and int(refresh.group(1)) < 5:
        out.append(Finding("F3", where, "a page that reloads more often than every 5 s", False))
    accents = sum(1 for b in _BUTTON.findall(text) if "secondary" not in b) + sum(
        1 for a in _LINK_BUTTON.findall(text) if "secondary" not in a
    )
    if accents > 1:
        out.append(
            Finding(
                "L1",
                where,
                f"{accents} accent buttons in one page: one per view (fine if each shows in"
                " another state); the rest .secondary or links",
                False,
            )
        )
    for form in _FORM_BLOCK.findall(text):
        fields = [f for f in _FIELD.findall(form) if not _NOT_A_FIELD.search(f[1])]
        if len(fields) > MAX_FIELDS:
            out.append(
                Finding(
                    "L7",
                    where,
                    f"a form with {len(fields)} fields: at most {MAX_FIELDS} per step",
                    False,
                )
            )
            break
    visible = _TAG.sub(" ", _JINJA.sub(" ", _HTML_BLOCKS.sub(" ", _CLASS_BLOCKS.sub(" ", text))))
    literal = _WORD.findall(_ENTITY.sub(" ", visible))
    if literal:
        sample = " ".join(literal[:4])
        out.append(
            Finding(
                "N4",
                where,
                f"{len(literal)} words written into the page ({sample} …): words come from say",
                False,
            )
        )
    return out


# --- front-end sources -----------------------------------------------------------

_JSX_SHELL = re.compile(r"<(header|html)\b", re.I)


def frontend_findings(text: str, where: str) -> list[Finding]:
    """A React or other front end still shows the platform's shell (rule N3, L5)."""
    found = _JSX_SHELL.search(text)
    if found and "/_kit/shell.css" not in text:
        return [
            Finding(
                "L5",
                where,
                f"<{found.group(1)}> of its own: the shell (/_kit/shell.css, the kit's top bar)"
                " is the only one",
                True,
            )
        ]
    return []


# --- words and routes ------------------------------------------------------------

_DU = re.compile(r"\b(du|dich|dir|dein|deine|deinen|deinem|deiner|deines)\b", re.I)


def words_findings(source: str, where: str) -> list[Finding]:
    """An app's ``WORDS = {"de": {...}, "en": {...}}``, read without running it."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    for node in tree.body:
        target = node.targets[0] if isinstance(node, ast.Assign) else getattr(node, "target", None)
        if not (isinstance(target, ast.Name) and target.id == "WORDS" and node.value):
            continue
        try:
            words = ast.literal_eval(node.value)
        except ValueError:
            return []
        if not isinstance(words, dict):
            return []
        out = []
        de, en = words.get("de") or {}, words.get("en") or {}
        # Both empty is fine: an app whose words are all the kit's (a briefing app).
        if "de" not in words or "en" not in words or bool(de) != bool(en):
            out.append(Finding("N4", where, "WORDS needs both de and en", True))
        elif set(de) != set(en):
            missing = sorted(set(de) ^ set(en))[:5]
            out.append(
                Finding("N4", where, f"de and en have different keys ({', '.join(missing)})", True)
            )
        du = sorted(k for k, v in de.items() if isinstance(v, str) and _DU.search(v))
        if du:
            out.append(
                Finding("N4", where, f'German says "Sie", not "du": {", ".join(du[:5])}', False)
            )
        return out
    return []


def python_findings(source: str, where: str) -> list[Finding]:
    """What an app's Python turns off (rule N3)."""
    if re.search(r"security_headers\s*=\s*False", source):
        return [Finding("N3", where, "security_headers=False: keep the kit's headers", False)]
    return []


# --- the app ---------------------------------------------------------------------


def _files(folder: Path, pattern: str) -> list[Path]:
    return [
        p for p in sorted(folder.rglob(pattern)) if not SKIP_DIRS & set(p.relative_to(folder).parts)
    ]


def ux_findings(folder: Path, kind: str) -> list[Finding]:
    """Every finding in an app's folder (``nexpatch-app check``)."""
    out: list[Finding] = []
    for path in _files(folder, "*.css"):
        out += css_findings(path.read_text(encoding="utf-8", errors="replace"), _rel(path, folder))
    if kind != "container":
        return out
    templates = folder / "app" / "templates"
    if templates.is_dir():
        for path in sorted(templates.rglob("*.html")):
            text = path.read_text(encoding="utf-8", errors="replace")
            out += template_findings(text, _rel(path, folder))
    for pattern in ("*.tsx", "*.jsx"):
        for path in _files(folder, pattern):
            text = path.read_text(encoding="utf-8", errors="replace")
            out += frontend_findings(text, _rel(path, folder))
    app_dir = folder / "app"
    if app_dir.is_dir():
        for path in sorted(app_dir.rglob("*.py")):
            if SKIP_DIRS & set(path.relative_to(folder).parts):
                continue
            source = path.read_text(encoding="utf-8", errors="replace")
            out += words_findings(source, _rel(path, folder))
            out += python_findings(source, _rel(path, folder))
    return out


def _rel(path: Path, folder: Path) -> str:
    return path.relative_to(folder).as_posix()


# --- the frame: pages and navigation in app.toml (infra plan 045, D311, D316) ------

# Routes that are the platform's or a machine's, never a page.
_MACHINE_PREFIXES = ("/_app", "/_kit", "/_brand", "/static", "/api", "/.well-known")
_PARAM = re.compile(r"\{[^}]*\}")
_RENDER_CALLS = {"render", "TemplateResponse", "_wrapped"}
_LAYOUT_TEMPLATES = {
    "page": ("nexpatch/layouts/page.html",),
    "list": ("nexpatch/layouts/list.html",),
    "form": ("nexpatch/layouts/form.html",),
    "detail": ("nexpatch/layouts/detail.html",),
    "job": ("nexpatch/layouts/job.html", "nexpatch/job.html"),
    "gallery": ("nexpatch/layouts/gallery.html",),
    "workspace": (
        "nexpatch/layouts/workspace.html",
        "nexpatch/job.html",
        "nexpatch/layouts/job.html",
    ),
}
_OWN_FRAME = re.compile(r"<footer\b|class\s*=\s*[\"'][^\"']*\bnp-(side|sidenav|foot)\b", re.I)
_EXTENDS = re.compile(r"""\{%-?\s*extends\s+["']([^"']+)["']""")
# An <aside> is content's (a note beside a text); a side bar of its own is
# recognised by the shell's class only.
_OWN_TOP_FOOT = re.compile(r"<(header|footer)\b", re.I)

# S6: a page of ours shown inside a page (an <iframe> of /_brand/guide.html):
# two top bars, two scroll bars, two navigations. Remote sources are N3's;
# a src the page fills in ({{ ... }}) cannot be read here; a picture, PDF or
# video in an <object> is a file, not a page.
_EMBED = re.compile(r"<(iframe|frame|object|embed)\b([^>]*)>", re.I)
_EMBED_SRC = re.compile(r"""\s(src|data)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""", re.I)
_NOT_A_PAGE = re.compile(
    r"^(https?:|//|data:|blob:|about:|\{\{)|\.(pdf|png|jpe?g|gif|webp|avif|svg|mp4|webm|mp3|ogg|wav)([?#]|$)",
    re.I,
)
# S7: the shell's containers, whose width is the frame's (kit shell.css and
# app.css: main, main.np-with-side, .np-layout, .np-wrap, .np-bar, .np-foot,
# .np-side). An app's CSS sizes what is inside .np-page, never these.
_SHELL_BOX = re.compile(
    r"(?<![-\w.#])main(?![-\w])|\.np-(with-side|layout|wrap|bar|foot|side)(?![-\w])", re.I
)
_WIDTH_PROPS = {"width", "max-width", "min-width", "grid-template-columns"}
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_MAIN_BLOCK = re.compile(r"\{%-?\s*block\s+main_(?:more|class)\s*-?%\}(.*?)\{%-?\s*endblock", re.S)
_CLASS_NAME = re.compile(r"[A-Za-z_][-\w]*")


def _without_print(css: str) -> str:
    """CSS without its @media print blocks (a print layout may drop the frame)."""
    out, i = [], 0
    for m in re.finditer(r"@media\s+print\b[^{]*\{", css, re.I):
        if m.start() < i:
            continue
        out.append(css[i : m.start()])
        depth, j = 1, m.end()
        while j < len(css) and depth:
            depth += {"{": 1, "}": -1}.get(css[j], 0)
            j += 1
        i = j
    out.append(css[i:])
    return "".join(out)


def embed_findings(text: str, where: str) -> list[Finding]:
    """S6: a page or front end that shows one of our pages inside itself."""
    for tag, attrs in _EMBED.findall(_JINJA_COMMENTS.sub("", text)):
        found = _EMBED_SRC.search(attrs)
        if not found:
            continue
        src = next(v for v in found.groups()[1:] if v is not None).strip()
        if not src or _NOT_A_PAGE.search(src):
            continue
        return [
            Finding(
                "S6",
                where,
                f"<{tag.lower()}> of {src}: a page inside the page brings a second top bar,"
                " scroll bar and navigation; link to it (it opens as its own page)",
                True,
            )
        ]
    return []


def width_rules(css: str) -> list[tuple[str, str]]:
    """S7: (selector, property) of every rule that sizes one of the shell's
    containers."""
    out = []
    for selector, body in _RULE.findall(_without_print(_COMMENT.sub("", css))):
        selector = " ".join(selector.split())
        # The element a selector styles is its last compound: "main table"
        # sizes the table, "main.np-with-side.wide" the frame.
        subjects = [re.split(r"[\s>+~]+", part.strip())[-1] for part in selector.split(",")]
        if selector.startswith("@") or not any(_SHELL_BOX.search(x) for x in subjects):
            continue
        for prop, _value in _DECL.findall(body):
            if prop.lower() in _WIDTH_PROPS:
                out.append((selector, prop.lower()))
                break
    return out


@dataclass(frozen=True)
class Route:
    """A GET route of the app, read from its code without running it."""

    path: str
    where: str
    templates: tuple[str, ...]
    renders: bool
    front_end: bool = False

    @property
    def pattern(self) -> str:
        return _PARAM.sub("{}", self.path)


def _const_str(node: ast.AST) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _is_get(call: ast.Call, name: str) -> bool:
    if name == "get":
        return True
    methods = next((k.value for k in call.keywords if k.arg == "methods"), None)
    if methods is None:
        return name == "add_api_route"  # FastAPI's default is GET
    if isinstance(methods, (ast.List, ast.Tuple, ast.Set)):
        return any(_const_str(e) in ("GET", "get") for e in methods.elts)
    return False


def _renders(fn: ast.AST) -> tuple[bool, tuple[str, ...]]:
    """Whether a route function draws a page, and the templates it names."""
    names: list[str] = []
    renders = False
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and _call_name(node) in _RENDER_CALLS:
            renders = True
            for arg in [*node.args, *(k.value for k in node.keywords)]:
                text = _const_str(arg)
                if text and text.endswith(".html"):
                    names.append(text)
    return renders, tuple(names)


def app_routes(folder: Path) -> list[Route]:
    """The app's GET routes in app/**/*.py: ``@x.get(...)``, ``@x.api_route(...,
    methods=["GET"])``, ``x.add_api_route(...)`` and ``frame.front_end(app,
    "/ui", ...)``; a router's ``prefix`` in the same module is added."""
    out: list[Route] = []
    app_dir = folder / "app"
    if not app_dir.is_dir():
        return out
    for path in sorted(app_dir.rglob("*.py")):
        if SKIP_DIRS & set(path.relative_to(folder).parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        where = _rel(path, folder)
        prefixes: dict[str, str] = {}
        functions = {
            n.name: n
            for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Call)
                and _call_name(node.value) == "APIRouter"
            ):
                prefix = next(
                    (_const_str(k.value) for k in node.value.keywords if k.arg == "prefix"), None
                )
                for target in node.targets:
                    if isinstance(target, ast.Name) and prefix:
                        prefixes[target.id] = prefix.rstrip("/")
        for fn in functions.values():
            for deco in fn.decorator_list:
                if not isinstance(deco, ast.Call) or not deco.args:
                    continue
                name = _call_name(deco)
                route = _const_str(deco.args[0])
                if name not in ("get", "api_route") or route is None or not _is_get(deco, name):
                    continue
                owner = (
                    deco.func.value.id
                    if isinstance(deco.func, ast.Attribute)
                    and isinstance(deco.func.value, ast.Name)
                    else ""
                )
                renders, names = _renders(fn)
                html = any(
                    k.arg == "response_class" and getattr(k.value, "id", "") == "HTMLResponse"
                    for k in deco.keywords
                )
                full = (prefixes.get(owner, "") + route) or "/"
                out.append(Route(full, where, names, renders or html))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            if name == "add_api_route" and node.args and _is_get(node, name):
                route = _const_str(node.args[0])
                endpoint = node.args[1] if len(node.args) > 1 else None
                fn = functions.get(endpoint.id) if isinstance(endpoint, ast.Name) else None
                renders, names = _renders(fn) if fn else (False, ())
                if route:
                    out.append(Route(route, where, names, renders))
            elif name == "front_end" and len(node.args) >= 2:
                route = _const_str(node.args[1])
                if route:
                    out.append(Route("/" + route.strip("/"), where, (), True, True))
            elif (
                name == "mount"
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "briefing"
            ):
                # The briefing engine's Today page (nexpatch_app.briefing.mount).
                given = next((k.value for k in node.keywords if k.arg == "path"), None)
                route = _const_str(given) if given is not None else "/"
                if route:
                    out.append(Route(route, where, (), True))
    # A template mounts its front end only when it is built (`if ui.is_dir()`):
    # without a front end in the repository, that route is not one of its pages.
    if not _files(folder, "package.json"):
        out = [r for r in out if not r.front_end]
    return [r for r in out if not r.path.startswith(_MACHINE_PREFIXES)]


def _app_words(folder: Path) -> dict | None:
    """The app's WORDS, read without running it, or None."""
    app_dir = folder / "app"
    if not app_dir.is_dir():
        return None
    for path in sorted(app_dir.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in tree.body:
            target = (
                node.targets[0] if isinstance(node, ast.Assign) else getattr(node, "target", None)
            )
            if isinstance(target, ast.Name) and target.id == "WORDS" and node.value is not None:
                try:
                    words = ast.literal_eval(node.value)
                except ValueError:
                    return None
                return words if isinstance(words, dict) else None
    return None


def _extends_any(name: str, lookup: dict[str, str], targets: tuple[str, ...]) -> bool:
    seen: set[str] = set()
    while name not in seen:
        seen.add(name)
        found = _EXTENDS.search(_JINJA_COMMENTS.sub("", lookup.get(name, "")))
        if not found:
            return False
        name = found.group(1)
        if name in targets:
            return True
    return False


_JINJA_COMMENTS = re.compile(r"\{#.*?#\}", re.S)


def frame_findings(folder: Path, cfg) -> list[Finding]:
    """Where an app's pages and navigation are not the frame's (plan 045,
    rules S1–S7 of contract/UX.md): firm, errors for contract 3 from FIRM_FROM."""
    if cfg.kind != "container":
        return []
    out: list[Finding] = []
    app_dir = folder / "app"
    code = {
        _rel(p, folder): p.read_text(encoding="utf-8", errors="replace")
        for p in (sorted(app_dir.rglob("*.py")) if app_dir.is_dir() else [])
        if not SKIP_DIRS & set(p.relative_to(folder).parts)
    }
    for where, source in code.items():
        if re.search(r"\b(app_nav|nav_current)\b", source):
            out.append(
                Finding(
                    "S5",
                    where,
                    "navigation in code (app_nav): declare the pages in app.toml [[pages]]",
                    True,
                )
            )
            break
    root = app_dir / "templates"
    templates = (
        {
            p.relative_to(root).as_posix(): p.read_text(encoding="utf-8", errors="replace")
            for p in sorted(root.rglob("*.html"))
        }
        if root.is_dir()
        else {}
    )
    for name, text in templates.items():
        own = _OWN_FRAME.search(_JINJA_COMMENTS.sub("", text))
        if own:
            out.append(
                Finding(
                    "S5",
                    f"app/templates/{name}",
                    f"{own.group(0)!r}: a footer or side bar of its own; the shell's are the"
                    " only ones",
                    True,
                )
            )
    for name, text in templates.items():
        out += embed_findings(text, f"app/templates/{name}")
    # S7: the shell's width is the frame's. A class a page adds to <main>
    # (block main_more or main_class) is named where an app's CSS sizes it.
    sized: list[tuple[str, str, str]] = []
    for path in _files(folder, "*.css"):
        rel = _rel(path, folder)
        for selector, prop in width_rules(path.read_text(encoding="utf-8", errors="replace")):
            sized.append((rel, selector, prop))
            out.append(
                Finding(
                    "S7",
                    rel,
                    f"{selector} {{ {prop}: … }}: the shell's width is the frame's, the same on"
                    " every page; size what is inside .np-page",
                    True,
                )
            )
    for name, text in templates.items():
        for block in _MAIN_BLOCK.findall(_JINJA_COMMENTS.sub("", text)):
            for cls in _CLASS_NAME.findall(_JINJA.sub(" ", block)):
                hit = next(
                    (s for s in sized if re.search(rf"\.{re.escape(cls)}(?![-\w])", s[1])), None
                )
                if hit:
                    out.append(
                        Finding(
                            "S7",
                            f"app/templates/{name}",
                            f"block main_more/main_class adds {cls!r}, which {hit[0]} uses to"
                            f" change <main>'s {hit[2]}: keep the frame's width",
                            True,
                        )
                    )
                    break
    # Pages outside app/templates (an app of its own structure) and front-end
    # sources: no top bar, footer or side bar of their own either.
    for pattern in ("*.html", "*.tsx", "*.jsx"):
        for path in _files(folder, pattern):
            rel = _rel(path, folder)
            if rel.startswith("app/templates/"):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            out += embed_findings(text, rel)
            own = _OWN_TOP_FOOT.search(text)
            if own and "/_kit/shell.css" not in text:
                out.append(
                    Finding(
                        "S5",
                        rel,
                        f"<{own.group(1).lower()}> of its own: the shell's top bar, side bar and"
                        " footer are the only ones (frame.front_end or base.html)",
                        True,
                    )
                )
    if cfg.contract < 3:
        return out
    if not cfg.pages:
        out.append(
            Finding(
                "S1",
                "app.toml",
                "no [[pages]]: declare the app's pages (path, words, layout); the kit builds"
                " the side bar and titles from them",
                True,
            )
        )
        return out
    routes = app_routes(folder)
    declared = {p.pattern for p in cfg.pages}
    answered = {r.pattern for r in routes}
    for route in routes:
        if route.renders and route.pattern not in declared:
            out.append(
                Finding(
                    "S2",
                    route.where,
                    f"the route {route.path} draws a page that is not in [[pages]]",
                    True,
                )
            )
    for page in cfg.pages:
        if page.pattern not in answered:
            out.append(Finding("S2", "app.toml", f"pages {page.path}: no route answers it", True))
    words = _app_words(folder)
    if words is not None:
        from nexpatch_app.briefing.words import WORDS as BRIEFING_WORDS
        from nexpatch_app.design import WORDS as SHELL_WORDS
        from nexpatch_app.pages import UI_WORDS

        keys = [(p.words, f"pages {p.path}") for p in cfg.pages] + [
            (g, "nav.groups") for g in cfg.nav_groups
        ]
        for key, what in keys:
            # say falls back to the kit's page words and the shell's.
            missing = [
                lang
                for lang in ("de", "en")
                if key not in (words.get(lang) or {})
                and key not in UI_WORDS.get(lang, {})
                and key not in SHELL_WORDS.get(lang, {})
                and key not in BRIEFING_WORDS.get(lang, {})
            ]
            if missing:
                out.append(
                    Finding(
                        "S3",
                        "app.toml",
                        f"{what}: the word {key!r} is not in WORDS {'/'.join(missing)}",
                        True,
                    )
                )
    from nexpatch_app.design import _kit_pages

    lookup = {**_kit_pages(), **templates}
    for page in cfg.pages:
        targets = _LAYOUT_TEMPLATES[page.layout]
        for route in routes:
            if route.pattern != page.pattern:
                continue
            for name in route.templates:
                if name in templates and not _extends_any(name, lookup, targets):
                    out.append(
                        Finding(
                            "S4",
                            f"app/templates/{name}",
                            f"pages {page.path} has layout {page.layout!r}: extend {targets[0]}",
                            True,
                        )
                    )
    return out


# --- the layouts gallery and workspace, the agent panel, the look ------------------
# (infra plan 051, D366, D368, D370; rules S8–S10 of contract/UX.md): firm like
# S1–S7, errors for contract 3 from FIRM_FROM.

# The kit's job page (nexpatch/job.html) is a workspace: the job is its work.
_JOB_PAGES = ("nexpatch/job.html", "nexpatch/layouts/job.html")
# S8: the block a page on these layouts must fill, and what goes in it.
_REQUIRED_BLOCKS = {
    "gallery": (("cards", "the cards of the grid, one <li> each"),),
    "workspace": (("work", "the thing a person and the agent work on"),),
}


def _block_body(block: str) -> re.Pattern[str]:
    return re.compile(
        r"\{%-?\s*block\s+" + re.escape(block) + r"\s*-?%\}(.*?)\{%-?\s*endblock", re.S
    )


def _fills(name: str, block: str, lookup: dict[str, str], kit: set[str]) -> bool:
    """Whether the page ``name``, or a page of the app it extends, fills
    ``block`` with something (the kit's own templates fill nothing)."""
    seen: set[str] = set()
    while name in lookup and name not in kit and name not in seen:
        seen.add(name)
        text = _JINJA_COMMENTS.sub("", lookup[name])
        if any(body.strip() for body in _block_body(block).findall(text)):
            return True
        found = _EXTENDS.search(text)
        if not found:
            return False
        name = found.group(1)
    return False


def layout_findings(folder: Path, cfg) -> list[Finding]:
    """Rules S8 and S9 (plan 051): a gallery page fills its cards, a
    workspace page its work and has a panel; the agent panel has the state it
    shows."""
    if cfg.kind != "container" or cfg.contract < 3:
        return []
    out: list[Finding] = []
    # The agent window (plan 057) is the panel of every workspace; it needs no
    # state of the app (S9 retired with plan 051's panel).
    from nexpatch_app import config as appconfig

    panel = appconfig.window_on(cfg)
    pages = [p for p in cfg.pages if p.layout in _REQUIRED_BLOCKS]
    root = folder / "app" / "templates"
    if not pages or not root.is_dir():
        return out
    from nexpatch_app.design import _kit_pages

    templates = {
        p.relative_to(root).as_posix(): p.read_text(encoding="utf-8", errors="replace")
        for p in sorted(root.rglob("*.html"))
    }
    kit_pages = _kit_pages()
    lookup = {**kit_pages, **templates}
    kit = set(kit_pages) - set(templates)
    routes = app_routes(folder)
    for page in pages:
        names = dict.fromkeys(
            n
            for r in routes
            if r.pattern == page.pattern
            for n in r.templates
            if n in templates and _extends_any(n, lookup, _LAYOUT_TEMPLATES[page.layout])
        )
        for name in names:
            where = f"app/templates/{name}"
            # The kit's job page is a workspace whose work is the job itself.
            job = _extends_any(name, lookup, _JOB_PAGES)
            for block, what in _REQUIRED_BLOCKS[page.layout]:
                if not (job and block == "work") and not _fills(name, block, lookup, kit):
                    out.append(
                        Finding(
                            "S8",
                            where,
                            f"pages {page.path} has layout {page.layout!r}: fill block {block}"
                            f" ({what})",
                            True,
                        )
                    )
            if page.layout == "workspace" and not panel and not _fills(name, "panel", lookup, kit):
                out.append(
                    Finding(
                        "S8",
                        where,
                        f"pages {page.path} has layout 'workspace' but no panel: the agent"
                        ' window needs the database (needs = ["database"]), or fill block'
                        " panel; a page without one is a 'detail'",
                        True,
                    )
                )
    return out


_OLD_PANEL = re.compile(r"\b(with_agent|agent_panel|agent_bar)\s*\(")


def agent_window_findings(folder: Path, cfg) -> list[Finding]:
    """Rule A6 with the window (plan 057, D405, D408): plan 051's panel
    macros draw nothing beside the work any more, and the start tiles'
    words are in WORDS (de and en). Warnings, never errors."""
    from nexpatch_app import config as appconfig

    out: list[Finding] = []
    off = cfg.agent is not None and cfg.agent.window is False
    if (
        cfg.kind == "container"
        and "agents" in cfg.needs
        and "database" not in cfg.needs
        and not off
    ):
        out.append(
            Finding(
                "A6",
                "app.toml",
                "the installation grants agents but the app has no database: the agent"
                ' window needs the database (needs = ["database", ...]), or [agent] window = false',
                False,
            )
        )
    if not appconfig.window_on(cfg):
        return out
    agent = cfg.agent
    root = folder / "app" / "templates"
    if root.is_dir():
        for path in sorted(root.rglob("*.html")):
            text = path.read_text(encoding="utf-8", errors="replace")
            found = _OLD_PANEL.search(text)
            if found:
                out.append(
                    Finding(
                        "A6",
                        f"app/templates/{path.relative_to(root).as_posix()}",
                        f"{found.group(1)}() is no longer needed: the agent window is on every"
                        " page (plan 057); name the page's item with {% block agent_about %}",
                        False,
                    )
                )
    if agent is not None and agent.start:
        from nexpatch_app.pages import UI_WORDS

        words = _app_words(folder) or {}
        for i, tile in enumerate(agent.start):
            for key in (tile.label, tile.ask):
                missing = [
                    lang
                    for lang in ("de", "en")
                    if key not in (words.get(lang) or {}) and key not in UI_WORDS.get(lang, {})
                ]
                if missing:
                    out.append(
                        Finding(
                            "A6",
                            "app.toml",
                            f"agent.start[{i}]: the word {key!r} is not in WORDS"
                            f" {'/'.join(missing)}",
                            True,
                        )
                    )
            if tile.icon:
                from nexpatch_app.look import ICONS

                if tile.icon not in ICONS:
                    out.append(
                        Finding(
                            "A6",
                            "app.toml",
                            f"agent.start[{i}].icon {tile.icon!r} is not one of the kit's icons;"
                            " the hexagon shows instead",
                            False,
                        )
                    )
    return out


def artwork_keys(brand: object) -> list[str]:
    """The keys of an installation's artwork in ``/_brand/brand.json``
    (``[[brand.artwork]]``): an entry's ``key``, else its file's name without
    folder and extension (``artwork/bioai-flock.webp`` is ``bioai-flock``)."""
    entries = brand.get("artwork") if isinstance(brand, dict) else None
    keys = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        key = entry.get("key")
        if not isinstance(key, str) or not key:
            file = entry.get("file")
            key = file.rsplit("/", 1)[-1].split(".", 1)[0] if isinstance(file, str) else ""
        if key:
            keys.append(key)
    return keys


def artwork_findings(artwork: str, brand: object) -> list[Finding]:
    """Rule S10 (plan 051, ``check --live``): app.toml's ``[look] artwork`` is
    a key of the installation's artwork; else the picture band shows the
    glow."""
    keys = artwork_keys(brand)
    if not artwork or artwork in keys:
        return []
    return [
        Finding(
            "S10",
            "app.toml",
            f"[look] artwork {artwork!r} is not one of the installation's"
            f" ({', '.join(keys) or 'none'}): the picture band shows the glow instead",
            True,
        )
    ]
