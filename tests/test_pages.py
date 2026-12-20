"""The kit's page building blocks (infra plan 042, D285, D286): words in the
installation's language, times in the company's time, the page parts, the
form script and error pages for people."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import __version__, design, pages, platform
from nexpatch_app import config as appconfig
from nexpatch_app.testing import assert_words_complete
from tests.test_config import CONTAINER

ROOT = Path(__file__).resolve().parent.parent
WORDS = {
    "en": {
        "title_parts": "Offers",
        "no_offers": "No offers yet.",
        "new_offer": "Write an offer",
        "goal": "Goal",
        "goal_hint": "What should it achieve?",
        "approve": "Send offer",
        "approve_effect": "The offer goes to the customer by mail.",
        "state_running": "Iris is working",
        "js_copied": "Copied <it>",
        "not_yours": "This offer belongs to another team.",
    },
    "de": {
        "title_parts": "Angebote",
        "no_offers": "Noch keine Angebote.",
        "new_offer": "Angebot schreiben",
        "goal": "Ziel",
        "goal_hint": "Was soll es erreichen?",
        "approve": "Angebot senden",
        "approve_effect": "Das Angebot geht per Mail an den Kunden.",
        "state_running": "Iris arbeitet",
        "js_copied": "Kopiert <es>",
        "not_yours": "Dieses Angebot gehört einem anderen Team.",
    },
}
MOMENT = datetime(2026, 12, 17, 9, 55, tzinfo=UTC)


def page(monkeypatch, language="en", **context):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", language)
    templates = design.templates(ROOT / "tests" / "pages", app_words=WORDS)
    app = FastAPI()

    @app.get("/")
    def home(request: Request):
        ctx = dict(
            errors=[], states=[], value="", error="", checks=[], moment=MOMENT, app_name="offers"
        )
        return pages.render(templates, request, "parts.html", **{**ctx, **context})

    return TestClient(app).get("/").text


def test_words_follow_the_installations_language(monkeypatch):
    assert "<h1>Offers</h1>" in page(monkeypatch, "en")
    html = page(monkeypatch, "de")
    assert "<h1>Angebote</h1>" in html and 'lang="de"' in html
    assert 'data-np-busy="Wird gesendet …"' in html  # the kit's own word for forms.js


def test_the_page_language_follows_a_change_after_import(monkeypatch):
    """An app makes its templates on import; a test sets the language later.
    <html lang>, the top bar and the app's words still agree."""
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    templates = design.templates(ROOT / "tests" / "pages", app_words=WORDS)
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    app = FastAPI()

    @app.get("/")
    def home(request: Request):
        ctx = dict(errors=[], states=[], value="", error="", checks=[], moment=MOMENT)
        return pages.render(templates, request, "parts.html", app_name="offers", **ctx)

    html = TestClient(app).get("/").text
    assert 'lang="de"' in html and "<h1>Angebote</h1>" in html
    assert "Hauptmenü" in html or "Markenpaket" in html  # the shell's words


def test_the_apps_words_win_then_the_kits_then_the_shells(monkeypatch):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    say = pages.Words(WORDS)
    assert say["state_running"] == "Iris arbeitet"  # the app's own
    assert say["state_failed"] == "Fehlgeschlagen"  # the kit's page words
    assert say["sign_out"] == "Abmelden"  # the shell's
    with pytest.raises(KeyError):
        say["no_such_word"]


def test_times_are_in_the_companys_zone_and_the_languages_format(monkeypatch):
    assert '<p class="when">17.12.2026, 10:55</p>' in page(monkeypatch, "de")
    assert '<p class="day">17 Dec 2026</p>' in page(monkeypatch, "en")
    monkeypatch.setenv("NEXPATCH_TIMEZONE", "UTC")
    assert pages.when(MOMENT) == "17 Dec 2026, 09:55"
    assert pages.when(None) == ""


def test_script_words_are_json_that_cannot_close_the_script(monkeypatch):
    html = page(monkeypatch, "en")
    data = re.search(r'<script type="application/json" id="words">(.*?)</script>', html).group(1)
    assert "<it>" not in data and json.loads(data) == {"copied": "Copied <it>"}


def test_state_badges_say_the_state_and_only_work_moves(monkeypatch):
    html = page(monkeypatch, "en", states=["running", "needs_review", "done", "failed"])
    assert re.search(r'np-state-working".*?<span class="np-ring".*?Iris is working', html, re.S)
    needs = re.search(r'<span class="badge np-state np-state-needs"[^>]*>(.*?)</span>', html)
    assert needs.group(1) == "Needs you" and "np-ring" not in needs.group(0)
    assert "np-state-done" in html and "Done" in html
    assert "np-state-failed" in html and "Failed" in html


def test_an_empty_list_says_why_and_offers_the_first_action(monkeypatch):
    html = page(monkeypatch, "en")
    assert '<div class="np-empty">' in html and "No offers yet." in html
    assert '<a class="button secondary" href="/new">Write an offer</a>' in html


def test_a_field_with_an_error_keeps_the_value_and_says_why(monkeypatch):
    html = page(monkeypatch, "en", value="Webinar <20.01.>", error="Please write a goal.")
    assert 'value="Webinar &lt;20.01.&gt;"' in html
    assert 'aria-invalid="true"' in html
    assert 'aria-describedby="f-goal-hint f-goal-error"' in html


def test_the_error_summary_comes_first_and_links_to_the_field(monkeypatch):
    html = page(monkeypatch, "de", errors=[("goal", "Bitte ein Ziel.")])
    assert '<div class="np-error-summary" role="alert" tabindex="-1" data-np-focus>' in html
    assert "<h2>Es gibt ein Problem</h2>" in html
    assert '<a href="#f-goal">Bitte ein Ziel.</a>' in html
    assert "np-error-summary" not in page(monkeypatch, "de")


def test_a_decision_names_the_effect_and_has_one_button(monkeypatch):
    html = page(monkeypatch, "en", checks=["The price is right"])
    block = re.search(r'<div class="np-decision">.*?</div>', html, re.S).group(0)
    assert "The price is right" in block and "The offer goes to the customer by mail." in block
    assert block.count("<button") == 1 and ">Send offer</button>" in block
    assert 'action="/jobs/1/approve" data-np-busy' in block
    assert "Read it once more" in page(monkeypatch, "en")  # no checks: the kit's default


def test_every_page_loads_the_form_script(monkeypatch):
    assert f'<script src="/_kit/forms.js?v={__version__}" defer></script>' in page(
        monkeypatch, "en"
    )
    script = (ROOT / "src/nexpatch_app/kit/forms.js").read_text()
    for hook in ("data-np-busy", "data-np-only-with", "data-np-copy", "data-np-focus", "pageshow"):
        assert hook in script
    assert ".innerHTML" not in script
    # A button keeps its markup (the agent's face on ask buttons, plan 051).
    assert "b.textContent = labels[i]" not in script and "replaceChildren" in script


def test_the_kits_page_words_are_complete():
    assert_words_complete(pages.UI_WORDS)
    assert_words_complete(WORDS)


@pytest.mark.parametrize(
    ("words", "problem"),
    [
        ({"de": {"a": "x"}, "en": {"a": "x", "b": "y"}}, "only in en: ['b']"),
        ({"de": {"a": " "}, "en": {"a": "x"}}, "empty words: ['de a']"),
        ({"de": {"a": "Hast du Zeit?"}, "en": {"a": "Time?"}}, '"du"'),
        ({"en": {"a": "x"}}, "needs de and en"),
    ],
)
def test_incomplete_words_are_refused(words, problem):
    with pytest.raises(AssertionError, match=re.escape(problem)):
        assert_words_complete(words)


# --- error pages ---------------------------------------------------------------


def error_app(monkeypatch, language="en"):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", language)
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(CONTAINER), words=WORDS, log_json=False)

    @app.get("/offers/{n}")
    def offer(n: int):
        if n == 1:
            raise platform.PageError(403, "not_yours")
        raise platform.PageError(404)

    @app.get("/api/offers/{n}")
    def api_offer(n: int):
        raise platform.PageError(404)

    return TestClient(app)


BROWSER = {"accept": "text/html,application/xhtml+xml,*/*;q=0.8"}


def test_a_browser_gets_an_error_page_in_its_language(monkeypatch):
    response = error_app(monkeypatch, "de").get("/offers/2", headers=BROWSER)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "<title>Fehler: Nicht gefunden</title>" in response.text
    assert "Die Adresse stimmt nicht" in response.text and "Zur Startseite" in response.text


def test_a_page_error_names_its_own_text(monkeypatch):
    response = error_app(monkeypatch).get("/offers/1", headers=BROWSER)
    assert response.status_code == 403
    assert "No access" in response.text and "This offer belongs to another team." in response.text


def test_machines_keep_json_errors(monkeypatch):
    client = error_app(monkeypatch)
    assert client.get("/offers/2").json() == {"detail": "error_text_404"}  # no text/html
    api = client.get("/api/offers/2", headers=BROWSER)
    assert api.headers["content-type"].startswith("application/json")
    missing = client.get("/_app/nothing", headers=BROWSER)
    assert missing.headers["content-type"].startswith("application/json")


def test_who_shows_people_and_agents_by_name():
    assert pages.who("anna.berg@nexpatch.ai") == "Anna Berg"
    assert pages.who("fabian@nexpatch.ai") == "Fabian"
    assert pages.who("jan-ole_meier+studio@example.org") == "Jan Ole Meier"
    assert pages.who("agent:iris") == "Iris"
    assert pages.who("Anna Berg") == "Anna Berg"  # a name stays as it is
    assert pages.who("anna") == "anna"
    assert pages.who(None) == ""
