"""The briefing engine on Postgres (skipped without TEST_DATABASE_URL)."""

import datetime

import pytest

from nexpatch_app import briefing, platform

DAY = datetime.date(2026, 12, 14)
TABLES = (
    "briefing_cards, briefing_prefs, briefing_ticks, briefing_own_items, briefing_people,"
    " schema_migrations"
)


@pytest.fixture
def store(database_url):
    with platform.connect() as conn:
        conn.execute(f"DROP TABLE IF EXISTS {TABLES}")
    with platform.connect() as conn:
        assert briefing.migrate(conn) == ["0001_briefing_engine.sql", "0002_briefing_people.sql"]
    with platform.connect() as conn:
        assert briefing.migrate(conn) == []
    yield briefing.PostgresStore()
    with platform.connect() as conn:
        conn.execute(f"DROP TABLE IF EXISTS {TABLES}")


def test_cards(store):
    card = {
        "title": "T",
        "summary": "S",
        "items": [{"text": "a", "url": None, "todo": True}],
        "sources": ["GitHub"],
    }
    store.put_card("prs", DAY, card, "r1")
    store.put_card("prs", DAY, {**card, "title": "T2"}, "r2")
    got = store.cards(DAY)["prs"]
    assert got["title"] == "T2"
    assert got["items"] == card["items"]
    assert got["sources"] == ["GitHub"]
    assert got["run"] == "r2"
    assert store.cards(DAY + datetime.timedelta(days=1)) == {}


def test_prefs(store):
    store.set_pref("anna", "prs", pinned=True)
    store.set_pref("anna", "prs", hidden=True)
    store.set_positions("anna", ["later", "prs"])
    assert store.prefs("anna") == {
        "prs": {"pinned": True, "hidden": True, "position": 1},
        "later": {"pinned": False, "hidden": False, "position": 0},
    }
    assert store.prefs("ben") == {}


def test_ticks(store):
    store.tick("anna", "prs", DAY, 0, True)
    store.tick("anna", "prs", DAY, 0, True)
    store.tick("anna", "prs", DAY, 2, True)
    store.tick("anna", "prs", DAY, 2, False)
    assert store.ticks("anna", DAY) == {("prs", 0)}


def test_own_items(store):
    item_id = store.add_own_item("anna", "Inbox", ["mon", "tue"])
    assert store.own_items("anna") == [{"id": item_id, "text": "Inbox", "days": ["mon", "tue"]}]
    store.delete_own_item("ben", item_id)
    assert store.own_items("anna")
    store.delete_own_item("anna", item_id)
    assert store.own_items("anna") == []


def test_migrations_live_next_to_the_apps(store, tmp_path):
    """An app's own 0001 and the engine's 0001 are both applied, once."""
    from nexpatch_app import db

    (tmp_path / "0001_notes.sql").write_text("CREATE TABLE kit_notes (id int);")
    with platform.connect() as conn:
        assert db.migrate(conn, tmp_path) == ["0001_notes.sql"]
    with platform.connect() as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        conn.execute("DROP TABLE kit_notes")
    assert names == {"0001_notes.sql", "0001_briefing_engine.sql", "0002_briefing_people.sql"}


def test_a_persons_data_by_e_mail(store):
    """The platform asks by e-mail (D258); the page keeps a username."""
    store.remember("anna", "Anna@nexpatch.ai")
    store.set_pref("anna", "prs", pinned=True)
    store.tick("anna", "prs", DAY, 1, True)
    store.add_own_item("anna", "Call Ben", ["mon"])
    store.set_pref("ben", "prs", hidden=True)  # someone else
    store.set_pref("carla@nexpatch.ai", "prs", pinned=True)  # a key that is an e-mail
    records = store.export("anna@nexpatch.ai")
    assert sorted(r["table"] for r in records) == ["own_items", "people", "prefs", "ticks"]
    assert {r["person"] for r in records} == {"anna"}
    assert [r["table"] for r in store.export("carla@nexpatch.ai")] == ["prefs"]
    assert store.forget("ANNA@nexpatch.ai") == 4
    assert store.prefs("anna") == {} and store.own_items("anna") == []
    assert store.export("anna@nexpatch.ai") == []
    assert store.prefs("ben")  # untouched
