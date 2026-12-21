"""The frame around every page (infra plan 045): one shell in nexpatch/shell.html,
pages and navigation from app.toml, the layouts, front ends inside the frame,
the checks and `page add`."""

import re
import textwrap
import tomllib
from pathlib import Path

import jinja2
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import cli, design, frame, platform, uxcheck
from nexpatch_app import config as appconfig
from tests.test_config import MINIMAL_V3

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "tests" / "frame"

WORDS = {
    "en": {
        "overview": "Overview",
        "posts": "Posts",
        "post": "Post",
        "new_post": "New post",
        "settings": "Settings",
        "make": "Make",
        "admin_area": "Admin",
        "help": "Help",
    },
    "de": {
        "overview": "Übersicht",
        "posts": "Beiträge",
        "post": "Beitrag",
        "new_post": "Neuer Beitrag",
        "settings": "Einstellungen",
        "make": "Erstellen",
        "admin_area": "Verwaltung",
        "help": "Hilfe",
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
needs = ["database"]

[data]
personal = false

[nav]
groups = ["make", "admin_area"]

[[pages]]
path = "/"
words = "overview"
layout = "page"

[[pages]]
path = "/posts"
words = "posts"
group = "make"
layout = "list"

[[pages]]
path = "/posts/new"
words = "new_post"
group = "make"
layout = "form"

[[pages]]
path = "/posts/{id}"
words = "post"
layout = "detail"
nav = false

[[pages]]
path = "/settings"
words = "settings"
group = "admin_area"
groups = ["admins"]
layout = "page"
"""


# --- the macro file is plain Jinja2 (infra renders it) ------------------------------


def _plain_env():
    """As infra renders it: no kit globals or filters, undefined is an error."""
    return jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(design.TEMPLATES_DIR)),
        undefined=jinja2.StrictUndefined,
        autoescape=True,
    )


def _macros(call: str, **values) -> str:
    env = _plain_env()
    source = '{% import "nexpatch/shell.html" as s %}' + call
    return env.from_string(source).render(**values)


PLATFORM_SHELL = {
    "home": "https://home.example.org/",
    "docs": "https://docs.example.org/",
    "account": "https://id.example.org/account",
    "brand_name": "Example <Co>",
    "logo": "data:image/svg+xml;base64,AAAA",
    "logo_dark": "data:image/svg+xml;base64,BBBB",
    "language": "de",
    "words": design.WORDS["de"],
    "menu": [
        {"section": "apps", "title": "Chat", "href": "https://chat.example.org/", "groups": []},
        {
            "section": "admin",
            "title": "Console",
            "href": "https://console.example.org/",
            "groups": ["admins"],
        },
    ],
    "languages": [
        {"code": "de", "name": "Deutsch", "href": "?kc_locale=de", "current": True},
        {"code": "en", "name": "English", "href": "?kc_locale=en"},
    ],
}


def test_the_platform_renders_the_top_bar_with_no_person():
    html = _macros("{{ s.top(shell, {}) }}", shell=PLATFORM_SHELL)
    assert '<header class="np-bar">' in html
    assert 'alt="Example &lt;Co&gt;"' in html
    assert '<a class="np-home" href="https://home.example.org/">Start</a>' in html
    # Nobody is known: no Apps menu, no pins (shell_version 2: Docs is in the
    # footer only); the empty place for the person.
    assert "np-apps" not in html and "np-pins" not in html and ">Doku</a>" not in html
    assert '<div class="np-me">\n    </div>' in html
    assert "np-app" not in html.replace("np-apps", "")


def test_the_platform_renders_the_footer_and_the_sign_in_bar():
    foot = _macros("{{ s.foot(shell, {}) }}", shell=PLATFORM_SHELL)
    assert '<a href="/_brand/guide.html">Markenpaket</a>' in foot
    assert ">Ihr Konto</a>" in foot and "np-foot-app" not in foot
    login = _macros("{{ s.login(shell, {}) }}", shell=PLATFORM_SHELL)
    assert '<header class="np-bar np-bar-login">' in login
    assert 'aria-label="Sprache"' in login
    assert 'hreflang="de" lang="de" aria-current="true">Deutsch</a>' in login
    assert 'hreflang="en" lang="en">English</a>' in login


def test_home_fills_the_person_and_the_menu_later():
    """later: everything drawn, hidden, each entry with its groups (D309)."""
    html = _macros("{{ s.top(shell, {'later': true}) }}", shell=PLATFORM_SHELL)
    assert '<details class="np-apps" hidden data-np-later>' in html
    assert (
        '<li data-np-pin="chat" data-np-groups=""><a href="https://chat.example.org/">Chat</a>'
        in html
    )
    assert 'data-np-groups="admins" hidden><a href' in html
    assert '<details class="np-menu" hidden data-np-later>' in html
    assert '<a class="np-menu-out"' not in html  # no sign_out given


def test_a_person_sees_the_entries_of_their_groups():
    user = {"display": "Ada Lovelace", "initials": "AL", "email": "ada@example.org", "groups": []}
    shell = PLATFORM_SHELL | {"sign_out": "/oauth2/sign_out"}
    html = _macros("{{ s.top(shell, {'user': user, 'title': 'Studio'}) }}", shell=shell, user=user)
    assert ">Chat</a>" in html and ">Console</a>" not in html
    assert '<a class="np-app" href="/" aria-current="page">Studio</a>' in html
    assert ">AL</summary>" in html and "<span>ada@example.org</span>" in html
    assert '<a class="np-menu-out" href="/oauth2/sign_out">Abmelden</a>' in html
    admin = user | {"groups": ["admins"]}
    assert ">Console</a>" in _macros("{{ s.top(shell, {'user': user}) }}", shell=shell, user=admin)


def test_the_shell_version_and_words_agree():
    text = (design.TEMPLATES_DIR / design.SHELL_TEMPLATE).read_text()
    found = re.search(r"set shell_version = (\d+)", text)
    assert found and int(found.group(1)) == design.SHELL_VERSION
    with design.SHELL_WORDS_FILE.open("rb") as f:
        words = tomllib.load(f)
    assert set(words) >= {"de", "en"}
    for lang in words:
        assert words[lang].keys() == words["en"].keys(), lang
    used = set(re.findall(r"\bw\.([a-z_]+)", text)) | set(
        re.findall(r"\('[a-z]+', '([a-z_]+)'\)", text)
    )
    assert used <= set(words["en"]), used - set(words["en"])


def test_the_shell_css_is_the_kits_only_copy():
    shell = (design.KIT_DIR / "shell.css").read_text()
    app = (design.KIT_DIR / "app.css").read_text()
    for selector in (".np-apps-panel", ".np-menu-panel", ".np-sidenav", ".np-foot-app"):
        assert selector in shell and selector not in app, selector


# --- an app's pages ---------------------------------------------------------------


@pytest.fixture
def studio(tmp_path, monkeypatch):
    toml = tmp_path / "app.toml"
    toml.write_text(APP_TOML)
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(toml))
    monkeypatch.setenv("APP_VERSION", "0.6.0")
    cfg = appconfig.load(toml)
    app = FastAPI()
    platform.setup(app, config=cfg, log_json=False)
    templates = design.templates(PAGES, app_words=WORDS)

    def render(request, name, **context):
        from nexpatch_app import pages

        return pages.render(templates, request, name, app_title=cfg.title, **context)

    @app.get("/")
    def overview(request: Request):
        return render(request, "overview.html")

    @app.get("/posts")
    def posts(request: Request):
        return render(request, "posts.html", items=[])

    @app.get("/posts/new")
    def new_post(request: Request):
        return render(
            request, "new_post.html", errors=[("title", "Too short")], cancel_url="/posts"
        )

    @app.get("/posts/{id}")
    def post(request: Request, id: str):
        return render(request, "post.html", id=id)

    @app.get("/settings")
    def settings(request: Request):
        return render(request, "overview.html")

    return TestClient(app)


def _side(html: str) -> str:
    return html[html.index('<aside class="np-side">') : html.index("</aside>")]


def test_the_side_bar_comes_from_the_pages(studio):
    html = studio.get("/posts").text
    side = _side(html)
    assert '<a href="/" >Overview</a>' not in side  # no stray space
    assert '<a href="/">Overview</a>' in side
    assert '<p class="np-group">Make</p>' in side
    assert '<a href="/posts" aria-current="page">Posts</a>' in side
    assert '<a href="/posts/new">New post</a>' in side
    # nav = false and groups the person lacks: no link
    assert "/posts/{id}" not in side and "Settings" not in side
    assert "<title>Posts · Studio</title>" in html
    assert "<h1>Posts</h1>" in html


def test_a_record_marks_its_list_and_has_its_own_title(studio):
    html = studio.get("/posts/42").text
    assert '<a href="/posts" aria-current="page">Posts</a>' in _side(html)
    assert "<title>Post · Studio</title>" in html
    assert "<dt>Post</dt><dd>42</dd>" in html
    # The page's footer links go before the app's version.
    foot = html[html.index('<footer class="np-foot">') :]
    assert foot.index('href="/help"') < foot.index('<span class="np-foot-app">Studio 0.6.0</span>')


def test_a_record_has_a_way_back_to_its_list(studio):
    """2026-12-21: from a page below the side bar's, "back" goes to its parent
    page, with the parameters of the path filled in."""
    html = studio.get("/posts/42").text
    up = html[html.index('<p class="np-up">') :]
    assert up.startswith('<p class="np-up"><a href="/posts" title="Back to Posts">')
    assert "<span>Posts</span></a></p>" in up
    assert html.index('class="np-up"') < html.index("<h1>")
    # A page of the side bar has none: the side bar is its way.
    assert 'class="np-up"' not in studio.get("/posts").text


def test_up_comes_from_the_nearest_parent_page():
    pages = [
        appconfig.Page(path=p, words=w, layout="page", nav=n)
        for p, w, n in [
            ("/", "overview", True),
            ("/materials", "materials", True),
            ("/materials/{item_id}", "material", False),
            ("/materials/{item_id}/edit", "edit", False),
            ("/create", "create", False),
        ]
    ]
    say = {"materials": "Materials", "material": "Material", "overview": "Overview"}
    assert frame.up_of(pages, "/materials/7", say) == {"href": "/materials", "label": "Materials"}
    assert frame.up_of(pages, "/materials/7/edit", say) == {
        "href": "/materials/7",
        "label": "Material",
    }
    assert frame.up_of(pages, "/create", say) == {"href": "/", "label": "Overview"}
    assert frame.up_of(pages, "/materials", say) is None  # in the side bar
    assert frame.up_of(pages, "/nowhere/else", say) is None
    # A page's own wins; a false one hides it.
    assert frame._up(("Spark icon", "/materials/7")) == {
        "label": "Spark icon",
        "href": "/materials/7",
    }
    assert frame._up(None) is None
    assert frame._up(("Elsewhere", "https://example.org/")) is None


def test_the_start_page_is_current_only_on_itself(studio):
    side = _side(studio.get("/").text)
    assert '<a href="/" aria-current="page">Overview</a>' in side
    assert side.count('aria-current="page"') == 1


def test_a_group_link_shows_to_its_group(studio, signed_in):
    headers = signed_in | {"X-Auth-Request-Groups": "staff,admins"}
    side = _side(studio.get("/", headers=headers).text)
    assert '<p class="np-group">Admin</p>' in side and ">Settings</a>" in side


def test_the_language_follows_the_installation(studio, monkeypatch):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    html = studio.get("/posts").text
    assert "<title>Beiträge · Studio</title>" in html
    assert '<p class="np-group">Erstellen</p>' in html


def test_run_time_children(studio):
    @platform.nav_children("/posts", list_id="recent-posts")
    def recent(request):
        return [("First", "/posts/1"), {"label": "Second", "href": "/posts/2"}, "junk"]

    side = _side(studio.get("/posts/2").text)
    assert '<ul class="np-sub" id="recent-posts">' in side
    assert '<a href="/posts/1">First</a>' in side
    assert '<a href="/posts/2" aria-current="page">Second</a>' in side
    # The child is the current one, not its parent.
    assert '<a href="/posts">Posts</a>' in side


def test_one_page_needs_no_side_bar():
    page = appconfig.Page("/", "overview", "page")
    assert frame.build_nav([page], [], None, "/") == []


def test_the_layouts(studio):
    empty = studio.get("/posts").text
    assert 'data-np-layout="list"' in empty and 'class="np-empty"' in empty
    assert '<a class="button" href="/posts/new">New post</a>' in empty
    form = studio.get("/posts/new").text
    assert 'data-np-layout="form"' in form and 'class="np-error-summary"' in form
    assert '<button type="submit">Save</button>' in form
    assert '<a class="button secondary" href="/posts">Cancel</a>' in form
    detail = studio.get("/posts/7").text
    assert 'data-np-layout="detail"' in detail and '<dl class="np-facts">' in detail
    assert 'class="np-actions"' not in detail  # an empty block leaves no trace
    page = studio.get("/").text
    assert 'data-np-layout="page"' in page and "<h1>Overview</h1>" in page


# --- front ends inside the frame ----------------------------------------------------


@pytest.fixture
def front(tmp_path, monkeypatch):
    toml = tmp_path / "app.toml"
    toml.write_text(APP_TOML)
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(toml))
    ui = tmp_path / "ui"
    (ui / "assets").mkdir(parents=True)
    (ui / "index.html").write_text(
        "<!doctype html><html><head><meta charset='utf-8'><title>Vite</title>"
        '<script type="module" crossorigin src="/ui/assets/main.js"></script>'
        '<link rel="stylesheet" href="/ui/assets/main.css">'
        '<link rel="stylesheet" href="/_brand/tokens.css"></head>'
        '<body><div id="root"></div></body></html>'
    )
    (ui / "about.html").write_text("<html><body><p id='about'>About</p></body></html>")
    (ui / "assets" / "main.js").write_text("console.log(1)")
    app = FastAPI()
    platform.setup(app, config=appconfig.load(toml), log_json=False)
    platform.front_end(app, "/ui", ui, words=WORDS)
    return TestClient(app)


def test_a_front_end_mounts_inside_the_frame(front):
    for path in ("/ui", "/ui/", "/ui/projects/3"):
        html = front.get(path).text
        assert '<header class="np-bar"' in html, path
        head = html[: html.index("</head>")]
        assert '<script type="module" crossorigin src="/ui/assets/main.js"></script>' in head
        main = html[html.index("<main") : html.index("</main>")]
        assert '<div id="root"></div>' in main
        assert "<title>Vite</title>" not in html
        assert html.count('href="/_brand/tokens.css"') == 1  # base.html's, not twice
    assert front.get("/ui/assets/main.js").text == "console.log(1)"


def test_an_exported_page_gets_the_shell(front):
    html = front.get("/ui/about.html").text
    assert '<header class="np-bar"' in html and "<p id='about'>About</p>" in html


def test_a_front_end_never_serves_outside_its_folder(front):
    assert front.get("/ui/missing.js").status_code == 404
    assert front.get("/ui/..%2Fapp.toml").status_code == 404


# --- the checks (D316: warnings) ----------------------------------------------------


def _app(tmp_path: Path, toml: str, main: str, words: dict | None = None, pages=None) -> Path:
    (tmp_path / "app" / "templates").mkdir(parents=True)
    (tmp_path / "app.toml").write_text(toml)
    (tmp_path / "app" / "main.py").write_text(textwrap.dedent(main))
    (tmp_path / "app" / "words.py").write_text(f"WORDS = {words or WORDS!r}\n")
    for name, text in (pages or {}).items():
        (tmp_path / "app" / "templates" / name).write_text(text)
    return tmp_path


MAIN = """
    from fastapi import FastAPI
    app = FastAPI()

    @app.get("/")
    def overview(request):
        return render(request, "overview.html")

    @app.get("/posts")
    def posts(request):
        return render(request, "posts.html")

    @app.get("/posts/new")
    def new_post(request):
        return render(request, "new_post.html")

    @app.get("/posts/{post_id}")
    def post(request, post_id: int):
        return render(request, "post.html")

    @app.get("/settings")
    def settings(request):
        return render(request, "overview.html")

    @app.get("/healthz")
    def health():
        return {"ok": True}
"""


def _findings(folder: Path) -> list[str]:
    return [str(f) for f in uxcheck.frame_findings(folder, appconfig.load(folder / "app.toml"))]


def test_an_app_on_the_frame_has_no_findings(tmp_path):
    pages = {p.name: p.read_text() for p in PAGES.glob("*.html")}
    folder = _app(tmp_path, APP_TOML, MAIN, pages=pages)
    assert _findings(folder) == []


def test_an_app_without_pages(tmp_path):
    toml = APP_TOML.split("[nav]")[0]
    folder = _app(tmp_path, toml, MAIN)
    assert any(f.startswith("app.toml: S1 no [[pages]]") for f in _findings(folder))


def test_routes_and_pages_must_agree(tmp_path):
    main = MAIN.replace('"/settings"', '"/admin"')
    folder = _app(tmp_path, APP_TOML, main)
    found = _findings(folder)
    assert any("S2 the route /admin draws a page that is not in [[pages]]" in f for f in found)
    assert any("S2 pages /settings: no route answers it" in f for f in found)
    assert not any("/healthz" in f for f in found)  # draws no page


def test_words_in_both_languages(tmp_path):
    words = {"en": dict(WORDS["en"]), "de": dict(WORDS["de"])}
    del words["de"]["posts"]
    folder = _app(tmp_path, APP_TOML, MAIN, words=words)
    assert any(
        "S3 pages /posts: the word 'posts' is not in WORDS de" in f for f in _findings(folder)
    )


def test_a_page_extends_its_layout(tmp_path):
    pages = {
        "posts.html": '{% extends "nexpatch/base.html" %}',
        "post.html": '{% extends "mine.html" %}',
        "mine.html": '{% extends "nexpatch/layouts/detail.html" %}',
    }
    found = _findings(_app(tmp_path, APP_TOML, MAIN, pages=pages))
    assert any("app/templates/posts.html: S4 pages /posts has layout 'list'" in f for f in found), (
        found
    )
    assert not any("post.html: S4" in f for f in found)  # through another page


def test_no_frame_of_its_own(tmp_path):
    main = MAIN + "\nNAV = app_nav = []\n"
    pages = {"overview.html": '{% extends "nexpatch/base.html" %}<footer>x</footer>'}
    folder = _app(tmp_path, APP_TOML, main, pages=pages)
    (folder / "web").mkdir()
    (folder / "web" / "shell.tsx").write_text("export const S = () => <header>x</header>;")
    found = _findings(folder)
    assert any("app/main.py: S5 navigation in code" in f for f in found)
    assert any("app/templates/overview.html: S5" in f for f in found)
    assert any("web/shell.tsx: S5 <header> of its own" in f for f in found)


def test_no_page_inside_a_page(tmp_path):
    pages = {
        "overview.html": '{% extends "nexpatch/base.html" %}'
        '<iframe src="/_brand/guide.html" title="Guide"></iframe>',
        "posts.html": '{% extends "nexpatch/layouts/list.html" %}'
        '<object data="report.pdf"></object><iframe src="{{ preview_url }}"></iframe>'
        '{# <iframe src="/old"></iframe> #}',
    }
    folder = _app(tmp_path, APP_TOML, MAIN, pages=pages)
    (folder / "web").mkdir()
    (folder / "web" / "help.tsx").write_text('export const H = () => <iframe src="help" />;')
    found = _findings(folder)
    assert any(
        "app/templates/overview.html: S6 <iframe> of /_brand/guide.html" in f for f in found
    ), found
    assert any("web/help.tsx: S6 <iframe> of help" in f for f in found), found
    # A file (a PDF), a src the page fills in, and a comment are no pages.
    assert not any("posts.html: S6" in f for f in found)


def test_the_frame_keeps_its_width(tmp_path):
    pages = {
        "overview.html": '{% extends "nexpatch/base.html" %}'
        "{% block main_more %} full{% endblock %}",
        "posts.html": '{% extends "nexpatch/layouts/list.html" %}'
        "{% block main_more %} calm{% endblock %}",
    }
    folder = _app(tmp_path, APP_TOML, MAIN, pages=pages)
    (folder / "app" / "static").mkdir(parents=True, exist_ok=True)
    (folder / "app" / "static" / "style.css").write_text(
        "main.np-with-side.full { max-width: none; }\n"
        "main table, .np-page { max-width: 40rem; }\n"
        ".calm { color: var(--np-muted); }\n"
        "@media print { main { max-width: none; } }\n"
        "@media (max-width: 860px) { .np-layout { grid-template-columns: 1fr; } }\n"
    )
    found = _findings(folder)
    s7 = [f for f in found if " S7 " in f]
    assert any("main.np-with-side.full { max-width: … }" in f for f in s7), s7
    assert any(".np-layout { grid-template-columns: … }" in f for f in s7), s7
    assert any(
        "app/templates/overview.html: S7 block main_more/main_class adds 'full'" in f for f in s7
    )
    # A table inside main, the page column, a class for colour, print: fine.
    assert not any("main table" in f or "posts.html" in f for f in s7), s7
    assert len(s7) == 3, s7


def test_check_reports_them_as_warnings(tmp_path, capsys):
    toml = APP_TOML.split("[nav]")[0]
    folder = _app(tmp_path, toml, MAIN)
    problems, notes = cli.check_folder(folder)
    assert any("warning: UX app.toml: S1" in n and "2027-02-01" in n for n in notes)
    assert not any("S1" in p for p in problems)


# --- page add and the labels ---------------------------------------------------------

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


def test_page_add_writes_the_declared_page(tmp_path):
    toml = APP_TOML.split("[nav]")[0]
    (tmp_path / "app").mkdir()
    (tmp_path / "app.toml").write_text(toml)
    (tmp_path / "app" / "main.py").write_text(ADD_MAIN)
    (tmp_path / "app" / "words.py").write_text(ADD_WORDS)
    assert (
        cli.main(
            [
                "page",
                "add",
                "/posts",
                "--layout",
                "list",
                "--words",
                "posts",
                "--group",
                "make",
                "--dir",
                str(tmp_path),
            ]
        )
        == 0
    )
    assert (
        cli.main(
            [
                "page",
                "add",
                "/posts/{post_id}",
                "--layout",
                "detail",
                "--words",
                "post",
                "--dir",
                str(tmp_path),
            ]
        )
        == 0
    )
    cfg = appconfig.load(tmp_path / "app.toml")
    assert [(p.path, p.layout, p.group, p.nav) for p in cfg.pages] == [
        ("/posts", "list", "make", True),
        ("/posts/{post_id}", "detail", "", False),
    ]
    assert cfg.nav_groups == ("make",)
    main = (tmp_path / "app" / "main.py").read_text()
    assert '@app.get("/posts", response_class=HTMLResponse)' in main
    assert 'return render(request, "post.html", post_id=post_id)' in main
    assert "def post(request: Request, post_id: str)" in main
    words = uxcheck._app_words(tmp_path)
    assert words["de"]["posts"] == "Posts" and words["en"]["make"] == "Make"
    template = (tmp_path / "app" / "templates" / "posts.html").read_text()
    assert template.startswith('{% extends "nexpatch/layouts/list.html" %}')
    assert (tmp_path / "tests" / "test_page_posts.py").is_file()
    assert [f for f in _findings(tmp_path) if " S" in f and "S1" not in f] == []
    # Never twice, never over a file.
    before = (tmp_path / "app.toml").read_text()
    assert (
        cli.main(
            [
                "page",
                "add",
                "/posts",
                "--layout",
                "list",
                "--words",
                "posts",
                "--dir",
                str(tmp_path),
            ]
        )
        == 1
    )
    assert (tmp_path / "app.toml").read_text() == before


def test_page_add_refuses_a_contract_2_app(tmp_path):
    toml = APP_TOML.split("[nav]")[0].replace("contract = 3", "contract = 2")
    toml = toml.replace('review_by = "2027-06-01"\n', "").replace("[data]\npersonal = false\n", "")
    (tmp_path / "app.toml").write_text(toml)
    assert (
        cli.main(["page", "add", "/x", "--layout", "page", "--words", "x", "--dir", str(tmp_path)])
        == 1
    )


def test_the_kit_labels(tmp_path, monkeypatch, capsys):
    folder = _app(tmp_path, APP_TOML.split("[nav]")[0], MAIN)
    monkeypatch.chdir(folder)
    assert cli.main(["labels", "--kit"]) == 0
    out = dict(line.split("=", 1) for line in capsys.readouterr().out.split())
    assert out["ai.nexpatch.app.kit"] == __import__("nexpatch_app").__version__
    assert int(out["ai.nexpatch.app.warnings"]) >= 1


# --- the contract ------------------------------------------------------------------


@pytest.mark.parametrize(
    "change, message",
    [
        ({"pages": [{"path": "/x", "words": "x"}]}, "layout"),
        ({"pages": [{"path": "x", "words": "x", "layout": "page"}]}, "path"),
        ({"pages": [{"path": "/_app/x", "words": "x", "layout": "page"}]}, "platform"),
        ({"pages": [{"path": "/p/{id}", "words": "x", "layout": "detail"}]}, "nav = false"),
        ({"pages": [{"path": "/x", "words": "x", "layout": "page", "group": "g"}]}, "group"),
        ({"nav": {"groups": ["a"]}}, "without"),
        (
            {"pages": [{"path": "/x", "words": "x", "layout": "page"}] * 2},
            "more than once",
        ),
        ({"pages": [{"path": "/x", "words": "x", "layout": "page", "route": "y"}]}, "unknown"),
    ],
)
def test_pages_rules(change, message):
    with pytest.raises(appconfig.AppTomlError, match=message):
        appconfig.parse(MINIMAL_V3 | change)


def test_pages_are_contract_3s():
    data = {k: v for k, v in MINIMAL_V3.items() if k not in ("review_by", "data")}
    data |= {"contract": 2, "pages": [{"path": "/", "words": "x", "layout": "page"}]}
    with pytest.raises(appconfig.AppTomlError, match="contract 3"):
        appconfig.parse(data)


def test_a_page_matches_its_paths():
    page = appconfig.Page("/posts/{id}", "post", "detail", nav=False)
    assert page.matches("/posts/42") and not page.matches("/posts") and not page.matches("/posts/")
    assert appconfig.Page("/", "o", "page").matches("/")
    assert page.pattern == "/posts/{}"


def test_a_briefing_app_declares_its_today_page(tmp_path):
    """briefing.mount draws the page; its words are the engine's (no app words)."""
    toml = APP_TOML.split("[nav]")[0] + '[[pages]]\npath = "/"\nwords = "today"\nlayout = "page"\n'
    main = """
        from nexpatch_app import briefing
        briefing.mount(app, WEEK, templates=templates)
    """
    folder = _app(tmp_path, toml, main, words={"de": {}, "en": {}})
    assert _findings(folder) == []


def test_a_front_end_is_a_page_once_the_app_has_one(tmp_path):
    main = MAIN + '\n    if UI.is_dir():\n        platform.front_end(app, "/ui", UI)\n'
    folder = _app(tmp_path, APP_TOML, main)
    assert not any("/ui" in f for f in _findings(folder))  # no front end in the repository
    (folder / "frontend").mkdir()
    (folder / "frontend" / "package.json").write_text("{}")
    assert any("S2 the route /ui draws a page" in f for f in _findings(folder))


def test_the_shell_keeps_its_place_against_an_apps_css():
    """An app's own `details { margin: … }` must not move the Apps menu (Studio,
    2026-12-17): the shell resets its menus and centres the bar's items."""
    css = (design.KIT_DIR / "shell.css").read_text()
    assert re.search(r"\.np-bar details,\s*\.np-bar summary \{\s*margin: 0;\s*padding: 0;", css)
    nav = css[css.index(".np-nav,\n.np-lang {") :]
    assert "align-items: center;" in nav[: nav.index("}")]


# --- the frame's width and the guide's section header (plan 051, D364, D365) ---------


def test_the_frame_has_one_width_for_bar_pages_and_footer():
    """One token for the top bar, an app's pages and the footer, so they line
    up; the whole window up to 1920 px (D364), an installation may set it."""
    shell = (design.KIT_DIR / "shell.css").read_text()
    app = (design.KIT_DIR / "app.css").read_text()
    assert "1040px" not in shell and "1040px" not in app
    wrap = shell[shell.index(".np-bar .np-wrap,\n.np-foot .np-wrap {") :]
    assert "max-width: var(--np-frame, 1920px);" in wrap[: wrap.index("}")]
    side = shell[shell.index("main.np-with-side {") :]
    assert "max-width: var(--np-frame, 1920px);" in side[: side.index("}")]
    assert "main.wide { max-width: var(--np-frame, 1920px); }" in app


def test_text_keeps_a_measure_and_a_form_its_width():
    app = (design.KIT_DIR / "app.css").read_text()
    assert ".np-page p { max-width: 72ch; }" in app
    assert '.np-head[data-np-layout="form"] ~ * { max-width: 46rem; }' in app
    # Nothing stretches across a 1920 px frame: tables size to their columns,
    # an empty state stays a note, parts go side by side in .np-grid.
    assert ".np-page table { width: auto; min-width: min(100%, 48rem); max-width: 100%; }" in app
    assert ".np-page .np-empty, .np-page .np-error-summary { max-width: 46rem; }" in app
    grid = app[app.index(".np-grid {") :]
    assert "repeat(auto-fit, minmax(min(100%, 20rem), 1fr))" in grid[: grid.index("}")]
    # Pages without a side bar (contract 2) keep their reading width.
    main = app[app.index("main {") :]
    assert "max-width: 46rem;" in main[: main.index("}")]


def test_the_glow_is_strong_enough_for_the_glass():
    """D400: about 30 %, so the glass blurs something (the guide's 13, 10 and
    8 % read as white boxes on white)."""
    # Defined once in glass.css, for apps and platform pages (2026-12-20).
    glass = (design.KIT_DIR / "glass.css").read_text()
    glow = glass[glass.index("--kit-page-glow:") :]
    glow = glow[: glow.index(";")]
    strengths = re.findall(r"var\(--np-glow-(\d)\) (\d+)%", glow)
    assert strengths == [("1", "34"), ("2", "30"), ("3", "28")]
    body = (design.KIT_DIR / "app.css").read_text()
    body = body[body.index("body {") :]
    assert "background: var(--kit-page-glow);" in body[: body.index("}")]


def test_a_section_head_as_the_guide_draws_it():
    env = design.templates(PAGES, app_words=WORDS).env
    page = env.from_string(
        '{% from "nexpatch/ui.html" import section_head with context %}'
        '{{ section_head("Scenes", "What is on screen, scene by scene.", id="scenes") }}'
        '{% call section_head("Posts") %}<a class="button" href="/posts/new">New</a>{% endcall %}'
        '{{ section_head("Plain") }}'
    ).render(say={})
    first, second, third = page.split('<div class="np-section-head"')[1:]
    assert first.startswith(' id="scenes">') and "<h2>Scenes</h2>" in first
    assert "<p>What is on screen, scene by scene.</p>" in first and "np-actions" not in first
    assert '<div class="np-actions"><a class="button" href="/posts/new">New</a></div>' in second
    assert "<p>" not in second
    assert "np-section-text" not in third
    css = (design.KIT_DIR / "app.css").read_text()
    head = css[css.index(".np-section-head {") :]
    assert "grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);" in head[: head.index("}")]
    assert design.css_problems(css, "app.css") == []
