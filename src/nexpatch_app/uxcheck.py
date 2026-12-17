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
        if value.strip().lower() != "none":
            out.append(
                Finding("N3", where, f"{prop}: the guide gives depth by glass, never shadows", True)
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
