import base64
import re
import runpy
from pathlib import Path
from xml.etree import ElementTree

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import config as appconfig
from nexpatch_app import design, platform
from tests.test_config import CONTAINER

ROOT = Path(__file__).resolve().parent.parent
# A colour value: #rgb(a), #rrggbb(aa), rgb()/hsl()/hwb()/lab()/oklch() and the like.
COLOUR = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\b(rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(|"
    r":\s*(white|black|red|blue|green|orange|gray|grey)\b",
    re.I,
)


def test_the_fallback_tokens_are_generated_and_current():
    """src/nexpatch_app/brand/tokens.css is infra's tokens.css.j2 rendered with
    brand-template's neutral [brand] (D213, D445): fails when someone edits it by hand or
    changes a source without running scripts/gen_tokens.py."""
    gen = runpy.run_path(str(ROOT / "scripts" / "gen_tokens.py"))
    assert (design.BRAND_DIR / "tokens.css").read_text() == gen["render"](), (
        "tokens.css is stale: python scripts/gen_tokens.py"
    )
    assert gen["main"](["--check"]) == 0


def test_the_fallback_tokens_carry_the_motion_tokens():
    """Plan 048 (D338): the fallback has infra's --np-motion-* tokens too, per
    video format under [data-np-format]."""
    css = (design.BRAND_DIR / "tokens.css").read_text()
    for name in ("ease-out", "duration-medium", "stagger", "blur"):
        assert f"--np-motion-{name}:" in css
    for fmt in ("16x9", "9x16", "1x1", "4x5"):
        assert f'[data-np-format="{fmt}"]' in css


@pytest.mark.parametrize(
    "path",
    sorted(
        p
        for p in [*design.KIT_DIR.iterdir(), *design.TEMPLATES_DIR.rglob("*.html")]
        if p.suffix in (".css", ".js", ".html")
    ),
    ids=lambda p: p.name,
)
def test_the_kit_has_no_colour_values(path):
    """D213: colours come only from the brand's --np-* tokens."""
    text = re.sub(r"/\*.*?\*/", "", path.read_text(), flags=re.S)
    assert not COLOUR.search(text), f"{path.name}: {COLOUR.search(text).group(0)}"


# The frame's layout tokens (plan 051, D364): not in the brand's tokens.css;
# every use carries the kit's default, and an installation may set them.
LAYOUT_TOKENS = {"--np-frame", "--np-gutter"}


def test_the_kit_uses_only_brand_tokens():
    css = ""
    for name in ("app.css", "shell.css", "view.css", "agent.css", "look.css", "glass.css"):
        css += (design.KIT_DIR / name).read_text()
    used = set(re.findall(r"var\((--[a-z0-9-]+)", css))
    defined = set(re.findall(r"(--np-[a-z0-9-]+):", (design.BRAND_DIR / "tokens.css").read_text()))
    # The kit's own helpers (look.css: --kit-tone, ...) are set in the kit's
    # CSS itself and never look like a brand token.
    own = {v for v in re.findall(r"(--[a-z0-9-]+)\s*:", css) if v.startswith("--kit-")}
    # ... and those glass.js sets (the pointer's light).
    own |= set(
        re.findall(r'setProperty\("(--kit-[a-z0-9-]+)"', (design.KIT_DIR / "glass.js").read_text())
    )
    assert used - own - LAYOUT_TOKENS <= defined, used - own - LAYOUT_TOKENS - defined
    for token in LAYOUT_TOKENS:
        uses = re.findall(rf"var\({token}(,?)", css)
        assert uses and all(uses), f"{token} without the kit's default"


@pytest.fixture
def client():
    cfg = appconfig.parse(CONTAINER)
    app = FastAPI()
    platform.setup(app, config=cfg)
    templates = design.templates(ROOT / "tests" / "pages")

    @app.get("/")
    def home(request: Request):
        return templates.TemplateResponse(
            request,
            "page.html",
            {"user": platform.current_user(request), "app_name": cfg.name, "app_title": cfg.title},
        )

    return TestClient(app)


def test_base_layout(client, signed_in):
    html = client.get("/", headers=signed_in).text
    # The brand first, then the kit's CSS.
    order = [
        html.index(p)
        for p in ("/_brand/tokens.css", "/_kit/shell.css", "/_kit/app.css", "/_kit/look.css")
    ]
    assert order == sorted(order)
    assert "Angebote" in html and "<h1>A page</h1>" in html
    assert 'title="anna@nexpatch.ai" aria-label="Your account">AN<' in html
    assert '<a class="np-home" href="/">' in html  # nothing set: the app's own start
    assert "/static/page.css" in html


def test_base_layout_escapes(client):
    html = client.get("/", headers={"X-Auth-Request-Email": "<b>x</b>"}).text
    assert "<b>x</b>" not in html


def test_shell_links_from_the_environment(monkeypatch):
    monkeypatch.setenv("NEXPATCH_HOME_URL", "https://home.client.example/")
    monkeypatch.setenv("NEXPATCH_ACCOUNT_URL", "https://id.client.example/account")
    assert design.shell() == {
        "home": "https://home.client.example/",
        "docs": "",
        "account": "https://id.client.example/account",
    }


def test_bundle_inlines_brand_kit_and_logos():
    html = (
        '<link rel="stylesheet" href="/_brand/tokens.css">'
        '<link rel="stylesheet" href="/_kit/app.css">'
        '<img src="/_brand/logo.svg"><script src="/_kit/send.js"></script>'
    )
    out = design.bundle(html)
    assert "--np-page:" in out
    assert "@font-face" not in out
    assert 'src="data:image/svg+xml;base64,' in out
    assert "NexPatchSend" in out
    assert '="/_' not in out


def test_bundle_takes_an_installations_brand(tmp_path):
    (tmp_path / "tokens.css").write_text(":root { --np-page: teal-of-the-client; }")
    (tmp_path / "logo.svg").write_text("<svg><!-- the client's --></svg>")
    page = '<link rel="stylesheet" href="/_brand/tokens.css"><img src="/_brand/logo.svg">'
    out = design.bundle(page, title="Offers", brand=tmp_path)
    assert "teal-of-the-client" in out
    logo = base64.b64decode(re.search(r"base64,([^\"]+)", out).group(1)).decode()
    assert "the client's" in logo and "Offers" not in logo
    with pytest.raises(FileNotFoundError):
        design.bundle('<img src="/_brand/icon.svg">', brand=tmp_path)


# --- without a brand kit an app is neutral (infra plan 061, D445) ---------------


def _svg_text(svg: str) -> str:
    root = ElementTree.fromstring(svg)  # noqa: S314 - our own SVG
    return "".join(root.itertext()).strip()


def test_without_a_brand_an_app_shows_nothing_of_nexpatch(client, signed_in, monkeypatch):
    for name in ("HOME_URL", "DOCS_URL", "ACCOUNT_URL", "BRAND_NAME", "APPS"):
        monkeypatch.delenv(f"NEXPATCH_{name}", raising=False)
    person = {"X-Auth-Request-Email": "ada@client.example"}
    seen = re.sub(r"<!--.*?-->", "", client.get("/", headers=person).text, flags=re.S)
    seen += (
        "".join(
            client.get(f"/_brand/{name}").text
            for name in (*design.MARKS, "tokens.css", "fonts.css")
        )
        .replace("NexPatch/app-kit", "")
        .replace("NexPatch/infra", "")
        .replace("NexPatch/brand-template", "")
    )
    assert "NexPatch" not in seen and "nexpatch.ai" not in seen
    for value in ("#932d09", "#ffb59e", "#EA4D20", "#ff571a", "Space Grotesk", "Inter"):
        assert value.lower() not in seen.lower()


def test_the_fallback_logo_is_the_apps_title(client):
    for name in ("logo.svg", "logo-dark.svg"):
        answer = client.get(f"/_brand/{name}")
        assert answer.headers["content-type"].startswith("image/svg+xml")
        assert _svg_text(answer.text) == "Angebote"
    assert client.get("/_brand/logo.svg").text != client.get("/_brand/logo-dark.svg").text
    assert _svg_text(client.get("/_brand/icon.svg").text) == "A"
    assert client.head("/_brand/logo.svg").status_code == 200
    assert client.get("/_brand/nope.svg").status_code == 404


def test_the_fallback_brand_adds_no_route_to_the_app():
    """An app may list its own routes (Studio checks that each has a role)."""
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(CONTAINER))
    under = [r.path for r in app.routes if r.path.startswith("/_brand")]
    assert under == ["/_brand"]


@pytest.mark.parametrize(
    ("title", "logo", "icon"),
    [
        ('<b>"R&D"</b>', '<b>"R&D"</b>', "B"),
        ("  übersicht\n Köln ", "übersicht Köln", "Ü"),
        ("", "App", "A"),
        ("A title that is far too long for a bar", "A title that is far too lon…", "A"),
    ],
)
def test_the_fallback_marks_are_well_formed_for_any_title(title, logo, icon):
    assert _svg_text(design.fallback_mark("logo.svg", title)) == logo
    assert _svg_text(design.fallback_mark("icon.svg", title)) == icon


def test_there_is_no_other_mark():
    with pytest.raises(FileNotFoundError):
        design.fallback_mark("tokens.css", "x")


def test_kit_file_stays_in_its_folder():
    with pytest.raises(FileNotFoundError):
        design.kit_file("../config.py")
    with pytest.raises(FileNotFoundError):
        design.kit_file("nope.css", "_brand")


def test_base_layout_loads_the_brand_fonts(client):
    html = client.get("/").text
    order = [html.index(p) for p in ("/_brand/tokens.css", "/_brand/fonts.css", "/_kit/app.css")]
    assert order == sorted(order)
    # The fallback answers too, with no font of its own (D445).
    fonts = client.get("/_brand/fonts.css")
    assert fonts.status_code == 200 and "@font-face" not in fonts.text
    assert "data-skin" not in html and "/skins/" not in html


@pytest.mark.parametrize("value", ["", "Bad Skin", "../x", "a" * 41, "<b>"])
def test_a_skin_name_that_is_not_one_is_ignored(monkeypatch, value):
    monkeypatch.setenv("NEXPATCH_SKIN", value)
    assert design.skin() == ""


def test_the_installation_chooses_a_skin(monkeypatch):
    monkeypatch.setenv("NEXPATCH_SKIN", "client-light")
    cfg = appconfig.parse(CONTAINER)
    app = FastAPI()
    platform.setup(app, config=cfg)
    templates = design.templates(ROOT / "tests" / "pages")

    @app.get("/")
    def home(request: Request):
        return templates.TemplateResponse(request, "page.html", {"app_name": cfg.name})

    html = TestClient(app).get("/").text
    assert '<html lang="en" data-skin="client-light"' in html
    skin = html.index('href="/_brand/skins/client-light.css"')
    assert html.index("/_brand/tokens.css") < skin < html.index("/_kit/app.css")


def test_the_kit_follows_the_style_guide():
    """Plan 035: corners from the tokens (D401: by size), headings and mono from theirs."""
    css = (design.KIT_DIR / "app.css").read_text()
    assert design.css_problems(css, "app.css") == []
    assert design.css_problems((design.KIT_DIR / "briefing.css").read_text(), "b") == []
    # The agent window draws AgenticOS's corners from its own measures (plan 057).
    agent_css = (design.KIT_DIR / "agent.css").read_text()
    assert design.css_problems(agent_css, "a", agent_window=True) == []
    assert any("corner 'var(--kit-ao-r-2xl)'" in p for p in design.css_problems(agent_css, "a"))
    assert "var(--np-font-heading" in css and "var(--np-font-mono" in css
    assert "text-transform: uppercase" in css
    assert "999px" not in css


@pytest.mark.parametrize(
    ("css", "found"),
    [
        (".a { color: #ff0000; }", "colour value"),
        (".a { background: rgba(0, 0, 0, 0.5); }", "colour value"),
        (".a { color: white; }", "colour value"),
        (".a { font-family: Arial, sans-serif; }", "font-family"),
        (".a { font: 600 14px Inter; }", "names a font"),
        ("@font-face { font-family: var(--np-font); src: url(x.woff2); }", "@font-face"),
        ("@import url(other.css);", "imports"),
        (".a { background: url(https://cdn.example/x.png); }", "imports"),
        (".a { border-radius: 999px; }", "corner"),
        (".a { border-top-left-radius: 8px; }", "corner"),
    ],
)
def test_app_css_that_breaks_the_style(css, found):
    problems = design.css_problems(css, "app/static/style.css")
    assert problems and found in problems[0], problems


@pytest.mark.parametrize(
    "css",
    [
        ".a { color: var(--np-accent); border-radius: var(--np-radius); }",
        ".a { font-family: var(--np-font-mono, ui-monospace, monospace); }",
        ".a { font: inherit; border-radius: 50%; }",
        "/* #ffffff in a comment is fine */ .a { border-radius: 0; }",
        ".a { background: color-mix(in srgb, var(--np-glow-1) 9%, transparent); }",
    ],
)
def test_app_css_in_the_style(css):
    assert design.css_problems(css, "x.css") == []


def _container(tmp_path, pages: dict[str, str], css: str = "") -> Path:
    for name, text in pages.items():
        path = tmp_path / "app" / "templates" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (tmp_path / "app" / "static").mkdir(parents=True, exist_ok=True)
    (tmp_path / "app" / "static" / "style.css").write_text(css)
    return tmp_path


def test_container_pages_extend_the_kit(tmp_path):
    folder = _container(
        tmp_path,
        {
            "layout.html": '{% extends "nexpatch/base.html" %}',
            "index.html": '{% extends "layout.html" %}{% block page %}x{% endblock %}',
            "parts/row.html": "<tr><td>{{ x }}</td></tr>",
            # A kit page that extends base: the job page of nexpatch_app.jobs.
            "job.html": '{% extends "nexpatch/job.html" %}{% block result %}x{% endblock %}',
        },
        ".a { color: var(--np-fg); }",
    )
    assert design.style_problems(folder, "container") == []


def test_container_pages_of_their_own_are_refused(tmp_path):
    folder = _container(
        tmp_path,
        {
            "own.html": "<!doctype html><html><body>x</body></html>",
            "other.html": '{% extends "something/else.html" %}',
            "styled.html": '{% extends "nexpatch/base.html" %}<style>.a{color:#fff}</style>',
            "bar.html": '{% extends "nexpatch/base.html" %}<header>My nav</header>',
        },
        ".a { border-radius: 12px; }",
    )
    problems = "\n".join(design.style_problems(folder, "container"))
    assert "app/static/style.css: corner" in problems
    assert "own.html: a page of its own" in problems
    assert "other.html: does not extend nexpatch/base.html" in problems
    assert "styled.html <style> 1: colour value" in problems
    assert "bar.html: a top bar of its own" in problems


def _render(monkeypatch, env: dict[str, str] | None = None, **context) -> str:
    for key, value in (env or {}).items():
        monkeypatch.setenv(key, value)
    cfg = appconfig.parse(CONTAINER)
    app = FastAPI()
    platform.setup(app, config=cfg)
    templates = design.templates(ROOT / "tests" / "pages")

    @app.get("/")
    def home(request: Request):
        return templates.TemplateResponse(
            request, "page.html", {"app_name": cfg.name, "app_title": "Offers", **context}
        )

    return TestClient(app).get("/").text


def test_the_shell_is_the_platforms(monkeypatch):
    """The same top bar and footer as home, docs and people (D133): Home,
    then the app as the current item (shell_version 2: Docs is in the
    footer only); the footer has the style guide."""
    html = _render(monkeypatch, {"NEXPATCH_DOCS_URL": "https://docs.client.example/"})
    top = html[html.index('<nav class="np-nav"') : html.index("</nav>")]
    order = [top.index(p) for p in (">Home<", 'aria-current="page">Offers<')]
    assert order == sorted(order) and ">Docs<" not in top
    foot = html[html.index('<footer class="np-foot">') :]
    assert ">Docs<" in foot
    assert '<a href="/_brand/guide.html">Brand kit</a>' in foot
    assert '<html lang="en"' in html
    assert "np-sidenav" not in html


def test_the_shell_speaks_the_installations_language(monkeypatch):
    html = _render(monkeypatch, {"NEXPATCH_LANGUAGE": "de", "NEXPATCH_DOCS_URL": "/d"})
    assert '<html lang="de"' in html
    for word in (">Start<", ">Doku<", ">Markenpaket<", 'aria-label="Hauptmenü"'):  # Doku: footer
        assert word in html
    assert design.WORDS["de"].keys() == design.WORDS["en"].keys()


def test_an_unknown_language_is_english(monkeypatch):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "<x>")
    assert design.language() == "en"


def test_the_apps_own_navigation_is_the_kits_side_bar(monkeypatch):
    nav = [
        design.NavGroup("", (design.NavItem("Overview", "/", "home"),)),
        design.NavGroup(
            "Brand <b>",
            (
                design.NavItem(
                    "Guide",
                    "/guide",
                    "guide",
                    children=(design.NavItem("Logo", "/guide#logo", data=(("chapter", "logo"),)),),
                    list_id="chapters",
                ),
                design.NavItem("guide.md", "/_brand/guide.md", external=True),
            ),
        ),
    ]
    html = _render(monkeypatch, app_nav=nav, nav_current="guide")
    assert '<main class="np-with-side">' in html
    assert '<nav class="np-sidenav" aria-label="Sections">' in html
    assert '<a href="/guide" aria-current="page">Guide</a>' in html
    assert '<a href="/">Overview</a>' in html
    assert '<ul class="np-sub" id="chapters">' in html
    assert '<a href="/guide#logo" data-chapter="logo">Logo</a>' in html
    assert 'target="_blank" rel="noopener">guide.md</a>' in html
    assert "Brand &lt;b&gt;" in html and "<b>" not in html
    assert html.count("<h1>A page</h1>") == 1


def test_the_initials_open_the_persons_menu(monkeypatch, signed_in):
    monkeypatch.setenv("NEXPATCH_ACCOUNT_URL", "https://id.example.org/realms/x/account")
    cfg = appconfig.parse(CONTAINER)
    app = FastAPI()
    platform.setup(app, config=cfg)
    templates = design.templates(ROOT / "tests" / "pages")

    @app.get("/")
    def home(request: Request):
        return templates.TemplateResponse(
            request, "page.html", {"user": platform.current_user(request), "app_name": "x"}
        )

    html = TestClient(app).get("/", headers=signed_in).text
    menu = html[html.index('<details class="np-menu">') : html.index("</details>")]
    assert '<summary class="np-avatar"' in menu and ">AN</summary>" in menu
    assert "anna@nexpatch.ai" in menu
    assert '<a href="https://id.example.org/realms/x/account">Your account</a>' in menu
    assert '<a class="np-menu-out" href="/oauth2/sign_out">Sign out</a>' in menu
    assert "<script" not in menu


MENU = [
    {"section": "apps", "title": "Nexana", "href": "https://nexana.example.org"},
    {
        "section": "custom",
        "title": "Offers",
        "href": "https://offers.apps.example.org/",
        "name": "offers",
        "groups": ["staff"],
    },
    {
        "section": "custom",
        "title": "Dev <b>",
        "href": "https://dev.apps.example.org/",
        "name": "dev",
        "groups": ["dev"],
    },
    {
        "section": "admin",
        "title": "Hosts",
        "href": "https://metrics.example.org",
        "groups": ["admins"],
    },
    {"section": "nope", "title": "X", "href": "https://x.example.org"},
    {"section": "apps", "title": "Bad", "href": "javascript:alert(1)"},
]


def _menu_page(monkeypatch, groups: str, language: str = "en") -> str:
    import json

    monkeypatch.setenv("NEXPATCH_APPS", json.dumps(MENU))
    monkeypatch.setenv("NEXPATCH_LANGUAGE", language)
    cfg = appconfig.parse(CONTAINER)
    app = FastAPI()
    platform.setup(app, config=cfg)
    templates = design.templates(ROOT / "tests" / "pages")

    @app.get("/")
    def home(request: Request):
        return templates.TemplateResponse(
            request,
            "page.html",
            {"user": platform.current_user(request), "app_name": "offers", "app_title": "Offers"},
        )

    headers = {"X-Auth-Request-User": "anna", "X-Auth-Request-Email": "anna@example.org"}
    return TestClient(app).get("/", headers=headers | {"X-Auth-Request-Groups": groups}).text


def test_the_apps_menu_lists_the_persons_tools(monkeypatch):
    """Home, then Apps: every tool of the person's groups in home's sections,
    the app itself marked; Docs moves into the menu."""
    html = _menu_page(monkeypatch, "staff")
    top = html[html.index('<nav class="np-nav"') : html.index('<div class="np-me">')]
    assert "<summary>Apps</summary>" in top
    assert top.index(">Home<") < top.index("<summary>Apps") < top.index('class="np-app"')
    assert '<a href="https://nexana.example.org">Nexana</a>' in top
    assert '<a href="https://offers.apps.example.org/" aria-current="page">Offers</a>' in top
    assert ">Custom apps<" in top and ">Apps<" in top
    assert "Hosts" not in top and "Dev &lt;b&gt;" not in top and ">Admin<" not in top
    assert "javascript:" not in html and ">X<" not in top
    assert ">Docs<" not in top and "<script" not in top


def test_the_apps_menu_follows_the_groups(monkeypatch):
    html = _menu_page(monkeypatch, "staff,dev,admins", "de")
    top = html[html.index('<nav class="np-nav"') : html.index('<div class="np-me">')]
    order = [top.index(w) for w in (">Apps<", ">Eigene Apps<", ">Verwaltung<")]
    assert order == sorted(order)
    assert "Dev &lt;b&gt;" in top and "<b>" not in top
    assert '<a href="https://metrics.example.org">Hosts</a>' in top


def test_no_menu_without_the_variable_or_a_person(monkeypatch):
    html = _render(monkeypatch)  # nobody signed in
    assert "np-apps" not in html
    assert ">Docs<" not in html  # no address for them: no link
    monkeypatch.setenv("NEXPATCH_APPS", "not json")
    assert design.apps_menu() == ()
    monkeypatch.setenv("NEXPATCH_APPS", '{"a": 1}')
    assert design.apps_menu() == ()
