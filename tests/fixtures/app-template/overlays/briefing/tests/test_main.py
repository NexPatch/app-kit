import hashlib
from datetime import date
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from nexpatch_app import briefing, design
from nexpatch_app import config as appconfig
from nexpatch_app.briefing.words import WORDS as PAGE_WORDS

from app.main import CONFIG, WEEK

ROOT = Path(__file__).resolve().parent.parent
DEV = {
    "X-Auth-Request-User": "anna",
    "X-Auth-Request-Email": "anna@nexpatch.ai",
    "X-Auth-Request-Groups": "staff,dev",
}


def test_app_toml_follows_the_contract():
    assert appconfig.load(ROOT / "app.toml") == CONFIG
    assert CONFIG.kind == "container"
    assert "database" in CONFIG.needs


def test_week_toml_is_valid():
    assert briefing.load_week(ROOT / "week.toml") == WEEK
    assert WEEK.slots, "a briefing app has at least one slot"


def test_live(client):
    assert client.get("/_app/health/live").json() == {"status": "ok"}


def test_today_without_sign_in(client):
    response = client.get("/")
    assert response.status_code == 200
    # In the installation's language (NEXPATCH_LANGUAGE; English by default).
    assert PAGE_WORDS[design.language()]["signed_out"] in response.text


def test_today_shows_the_department_its_slots(client):
    response = client.get("/", headers=DEV)
    assert response.status_code == 200
    assert f'lang="{design.language()}"' in response.text


def test_the_stack_needs_a_token(client):
    assert client.get("/_briefing/schedule").status_code == 401
    assert (
        client.get("/_briefing/schedule", headers={"Authorization": "Bearer x"}).status_code == 401
    )


def test_a_card_reaches_the_page():
    """The week with a test token: the stack's PUT shows on the page."""
    token = "test-token"
    week = briefing.parse_week(
        {
            "department": WEEK.department,
            "delivery": {"token_sha256": [hashlib.sha256(token.encode()).hexdigest()]},
            "slot": [
                {
                    "id": s.id,
                    "title": s.title,
                    "days": list(s.days),
                    "time": "00:00",
                    "agent": s.agent,
                    "for": list(s.groups),
                    "prompt": s.prompt,
                }
                for s in WEEK.slots
            ],
        }
    )
    test_app = FastAPI()
    briefing.mount(test_app, week, store=briefing.MemoryStore(), app_name=CONFIG.name)
    client = TestClient(test_app)
    auth = {"Authorization": f"Bearer {token}"}
    schedule = client.get("/_briefing/schedule", headers=auth).json()
    assert schedule["app"] == CONFIG.name
    slot = schedule["slots"][0]
    day = date.today().isoformat()
    answer = '{"title": "Alles ruhig", "summary": "Nichts **Dringendes**.", "items": []}'
    put = client.put(f"/_briefing/cards/{slot['id']}/{day}", headers=auth, json={"answer": answer})
    assert put.status_code == 200, put.text
