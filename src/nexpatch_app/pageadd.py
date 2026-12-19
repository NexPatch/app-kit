"""``nexpatch-app page add``: a new page the declared way (infra plan 045, D311).

    nexpatch-app page add /posts --layout list --words posts --group make
    nexpatch-app page add /templates --layout gallery --words templates --icon layout-template

writes, in a container app made from app-template (``app/main.py``,
``app/words.py``, ``app/templates/``):

- the ``[[pages]]`` entry in app.toml (and the group in ``[nav] groups``);
- a route in ``app/main.py`` that draws the page (none when a route answers
  the path already: then only the entry and the words);
- the page, ``app/templates/<words>.html``, on the kit's layout;
- the words (the label in German and English) in ``app/words.py``;
- a test, ``tests/test_page_<words>.py``.

It changes nothing when any step would fail, and it never overwrites a file.
The result passes ``nexpatch-app check``; the words are the key written as
a label, for a person to improve.
"""

from __future__ import annotations

import keyword
import re
from dataclasses import dataclass
from pathlib import Path

from nexpatch_app import config as appconfig

# The skeleton of each layout: the blocks a page fills.
SKELETONS = {
    "page": """{% block body %}
  <p>{{ say.@@WORDS@@ }}</p>
{% endblock %}
""",
    "list": """{% block list %}
  <ul class="list">
    {% for item in items %}<li>{{ item }}</li>{% endfor %}
  </ul>
{% endblock %}
""",
    "form": """{% from "nexpatch/ui.html" import field with context %}
{% block fields %}
  {{ field("title", say.@@WORDS@@, value=title | default("")) }}
{% endblock %}
""",
    "detail": """{% block facts %}
  <dt>{{ say.@@WORDS@@ }}</dt><dd>@@PARAMS@@</dd>
{% endblock %}
""",
    "job": "",
    "gallery": """{% block cards %}
  {% for item in items %}
  <li>
    <h2>{{ item }}</h2>
  </li>
  {% endfor %}
{% endblock %}
""",
    "workspace": """{% block work %}
  <p>{{ say.@@WORDS@@ }} @@PARAMS@@</p>
{% endblock %}
""",
}

CONTEXT = {
    "page": "",
    "list": ", items=[]",
    "form": "",
    "detail": "",
    "job": "",
    "gallery": ", items=[]",
    "workspace": "",
}

# A workspace's panel is the agent window (plan 057): said after page add
# when the app has none yet (UX S8).
WORKSPACE_HINT = (
    "next: a workspace has the agent window over the work once the app has a database"
    ' (needs = ["database"] in app.toml), or fill {% block panel %} (UX S8)'
)


class PageAddError(appconfig.AppTomlError):
    """The page cannot be added as asked."""


@dataclass(frozen=True)
class Plan:
    """What ``page add`` will write: path -> new text; ``route``: where the
    route already is, when the app answers the path already."""

    files: dict[Path, str]
    new: tuple[Path, ...]
    route: str = ""
    hint: str = ""


def _function_name(words: str, source: str) -> str:
    name = words if not keyword.iskeyword(words) else f"{words}_page"
    while re.search(rf"^(async\s+)?def {re.escape(name)}\(", source, re.M):
        name += "_page"
    return name


def _params(path: str) -> list[str]:
    return re.findall(r"\{([a-z_][a-z0-9_]*)\}", path)


def _toml_list(values: list[str]) -> str:
    return "[" + ", ".join(f'"{v}"' for v in values) + "]"


def _app_toml(
    text: str, path: str, words: str, layout: str, group: str, nav: bool, icon: str = ""
) -> str:
    entry = ["", "[[pages]]", f'path = "{path}"', f'words = "{words}"']
    if group:
        entry.append(f'group = "{group}"')
    entry.append(f'layout = "{layout}"')
    if icon:
        entry.append(f'icon = "{icon}"')
    if not nav:
        entry.append("nav = false")
    out = text.rstrip("\n") + "\n" + "\n".join(entry) + "\n"
    if group:
        nav_re = re.compile(r"^\[nav\]\s*$(.*?)(?=^\[|\Z)", re.M | re.S)
        found = nav_re.search(out)
        if found is None:
            # Before the first [[pages]]: the side bar's groups, then its pages.
            first = re.search(r"^\[\[pages\]\]\s*$", out, re.M)
            nav_table = f'[nav]\ngroups = ["{group}"]\n\n'
            out = out[: first.start()] + nav_table + out[first.start() :]
        else:
            body = found.group(1)
            groups_re = re.compile(r"^groups\s*=\s*\[(.*?)\]", re.M | re.S)
            line = groups_re.search(body)
            if line is None:
                body = f'\ngroups = ["{group}"]' + body
            else:
                have = re.findall(r'"([^"]+)"', line.group(1))
                if group not in have:
                    body = (
                        body[: line.start()]
                        + "groups = "
                        + _toml_list([*have, group])
                        + body[line.end() :]
                    )
            out = out[: found.start(1)] + body + out[found.end(1) :]
    return out


def _words(text: str, keys: list[str]) -> str:
    """app/words.py with each key added to the "de" and "en" tables (as a label)."""
    for lang in ("en", "de"):
        start = re.search(rf'^\s*"{lang}"\s*:\s*\{{\s*$', text, re.M)
        if start is None:
            raise PageAddError(f'app/words.py: no "{lang}": {{ table to add the words to')
        indent = " " * 8
        lines = "".join(
            f'{indent}"{key}": "{key.replace("_", " ").capitalize()}",\n'
            for key in keys
            if not re.search(rf'^\s*"{re.escape(key)}"\s*:', _table(text, lang), re.M)
        )
        text = text[: start.end() + 1] + lines + text[start.end() + 1 :]
    return text


def _table(text: str, lang: str) -> str:
    start = re.search(rf'^\s*"{lang}"\s*:\s*\{{\s*$', text, re.M)
    if start is None:
        return ""
    end = re.search(r"^\s*\},?\s*$", text[start.end() :], re.M)
    return text[start.end() : start.end() + (end.start() if end else len(text))]


def _route(source: str, path: str, words: str, layout: str) -> str:
    name = _function_name(words, source)
    params = _params(path)
    args = "".join(f", {p}: str" for p in params)
    template = f"{words}.html"
    context = CONTEXT[layout] + "".join(f", {p}={p}" for p in params)
    if re.search(r"^def render\(", source, re.M):
        call = f'render(request, "{template}"{context})'
    else:
        call = f'pages.render(templates, request, "{template}"{context})'
    return (
        source.rstrip("\n")
        + "\n\n\n"
        + f'@app.get("{path}", response_class=HTMLResponse)\n'
        + f"def {name}(request: Request{args}) -> HTMLResponse:\n"
        + f'    """{words}: declared in app.toml [[pages]] (layout {layout})."""\n'
        + f"    return {call}\n"
    )


def _template(path: str, words: str, layout: str) -> str:
    head = f'{{% extends "nexpatch/layouts/{layout}.html" %}}\n'
    shown = " ".join("{{ " + p + " }}" for p in _params(path))
    skeleton = SKELETONS[layout].replace(" @@PARAMS@@", f" {shown}" if shown else "")
    return head + skeleton.replace("@@WORDS@@", words).replace("@@PARAMS@@", shown)


def _test(path: str, words: str, layout: str) -> str:
    sample = re.sub(r"\{[^}]*\}", "1", path)
    return f'''"""The page {path} ({words}, layout {layout}): it answers inside the frame."""

from fastapi.testclient import TestClient

from app.main import app


def test_{words}_page():
    client = TestClient(app)
    response = client.get("{sample}")
    assert response.status_code == 200
    assert 'data-np-layout="{layout}"' in response.text
    assert '<header class="np-bar">' in response.text
'''


def plan(
    folder: Path,
    path: str,
    words: str,
    layout: str,
    group: str = "",
    nav: bool | None = None,
    icon: str = "",
) -> Plan:
    """What ``page add`` writes, checked: the new app.toml must parse."""
    app_toml = folder / "app.toml"
    cfg = appconfig.load(app_toml)
    if cfg.kind != "container" or cfg.contract < 3:
        raise PageAddError("page add: for container apps on contract 3 ([[pages]] is contract 3's)")
    if layout == "job":
        raise PageAddError(
            "page add: a job page is drawn by nexpatch_app.jobs (the jobs template); declare it"
            ' in [[pages]] with layout = "job" by hand'
        )
    in_nav = ("{" not in path) if nav is None else nav
    if icon and not appconfig.ICON_RE.match(icon):
        raise PageAddError(f"page add: icon {icon!r}: a Lucide icon's name, such as 'file-text'")
    text = _app_toml(app_toml.read_text(encoding="utf-8"), path, words, layout, group, in_nav, icon)
    try:
        import tomllib

        appconfig.parse(tomllib.loads(text))
    except (appconfig.AppTomlError, ValueError) as e:
        raise PageAddError(f"page add: app.toml would not be valid: {e}") from None
    main = folder / "app" / "main.py"
    words_py = folder / "app" / "words.py"
    template = folder / "app" / "templates" / f"{words}.html"
    test = folder / "tests" / f"test_page_{words}.py"
    for needed in (main, words_py):
        if not needed.is_file():
            raise PageAddError(
                f"page add: {needed.relative_to(folder)} is missing (an app from app-template has it)"
            )
    for new in (template, test):
        if new.exists():
            raise PageAddError(f"page add: {new.relative_to(folder)} exists; never overwritten")
    keys = [words] + ([group] if group else [])
    files = {
        app_toml: text,
        words_py: _words(words_py.read_text(encoding="utf-8"), keys),
    }
    # A route that already answers the path keeps its page: only the entry
    # and the words are added (its template then extends the layout).
    from nexpatch_app import uxcheck

    hint = WORKSPACE_HINT if layout == "workspace" and not appconfig.window_on(cfg) else ""
    pattern = re.sub(r"\{[^}]*\}", "{}", path)
    existing = [r for r in uxcheck.app_routes(folder) if r.pattern == pattern]
    if existing:
        return Plan(files, (), existing[0].where, hint)
    files[main] = _route(main.read_text(encoding="utf-8"), path, words, layout)
    files[template] = _template(path, words, layout)
    files[test] = _test(path, words, layout)
    return Plan(files, (template, test), hint=hint)


def write(result: Plan) -> list[Path]:
    """Write the plan's files; returns them."""
    for path, text in result.files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return list(result.files)
