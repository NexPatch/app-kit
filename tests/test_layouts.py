"""The layouts gallery and workspace (infra plan 051, D366, D368), `icon` on
[[pages]], `[agent] panel`, and the checks of D370 (UX S8–S10)."""

import copy
import json
import re
import textwrap
import tomllib
import types
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import cli, design, frame, pageadd, pages, platform, uxcheck
from nexpatch_app import config as appconfig
from tests.test_config import AGENT_V3, MINIMAL_V3
from tests.test_schema import SCHEMA, VALIDATOR

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "tests" / "layouts"

WORDS = {
    "en": {
        "overview": "Overview",
        "templates": "Templates",
        "post": "Post",
        "make": "Make",
        "new_template": "New template",
        "approve": "Approve post",
    },
    "de": {
        "overview": "Übersicht",
        "templates": "Vorlagen",
        "post": "Beitrag",
        "make": "Erstellen",
        "new_template": "Neue Vorlage",
        "approve": "Beitrag freigeben",
    },
}

APP_TOML = """
contract = 3
id = "app_7kq2m9x4tc"
name = "studio"
kind = "container"
template = "web"
owner = "fabian"
review_by = "2027-06-01"
title = "Studio"
description = "Posts"
design = "nexpatch/1"
needs = ["database", "agents"]

[data]
personal = false

[agent]
state = true
panel = true

[nav]
groups = ["make"]

[[pages]]
path = "/"
words = "overview"
layout = "page"
icon = "layout-dashboard"

[[pages]]
path = "/templates"
words = "templates"
group = "make"
layout = "gallery"
icon = "layout-template"

[[pages]]
path = "/posts/{post_id}"
words = "post"
layout = "workspace"
nav = false
"""


# --- the contract ------------------------------------------------------------------


def _v3(**more) -> dict:
    return copy.deepcopy(MINIMAL_V3) | more


def test_the_new_layouts_and_an_icon_are_accepted():
    data = _v3(
        pages=[
            {"path": "/", "words": "templates", "layout": "gallery", "icon": "layout-template"},
            {"path": "/p/{id}", "words": "post", "layout": "workspace", "nav": False},
        ]
    )
    assert VALIDATOR.is_valid(data)
    cfg = appconfig.parse(copy.deepcopy(data))
    assert [(p.layout, p.icon) for p in cfg.pages] == [
        ("gallery", "layout-template"),
        ("workspace", ""),
    ]


@pytest.mark.parametrize(
    "icon", ["Layout", "layout_template", "layout--template", "-x", "", "a" * 49, 3]
)
def test_an_icon_is_a_lucide_name(icon):
    data = _v3(pages=[{"path": "/", "words": "x", "layout": "page", "icon": icon}])
    with pytest.raises(appconfig.AppTomlError, match="icon"):
        appconfig.parse(copy.deepcopy(data))
    assert not VALIDATOR.is_valid(data)


def test_the_agent_panel_is_a_key_of_agent():
    cfg = appconfig.parse(AGENT_V3 | {"agent": {"state": True, "panel": True}})
    assert cfg.agent.panel is True and cfg.agent.state is True
    # The old panel's key alone parses; it has no effect.
    alone = AGENT_V3 | {"agent": {"panel": True}}
    assert VALIDATOR.is_valid(alone)
    assert appconfig.parse(alone).agent == appconfig.AgentFace(panel=True)
    for bad in ({"panel": "yes"}, {"panel": False}):
        with pytest.raises(appconfig.AppTomlError):
            appconfig.parse(AGENT_V3 | {"agent": bad})
        assert not VALIDATOR.is_valid(AGENT_V3 | {"agent": bad})


def test_the_label_agent_names_what_agents_get_not_the_panel():
    cfg = appconfig.parse(AGENT_V3 | {"agent": {"state": True, "guide": "agent.md", "panel": True}})
    assert cfg.labels()["ai.nexpatch.app.agent"] == "state,guide"


def test_schema_and_kit_agree_on_the_new_keys():
    page = SCHEMA["properties"]["pages"]["items"]["properties"]
    assert page["layout"]["enum"] == list(appconfig.LAYOUTS)
    assert set(page) == set(appconfig.PAGE_KEYS)
    assert page["icon"]["pattern"] == appconfig.ICON_RE.pattern
    assert page["icon"]["maxLength"] == appconfig.ICON_MAX
    assert set(SCHEMA["properties"]["agent"]["properties"]) == set(appconfig.AGENT_KEYS)


def test_new_writes_the_icon_and_the_panel_back():
    cfg = appconfig.parse(tomllib.loads(APP_TOML))
    again = appconfig.parse(tomllib.loads(cli.app_toml(cfg)))
    assert again.pages == cfg.pages and again.agent == cfg.agent


# --- the layouts -------------------------------------------------------------------


@pytest.fixture
def studio(tmp_path, monkeypatch):
    toml = tmp_path / "app.toml"
    toml.write_text(APP_TOML)
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(toml))
    cfg = appconfig.load(toml)
    app = FastAPI()
    platform.setup(app, config=cfg, log_json=False)
    templates = design.templates(PAGES, app_words=WORDS)

    def render(request, name, **context):
        return pages.render(templates, request, name, app_title=cfg.title, **context)

    @app.get("/")
    def overview(request: Request):
        return render(request, "templates.html", items=["a"])

    @app.get("/templates")
    def gallery(request: Request, n: int = 2):
        return render(request, "templates.html", items=["teaser", "quote"][:n])

    @app.get("/posts/{post_id}")
    def post(request: Request, post_id: str, panel: int = 1):
        return render(request, "post.html", post_id=post_id, with_panel=bool(panel), state="needs")

    return TestClient(app)


def test_a_gallery_draws_its_cards_in_the_grid(studio):
    html = studio.get("/templates").text
    assert 'data-np-layout="gallery"' in html and "<h1>Templates</h1>" in html
    assert '<a class="button" href="/templates/new">New template</a>' in html
    grid = html[
        html.index('<ul class="np-gallery">') : html.index("</ul>", html.index("np-gallery"))
    ]
    assert grid.count("<li>") == 2
    assert '<h2><a href="/templates/teaser">teaser</a></h2>' in grid
    assert 'class="np-empty"' not in html


def test_an_empty_gallery_says_why(studio):
    html = studio.get("/templates?n=0").text
    assert 'class="np-empty"' in html and "np-gallery" not in html


def test_a_workspace_puts_the_panel_beside_the_work(studio):
    html = studio.get("/posts/1").text
    assert 'data-np-layout="workspace"' in html and "<h1>Post</h1>" in html
    assert '<div class="np-workspace" data-np-panel>' in html
    head = html[html.index('<div class="np-head"') : html.index('<article class="card">')]
    assert 'class="badge np-state np-state-needs"' in head  # the state beside the heading
    assert '<div class="np-actions"><a class="button" href="/posts/1/approve">' in head
    work = html.index('<article class="card"><p>Post 1</p></article>')
    aside = html.index('<aside class="np-panel" id="np-panel" popover aria-label="Agent">')
    bar = html.index('<button type="button" class="np-panel-bar" popovertarget="np-panel">Agent')
    assert work < aside < bar  # the panel after the work, the bar last (phones)
    panel = html[aside : html.index("</aside>", aside)]
    assert '<p id="agent">Iris</p>' in panel
    assert 'popovertargetaction="hide">Close</button>' in panel


def test_a_workspace_without_a_panel_is_the_work_alone(studio):
    html = studio.get("/posts/2?panel=0").text
    assert '<div class="np-workspace">' in html
    for part in ("np-panel", "popover", "data-np-panel"):
        assert part not in html.split("<main", 1)[1], part
    assert 'class="np-actions"' not in html  # an empty block leaves no trace


def test_a_workspace_speaks_the_installations_language(studio, monkeypatch):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    html = studio.get("/posts/1").text
    assert 'popovertargetaction="hide">Schließen</button>' in html
    assert "<h1>Beitrag</h1>" in html


def test_the_side_bar_items_carry_the_pages_icon():
    cfg = appconfig.parse(tomllib.loads(APP_TOML))
    nav = frame.build_nav(cfg.pages, cfg.nav_groups, None, "/templates")
    icons = {i["href"]: i["icon"] for g in nav for i in g["items"]}
    assert icons == {"/": "layout-dashboard", "/templates": "layout-template"}


def test_every_page_loads_the_layouts_after_the_kits_css(studio):
    html = studio.get("/templates").text
    assert html.index("/_kit/app.css") < html.index("/_kit/layouts.css") < html.index("</head>")
    assert studio.get("/_kit/layouts.css").status_code == 200


def test_the_layouts_css_keeps_the_style_and_the_frame():
    css = (design.KIT_DIR / "layouts.css").read_text()
    assert design.css_problems(css, "layouts.css") == []
    used = set(re.findall(r"var\((--[a-z0-9-]+)", css))
    defined = set(re.findall(r"(--np-[a-z0-9-]+):", (design.BRAND_DIR / "tokens.css").read_text()))
    # and the kit's own measures, made of tokens in app.css (D400: --kit-sheet, ...)
    defined |= set(re.findall(r"(--kit-[a-z0-9-]+):", (design.KIT_DIR / "app.css").read_text()))
    assert used <= defined, used - defined
    # It sizes what is inside the page, never the shell (S7) ...
    assert uxcheck.width_rules(css) == []
    # ... a gallery's columns are at least 280 px, and the panel goes beside
    # the work only where the workspace is wide enough.
    assert "repeat(auto-fill, minmax(min(100%, 280px), 1fr))" in css
    assert "container: np-workspace / inline-size;" in css
    assert "@container np-workspace (min-width: 52rem)" in css


# --- the checks: S8, S9 (nexpatch-app check) -----------------------------------------

MAIN = """
    from fastapi import FastAPI
    app = FastAPI()

    @app.get("/")
    def overview(request):
        return render(request, "overview.html")

    @app.get("/templates")
    def templates_page(request):
        return render(request, "templates.html")

    @app.get("/posts/{post_id}")
    def post(request, post_id: str):
        return render(request, "post.html")
"""

GOOD = {
    "overview.html": '{% extends "nexpatch/layouts/page.html" %}',
    "templates.html": (PAGES / "templates.html").read_text(),
    "post.html": '{% extends "nexpatch/layouts/workspace.html" %}'
    "{% block work %}<p>{{ say.post }}</p>{% endblock %}",
}


def _app(tmp_path: Path, pages: dict, toml: str = APP_TOML) -> Path:
    (tmp_path / "app" / "templates").mkdir(parents=True)
    (tmp_path / "app.toml").write_text(toml)
    (tmp_path / "app" / "main.py").write_text(textwrap.dedent(MAIN))
    (tmp_path / "app" / "words.py").write_text(f"WORDS = {WORDS!r}\n")
    for name, text in pages.items():
        (tmp_path / "app" / "templates" / name).write_text(text)
    return tmp_path


def _findings(folder: Path) -> list[str]:
    cfg = appconfig.load(folder / "app.toml")
    return [str(f) for f in uxcheck.layout_findings(folder, cfg)]


def test_an_app_on_the_new_layouts_has_no_findings(tmp_path):
    folder = _app(tmp_path, GOOD)
    assert _findings(folder) == []
    assert [
        str(f) for f in uxcheck.frame_findings(folder, appconfig.load(folder / "app.toml"))
    ] == []


def test_a_gallery_fills_its_cards_and_a_workspace_its_work(tmp_path):
    pages = GOOD | {
        "templates.html": '{% extends "nexpatch/layouts/gallery.html" %}'
        "{% block cards %} {# later #} {% endblock %}",
        "post.html": '{% extends "nexpatch/layouts/workspace.html" %}{% block heading %}x{% endblock %}',
    }
    found = _findings(_app(tmp_path, pages))
    assert found == [
        "app/templates/templates.html: S8 pages /templates has layout 'gallery': fill block"
        " cards (the cards of the grid, one <li> each)",
        "app/templates/post.html: S8 pages /posts/{post_id} has layout 'workspace': fill block"
        " work (the thing a person and the agent work on)",
    ]


def test_a_block_filled_by_the_page_it_extends_counts(tmp_path):
    pages = GOOD | {
        "post.html": '{% extends "base_post.html" %}{% block heading %}x{% endblock %}',
        "base_post.html": GOOD["post.html"],
    }
    assert _findings(_app(tmp_path, pages)) == []


def test_a_page_on_another_layout_is_s4s_not_s8s(tmp_path):
    pages = GOOD | {"templates.html": '{% extends "nexpatch/layouts/list.html" %}'}
    folder = _app(tmp_path, pages)
    assert _findings(folder) == []
    frame_found = [
        str(f) for f in uxcheck.frame_findings(folder, appconfig.load(folder / "app.toml"))
    ]
    assert any("S4 pages /templates has layout 'gallery'" in f for f in frame_found), frame_found


def test_a_job_page_is_a_workspace(tmp_path):
    """A jobs app's /jobs/{id} extends the kit's job page, which is a
    workspace: S4 and S8 accept it without copying the job's parts."""
    job = '{% extends "nexpatch/job.html" %}{% block result %}<p>x</p>{% endblock %}'
    folder = _app(tmp_path, GOOD | {"post.html": job})
    assert _findings(folder) == []
    found = uxcheck.frame_findings(folder, appconfig.load(folder / "app.toml"))
    assert not [str(f) for f in found if "S4" in str(f)], found


def test_a_workspace_needs_a_panel(tmp_path):
    """Plan 057: the agent window is the panel of every workspace in an app
    with a database; without one the page needs its own."""
    toml = APP_TOML.replace('needs = ["database", "agents"]\n', "")
    found = _findings(_app(tmp_path, GOOD, toml))
    assert found == [
        "app/templates/post.html: S8 pages /posts/{post_id} has layout 'workspace' but no panel:"
        ' the agent window needs the database (needs = ["database"]), or fill block panel; a'
        " page without one is a 'detail'"
    ]
    # An app's own panel is one too.
    own = GOOD | {"post.html": GOOD["post.html"] + "{% block panel %}<p>Notes</p>{% endblock %}"}
    assert _findings(_app(tmp_path / "own", own, toml)) == []
    # window = false: the agent is not there, so neither is the panel.
    off = APP_TOML.replace("panel = true", "window = false")
    assert len(_findings(_app(tmp_path / "off", GOOD, off))) == 1


def test_the_window_needs_no_state(tmp_path):
    toml = APP_TOML.replace("state = true\npanel = true", "panel = true")
    assert _findings(_app(tmp_path, GOOD, toml)) == []


def test_check_reports_s8_as_warnings(tmp_path):
    toml = APP_TOML.replace('needs = ["database", "agents"]\n', "")
    folder = _app(
        tmp_path, GOOD | {"templates.html": '{% extends "nexpatch/layouts/gallery.html" %}'}, toml
    )
    problems, notes = cli.check_folder(folder)
    assert any(n.startswith("warning: UX ") and " S8 " in n and "2027-02-01" in n for n in notes), (
        notes
    )
    assert not any(" S8 " in p for p in problems)
    # Agents granted, no database: the window cannot be there.
    with_agents = toml.replace('design = "nexpatch/1"', 'design = "nexpatch/1"\nneeds = ["agents"]')
    problems, notes = cli.check_folder(_app(tmp_path / "agents", GOOD, with_agents))
    assert any("the agent window needs the database" in n for n in notes), notes


# --- the check: S10 (nexpatch-app check --live) ----------------------------------------

BRAND = {
    "format": 1,
    "artwork": [
        {"file": "artwork/bioai-flock.webp", "title": "Pandemonium"},
        {"file": "artwork/bioai-fish.webp", "key": "fish"},
        {"title": "no file"},
        "junk",
    ],
}


def test_the_installations_artwork_keys():
    assert uxcheck.artwork_keys(BRAND) == ["bioai-flock", "fish"]
    assert uxcheck.artwork_keys({"artwork": "x"}) == [] and uxcheck.artwork_keys([]) == []


def test_an_artwork_the_installation_lacks():
    assert uxcheck.artwork_findings("fish", BRAND) == []
    assert uxcheck.artwork_findings("", BRAND) == []
    (found,) = uxcheck.artwork_findings("flock", BRAND)
    assert str(found) == (
        "app.toml: S10 [look] artwork 'flock' is not one of the installation's"
        " (bioai-flock, fish): the picture band shows the glow instead"
    )
    assert found.firm


def _with_look(artwork: str) -> types.SimpleNamespace:
    """[look] comes with plan 051's look (stream B): a stand-in for its config."""
    return types.SimpleNamespace(look=types.SimpleNamespace(artwork=artwork))


def test_check_live_looks_up_the_artwork(monkeypatch):
    answers = {}

    def get(url):
        assert url == "http://app.test:8000/_brand/brand.json"
        return answers["brand"]

    monkeypatch.setattr(cli, "_live_get", get)
    assert cli.check_live_look("http://app.test:8000", None) == []
    assert cli.check_live_look("http://app.test:8000", _with_look("")) == []
    answers["brand"] = (200, "application/json", b'{"artwork": [{"file": "artwork/fish.webp"}]}')
    assert cli.check_live_look("http://app.test:8000/", _with_look("fish")) == []
    (line,) = cli.check_live_look("http://app.test:8000", _with_look("flock"))
    assert line.startswith("warning: UX app.toml: S10 [look] artwork 'flock'")
    assert line.endswith("(an error for contract 3 from 2027-02-01)")
    answers["brand"] = (404, "text/plain", b"")
    (line,) = cli.check_live_look("http://app.test:8000", _with_look("flock"))
    assert line.startswith(
        "note: [look] artwork 'flock' not checked: /_brand/brand.json answered 404"
    )
    answers["brand"] = (200, "text/html", b"<html>")
    assert "is not JSON" in cli.check_live_look("http://app.test:8000", _with_look("flock"))[0]


def test_check_live_prints_the_artwork_warning_and_still_passes(monkeypatch, capsys, tmp_path):
    from tests.test_check_live import _serve, _setup
    from tests.test_config import CONTAINER

    _serve(monkeypatch, _setup(CONTAINER))
    served = cli._live_get

    def get(url):
        if url.endswith("/_brand/brand.json"):  # apphost's, not the app's
            return 200, "application/json", json.dumps(BRAND).encode()
        return served(url)

    monkeypatch.setattr(cli, "_live_get", get)
    monkeypatch.setattr(cli, "look_artwork", lambda cfg: "flock")
    assert cli.main(["check", "--live", "http://app.test:8000"]) == 0, capsys.readouterr().err
    out = capsys.readouterr().out
    assert "warning: UX app.toml: S10 [look] artwork 'flock'" in out
    assert "ok: http://app.test:8000 follows the contract's endpoints" in out


# --- page add ------------------------------------------------------------------------

ADD_MAIN = """\
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse

app = FastAPI()


def render(request: Request, template: str, status_code: int = 200, **context) -> HTMLResponse:
    raise NotImplementedError
"""

ADD_WORDS = """\
WORDS = {
    "en": {
        "overview": "Overview",
    },
    "de": {
        "overview": "Übersicht",
    },
}
"""


def _add_app(tmp_path: Path, toml: str) -> Path:
    (tmp_path / "app").mkdir()
    (tmp_path / "app.toml").write_text(toml)
    (tmp_path / "app" / "main.py").write_text(ADD_MAIN)
    (tmp_path / "app" / "words.py").write_text(ADD_WORDS)
    return tmp_path


def test_page_add_a_gallery_and_a_workspace(tmp_path, capsys):
    toml = APP_TOML.split("[agent]")[0].replace('needs = ["database", "agents"]\n', "")
    folder = _add_app(tmp_path, toml)
    add = ["page", "add", "--dir", str(folder)]
    assert (
        cli.main(
            [
                *add,
                "/templates",
                "--layout",
                "gallery",
                "--words",
                "templates",
                "--icon",
                "layout-template",
            ]
        )
        == 0
    )
    assert "next:" not in capsys.readouterr().out
    assert cli.main([*add, "/posts/{post_id}", "--layout", "workspace", "--words", "post"]) == 0
    out = capsys.readouterr().out
    assert "next: a workspace has the agent window over the work once the app has a database" in out
    cfg = appconfig.load(folder / "app.toml")
    assert [(p.path, p.layout, p.icon, p.nav) for p in cfg.pages] == [
        ("/templates", "gallery", "layout-template", True),
        ("/posts/{post_id}", "workspace", "", False),
    ]
    gallery = (folder / "app" / "templates" / "templates.html").read_text()
    assert gallery.startswith('{% extends "nexpatch/layouts/gallery.html" %}')
    assert "{% block cards %}" in gallery
    workspace = (folder / "app" / "templates" / "post.html").read_text()
    assert "{% block work %}\n  <p>{{ say.post }} {{ post_id }}</p>" in workspace
    assert 'render(request, "templates.html", items=[])' in (folder / "app" / "main.py").read_text()
    # What page add wrote passes the checks, but for the workspace's panel.
    found = [str(f) for f in uxcheck.layout_findings(folder, cfg)]
    assert len(found) == 1 and "but no panel" in found[0], found


def test_page_add_says_nothing_of_the_panel_when_the_app_has_one(tmp_path, capsys):
    folder = _add_app(tmp_path, APP_TOML.split("[nav]")[0])
    assert (
        cli.main(
            ["page", "add", "/w", "--layout", "workspace", "--words", "post", "--dir", str(folder)]
        )
        == 0
    )
    assert "next:" not in capsys.readouterr().out
    assert uxcheck.layout_findings(folder, appconfig.load(folder / "app.toml")) == []


def test_page_add_refuses_a_wrong_icon(tmp_path):
    folder = _add_app(tmp_path, APP_TOML.split("[agent]")[0])
    with pytest.raises(pageadd.PageAddError, match="icon"):
        pageadd.plan(folder, "/x", "x", "gallery", icon="Not An Icon")
    with pytest.raises(SystemExit):  # the job layout stays the jobs template's
        cli.main(["page", "add", "/x", "--layout", "job", "--words", "x", "--dir", str(folder)])
