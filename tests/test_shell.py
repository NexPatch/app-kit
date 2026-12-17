"""The platform's shell for a page the kit does not render (infra plan 042
step 8): GET /_kit/shell and /_kit/shell.js."""

import json

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import config as appconfig
from nexpatch_app import design, platform
from tests.test_config import CONTAINER
from tests.test_design import MENU, ROOT

ANNA = {
    "X-Auth-Request-User": "anna",
    "X-Auth-Request-Email": "anna@nexpatch.ai",
    "X-Auth-Request-Groups": "staff,admins",
}


def an_app(monkeypatch, language="en") -> TestClient:
    monkeypatch.setenv("NEXPATCH_APPS", json.dumps(MENU))
    monkeypatch.setenv("NEXPATCH_LANGUAGE", language)
    cfg = appconfig.parse(CONTAINER)
    app = FastAPI()
    platform.setup(app, config=cfg)
    templates = design.templates(ROOT / "tests" / "pages")

    @app.get("/")
    def home(request: Request):
        context = {"app_name": cfg.name, "app_title": cfg.title}
        context["user"] = platform.current_user(request)
        return templates.TemplateResponse(request, "page.html", context)

    return TestClient(app)


def test_the_shell_is_the_same_as_a_kit_page(monkeypatch):
    client = an_app(monkeypatch)
    response = client.get("/_kit/shell", headers=ANNA)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"  # the person's own menu
    shell = response.json()
    page = client.get("/", headers=ANNA).text
    top = page[page.index('<header class="np-bar">') : page.index("</header>") + 9]
    foot = page[page.index('<footer class="np-foot">') : page.index("</footer>") + 9]
    assert shell["header"] == top.strip() and shell["footer"] == foot.strip()
    assert ">Sign out<" in shell["header"] and ">Hosts<" in shell["header"]  # admins see it
    assert 'aria-current="page">Angebote<' in shell["header"]
    assert shell["lang"] == "en" and shell["skin"] == ""


def test_the_shell_follows_the_language_and_the_person(monkeypatch):
    shell = an_app(monkeypatch, "de").get("/_kit/shell").json()
    assert shell["lang"] == "de"
    assert "np-avatar" not in shell["header"]  # nobody signed in: no person's menu
    assert ">Styleguide<" in shell["footer"]


def test_a_front_end_gets_the_script_and_the_kits_files_still_load(monkeypatch):
    client = an_app(monkeypatch)
    script = client.get("/_kit/shell.js")
    assert script.status_code == 200 and "javascript" in script.headers["content-type"]
    assert 'fetch("/_kit/shell"' in script.text
    assert client.get("/_kit/app.css").status_code == 200
