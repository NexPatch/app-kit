import re
import runpy
from pathlib import Path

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
    site-nexpatch's [brand] (D213): fails when someone edits it by hand or
    changes a source without running scripts/gen_tokens.py."""
    gen = runpy.run_path(str(ROOT / "scripts" / "gen_tokens.py"))
    assert (design.BRAND_DIR / "tokens.css").read_text() == gen["render"](), (
        "tokens.css is stale: python scripts/gen_tokens.py"
    )
    assert gen["main"](["--check"]) == 0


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


def test_the_kit_uses_only_brand_tokens():
    used = set()
    for name in ("app.css", "shell.css"):
        used |= set(re.findall(r"var\((--[a-z-]+)", (design.KIT_DIR / name).read_text()))
    defined = set(re.findall(r"(--np-[a-z-]+):", (design.BRAND_DIR / "tokens.css").read_text()))
    assert used <= defined, used - defined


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
    order = [html.index(p) for p in ("/_brand/tokens.css", "/_kit/shell.css", "/_kit/app.css")]
    assert order == sorted(order)
    assert "Angebote" in html and "<h1>A page</h1>" in html
    assert 'title="anna@nexpatch.ai">AN<' in html
    assert 'href="https://home.nexpatch.ai/"' in html
    assert "/static/page.css" in html


def test_base_layout_escapes(client):
    html = client.get("/", headers={"X-Auth-Request-Email": "<b>x</b>"}).text
    assert "<b>x</b>" not in html


def test_shell_links_from_the_environment(monkeypatch):
    monkeypatch.setenv("NEXPATCH_HOME_URL", "https://home.client.example/")
    monkeypatch.setenv("NEXPATCH_ACCOUNT_URL", "https://id.client.example/account")
    assert design.shell() == {
        "home": "https://home.client.example/",
        "docs": "https://docs.nexpatch.ai/",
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


def test_kit_file_stays_in_its_folder():
    with pytest.raises(FileNotFoundError):
        design.kit_file("../config.py")
    with pytest.raises(FileNotFoundError):
        design.kit_file("nope.css", "_brand")
