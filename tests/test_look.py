"""The style guide's look in the kit (infra plan 051, D365, D367): [look] in
app.toml, NEXPATCH_LOOK from apphost, the parts of nexpatch/look.html and
/_kit/look.css, the Lucide sprite."""

import json
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import __version__, design, look, pages, platform
from nexpatch_app import config as appconfig
from tests.test_config import CONTAINER, CONTAINER_V3, LOOK_V3

ROOT = Path(__file__).resolve().parent.parent
KIT = design.KIT_DIR
FLOCK = {
    "src": "/_brand/artwork/bioai-flock.webp",
    "alt": "Silhouetted birds on pixelated branches",
    "credit": "Georgina Leeuwendal / Better Images of AI / Pandemonium (Stochastic Flock) / CC BY 4.0",
}


def _env(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(look.LOOK_ENV, raising=False)
    else:
        monkeypatch.setenv(look.LOOK_ENV, value if isinstance(value, str) else json.dumps(value))


def page(monkeypatch, language="en", nexpatch_look=None, **context):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", language)
    _env(monkeypatch, nexpatch_look)
    cfg = appconfig.parse(CONTAINER)
    templates = design.templates(ROOT / "tests" / "pages")
    app = FastAPI()
    platform.setup(app, config=cfg)

    @app.get("/")
    def home(request: Request):
        return pages.render(templates, request, "look.html", app_name="offers", **context)

    return TestClient(app).get("/").text


# --- NEXPATCH_LOOK -------------------------------------------------------------


def test_without_the_variable_there_is_no_picture_and_the_apps_density(monkeypatch):
    _env(monkeypatch, None)
    assert look.current() == {"artwork": None, "density": "comfortable"}
    assert look.current("compact") == {"artwork": None, "density": "compact"}


def test_apphost_gives_the_picture_its_alt_and_its_credit(monkeypatch):
    _env(monkeypatch, {"artwork": FLOCK, "density": "compact"})
    assert look.current("comfortable") == {"artwork": FLOCK, "density": "compact"}


@pytest.mark.parametrize(
    "artwork",
    [
        FLOCK | {"src": "https://example.org/a.webp"},
        FLOCK | {"src": "/_brand/artwork/../tokens.css"},
        FLOCK | {"src": "/_brand/artwork/a.svg"},
        FLOCK | {"src": '/_brand/artwork/a".webp'},
        FLOCK | {"credit": ""},
        FLOCK | {"alt": "x" * (look.ALT_MAX + 1)},
        {k: v for k, v in FLOCK.items() if k != "credit"},
        "flock",
        None,
    ],
)
def test_a_picture_that_breaks_the_shape_is_left_out(monkeypatch, artwork):
    _env(monkeypatch, {"artwork": artwork, "density": "loud"})
    assert look.current("compact") == {"artwork": None, "density": "compact"}


@pytest.mark.parametrize("value", ["", "not json", "[1, 2]", '"flock"'])
def test_a_variable_that_is_not_the_shape_is_ignored(monkeypatch, value):
    _env(monkeypatch, value)
    assert look.current() == {"artwork": None, "density": "comfortable"}


def test_the_density_comes_from_app_toml(monkeypatch, tmp_path):
    toml = tmp_path / "app.toml"
    toml.write_text(
        'contract = 3\nid = "app_7kq2m9x4tc"\nname = "angebote"\nkind = "container"\n'
        'template = "web"\nowner = "fabian"\nreview_by = "2027-06-01"\ntitle = "A"\n'
        'description = "B"\ndesign = "nexpatch/1"\n[data]\npersonal = false\n'
        '[look]\ndensity = "compact"\n'
    )
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(toml))
    assert look.app_density() == "compact"
    _env(monkeypatch, None)
    templates = design.templates(ROOT / "tests" / "pages")
    assert templates.env.globals["kit"]["look"]["density"] == "compact"
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(tmp_path / "none.toml"))
    assert look.app_density() == ""


# --- [look] in app.toml ----------------------------------------------------------


def test_look_in_app_toml_and_its_label():
    cfg = appconfig.parse(LOOK_V3)
    assert cfg.look == appconfig.Look(artwork="flock", density="compact")
    assert cfg.labels()["ai.nexpatch.app.look"] == "artwork=flock,density=compact"
    assert cfg.build_args()["APP_LOOK"] == "artwork=flock,density=compact"
    only = appconfig.parse(CONTAINER_V3 | {"look": {"artwork": "fish"}})
    assert only.labels()["ai.nexpatch.app.look"] == "artwork=fish"


def test_an_app_without_look_keeps_its_labels():
    cfg = appconfig.parse(CONTAINER_V3)
    assert cfg.look is None and "ai.nexpatch.app.look" not in cfg.labels()


def test_new_writes_the_look_back():
    from nexpatch_app import cli

    text = cli.app_toml(appconfig.parse(LOOK_V3))
    assert '[look]\nartwork = "flock"\ndensity = "compact"' in text
    import tomllib

    assert appconfig.parse(tomllib.loads(text)).look == appconfig.parse(LOOK_V3).look


# --- the parts -------------------------------------------------------------------


def test_every_page_loads_the_look_after_the_kits_css(monkeypatch):
    html = page(monkeypatch)
    assert html.index("/_kit/app.css") < html.index(f'href="/_kit/look.css?v={__version__}"')
    assert 'data-np-density="comfortable"' in html
    assert 'data-np-density="compact"' in page(monkeypatch, nexpatch_look={"density": "compact"})


def test_the_band_shows_the_installations_picture_with_its_credit(monkeypatch):
    html = page(monkeypatch, nexpatch_look={"artwork": FLOCK}, band="plain")
    band = re.search(r'<div class="np-band" data-np-band="picture">.*?</div>', html, re.S).group(0)
    assert f'<img src="{FLOCK["src"]}" alt="{FLOCK["alt"]}"' in band
    assert f'<p class="np-credit">{FLOCK["credit"]}</p>' in band
    assert '<span class="np-hex" aria-hidden="true"></span>' in band
    assert "np-band-panel" not in band


def test_without_a_picture_the_band_is_the_glow(monkeypatch):
    html = page(monkeypatch, band="plain")
    band = re.search(r'<div class="np-band" data-np-band="glow">.*?</div>', html, re.S).group(0)
    assert "<img" not in band and "np-credit" not in band


def test_the_bands_words_sit_on_glass_and_are_escaped(monkeypatch):
    html = page(monkeypatch, nexpatch_look={"artwork": FLOCK}, band="tall")
    assert '<div class="np-band np-band-tall" data-np-band="picture">' in html
    panel = re.search(r'<div class="np-band-panel">(.*?)</div>\s*</div>', html, re.S).group(1)
    assert '<p class="np-band-title">Hand over the routine.</p>' in panel
    assert "Posts made by Iris &lt;b&gt;." in panel
    assert '<a class="button secondary" href="/brand">Brand kit</a>' in panel


def test_icons_come_from_the_sprite_in_the_guides_tile(monkeypatch):
    html = page(monkeypatch)
    tiles = re.search(r'<p id="tiles">(.*?)</p>', html, re.S).group(1)
    assert '<span class="np-icon-tile"><svg class="np-icon" aria-hidden="true"' in tiles
    assert '<use href="/_kit/icons.svg#layout-template"></use>' in tiles
    # a label: the icon says something; a known tone colours it
    assert (
        '<span class="np-icon-tile" data-np-tone="needs"><svg class="np-icon" role="img" aria-label="Needs you"'
        in tiles
    )
    # an unknown name draws the hexagon; an unknown tone is quiet
    assert '<span class="np-icon-tile np-icon-tile-large"><svg' in tiles
    assert "#no-such-icon" not in tiles and "#hexagon" in tiles and "loud" not in tiles


def test_a_poster_is_the_picture_and_its_link(monkeypatch):
    html = page(monkeypatch)
    first = re.search(r'<article class="np-media".*?</article>', html, re.S).group(0)
    assert first.startswith(
        '<article class="np-media" data-np-state="needs_review" data-np-preview>'
    )
    assert '<a class="np-media-picture" href="/templates/teaser" data-np-ratio="9x16">' in first
    assert '<img src="/templates/teaser/preview.png" alt="" loading="lazy"' in first
    assert '<h3 class="np-media-title">Agent team teaser</h3>' in first
    assert '<p class="np-media-meta">Video · 15 to 20 seconds</p>' in first
    assert '<div class="np-media-more"><a class="button secondary"' in first.replace(
        "\n", ""
    ).replace("  ", "")


def test_a_video_previews_only_when_asked(monkeypatch):
    html = page(monkeypatch)
    video = re.search(r"<video [^>]*>", html).group(0)
    for attribute in ("muted", "loop", "playsinline", 'preload="none"', 'aria-hidden="true"'):
        assert attribute in video
    assert "autoplay" not in html
    assert html.count('<script type="module" src="/_kit/look.js"></script>') == 1
    assert ">Video</span>" in html and ">Video</span>" in page(monkeypatch, "de")
    script = (KIT / "look.js").read_text()
    assert "prefers-reduced-motion: reduce" in script and "autoplay" not in script
    assert ".innerHTML" not in script


def test_a_poster_without_a_picture_shows_the_glow_and_its_icon(monkeypatch):
    html = page(monkeypatch)
    second = re.findall(r'<article class="np-media".*?</article>', html, re.S)[1]
    assert '<div class="np-media-picture" data-np-ratio="4x5">' in second  # no link, a known ratio
    assert "<img" not in second and '<span class="np-hex" aria-hidden="true"></span>' in second
    assert "#layout-template" in second and "np-media-more" not in second


def test_an_empty_state_can_carry_an_icon(monkeypatch):
    html = page(monkeypatch)
    assert re.search(
        r'<div class="np-empty"><span class="np-icon-tile">.*?#inbox.*?</span>\s*<p>Nothing waits.</p>',
        html,
        re.S,
    )


# --- the files -------------------------------------------------------------------


def test_the_sprite_holds_exactly_the_kits_icons():
    text = look.SPRITE.read_text()
    assert look.sprite_names(text) == look.ICONS
    assert len(set(look.ICONS)) == len(look.ICONS)
    assert all(look.ICON_RE.match(n) for n in look.ICONS)
    # Only shapes: line, width and colour come from look.css (.np-icon).
    symbols = re.findall(r"<symbol [^>]*>(.*?)</symbol>", text, re.S)
    assert len(symbols) == len(look.ICONS)
    assert all(s and not re.search(r"stroke|fill|class=|style=", s) for s in symbols)
    assert text.count('viewBox="0 0 24 24"') == len(look.ICONS)


def test_lucides_licence_ships_with_the_icons():
    licence = (KIT / "icons-lucide-LICENSE.txt").read_text()
    assert licence.startswith("ISC License") and "Lucide" in licence
    assert "Lucide" in look.SPRITE.read_text().split("-->")[0]


def test_the_kit_serves_the_look(monkeypatch):
    cfg = appconfig.parse(CONTAINER)
    app = FastAPI()
    platform.setup(app, config=cfg)
    client = TestClient(app)
    for name in ("look.css", "look.js", "icons.svg", "hex.svg"):
        assert client.get(f"/_kit/{name}").status_code == 200, name


def test_the_look_is_calm():
    """UX L6: nothing moves on its own; a video only on the person's hover or
    focus, and never with reduced motion."""
    css = (KIT / "look.css").read_text()
    assert "@keyframes" not in css and "animation" not in css
    assert "@media (prefers-reduced-motion: reduce)" in css
    reduced = css.split("@media (prefers-reduced-motion: reduce)")[1]
    assert "video { display: none; }" in reduced


def test_the_look_has_no_colour_of_its_own():
    css = (KIT / "look.css").read_text()
    assert design.css_problems(css, "look.css") == []
    hex_svg = (KIT / "hex.svg").read_text()
    assert 'stroke="currentColor"' in hex_svg and "#" not in hex_svg.split("<path")[1]


def test_new_shows_where_the_picture_is_chosen():
    """A template knows no installation's pictures: [look] density alone gets
    a commented artwork line (stream G)."""
    from nexpatch_app import cli

    text = cli.app_toml(appconfig.parse(CONTAINER_V3 | {"look": {"density": "comfortable"}}))
    assert '[look]\n# artwork = "bioai-flock"' in text and 'density = "comfortable"' in text


def test_new_takes_the_look_from_the_templates_layers(tmp_path, monkeypatch, app_templates):
    import shutil

    from nexpatch_app import cli

    root = tmp_path / "app-template"
    shutil.copytree(app_templates, root)
    monkeypatch.setenv("NEXPATCH_APP_TEMPLATES", str(root))
    manifest = cli.load_manifest(root)
    layer = root / manifest.templates["web"].layers[-1] / cli.PAGES_FILE
    layer.write_text(
        (layer.read_text() if layer.is_file() else "") + '\n[look]\ndensity = "compact"\n'
    )
    assert cli.template_pages(manifest, "web")["look"] == {"density": "compact"}


# --- the side bar's icons ----------------------------------------------------------


def _side(shell, items):
    from jinja2 import Environment, FileSystemLoader

    env = Environment(loader=FileSystemLoader(str(design.TEMPLATES_DIR)), autoescape=True)
    macros = env.get_template("nexpatch/shell.html").module
    return str(macros.side(shell, {"nav": [{"label": "", "items": items}]}))


def test_the_side_bar_draws_a_pages_icon_in_the_tile(monkeypatch):
    shell = design.shell_context(())
    assert shell["icons"] == "/_kit/icons.svg" and "layout-template" in shell["icon_names"]
    html = _side(
        shell,
        [
            {
                "label": "Templates",
                "href": "/templates",
                "current": True,
                "icon": "layout-template",
            },
            {"label": "Odd", "href": "/odd", "icon": "no-such-icon"},
            {"label": "Plain", "href": "/plain", "icon": ""},
        ],
    )
    assert (
        '<a href="/templates" aria-current="page"><span class="np-icon-tile np-side-icon">'
        '<svg class="np-icon" aria-hidden="true" focusable="false">'
        '<use href="/_kit/icons.svg#layout-template"></use></svg></span>Templates</a>'
    ) in html
    assert '#hexagon"></use></svg></span>Odd</a>' in html
    assert '<a href="/plain">Plain</a>' in html


def test_a_shell_without_the_sprite_draws_no_icon():
    """infra renders its own pages from the same shell.html without icons."""
    html = _side({"words": {}}, [{"label": "Docs", "href": "/docs", "icon": "book-open"}])
    assert '<a href="/docs">Docs</a>' in html and "np-icon" not in html


def test_in_a_gallery_the_media_card_is_the_card():
    css = (KIT / "look.css").read_text()
    rule = re.search(r"\.np-gallery > li:has\(> \.np-media\) \{(.*?)\}", css, re.S).group(1)
    for declaration in ("padding: 0", "background: none", "border: 0", "backdrop-filter: none"):
        assert declaration in rule
    # stream C's poster slot (.np-poster) and the media card never share a class
    assert (
        "np-poster" not in css
        and "np-poster" not in (design.TEMPLATES_DIR / "nexpatch" / "look.html").read_text()
    )
