"""The briefing engine (infra plan 031): week.toml, answers, Markdown, routes."""

import datetime
import hashlib
import json
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexpatch_app import briefing, cli, design
from nexpatch_app import config as appconfig
from nexpatch_app.briefing import web
from nexpatch_app.briefing.week import ANSWER_FORMAT
from tests.conftest import FIXTURE_TEMPLATES

TOKEN = "stack-token"
SHA = hashlib.sha256(TOKEN.encode()).hexdigest()
AUTH = {"Authorization": f"Bearer {TOKEN}"}
# A Monday, 08:00 in Berlin.
MONDAY = datetime.datetime(2026, 12, 14, 8, 0, tzinfo=web.ZONE)


def week_data(**changes):
    data = {
        "department": "dev",
        "delivery": {"token_sha256": [SHA]},
        "slot": [
            {
                "id": "security-review",
                "title": "Security review",
                "days": ["mon"],
                "time": "07:30",
                "agent": "Otto",
                "prompt": "Review security.",
            },
            {
                "id": "prs",
                "title": "Pull requests",
                "days": ["mon", "tue", "wed", "thu", "fri"],
                "time": "07:45",
                "agent": "Otto",
                "prompt": "Open pull requests.",
            },
            {
                "id": "later",
                "title": "Afternoon",
                "days": ["mon"],
                "time": "14:00",
                "agent": "Otto",
                "prompt": "Afternoon.",
            },
            {
                "id": "sales-only",
                "title": "Sales",
                "days": ["mon"],
                "time": "07:00",
                "agent": "Mira",
                "for": ["sales"],
                "prompt": "Sales.",
            },
        ],
    }
    data.update(changes)
    return data


def card_answer(title="Alles ruhig", items=None, **extra):
    return json.dumps(
        {
            "title": title,
            "summary": "Nichts **Dringendes**.",
            "items": items if items is not None else [],
            "sources": ["GitHub"],
            **extra,
        }
    )


# --- week.toml -----------------------------------------------------------------


def test_week_parses_and_defaults():
    week = briefing.parse_week(week_data())
    assert [s.id for s in week.on("mon")] == ["sales-only", "security-review", "prs", "later"]
    assert week.slot("prs").groups == ("dev",)
    assert week.slot("sales-only").groups == ("sales",)
    assert week.slot("prs").full_prompt.startswith("Open pull requests.")
    assert week.slot("prs").full_prompt.endswith(ANSWER_FORMAT)


def test_week_default_time_and_string_hash():
    data = week_data(delivery={"token_sha256": SHA})
    del data["slot"][0]["time"]
    week = briefing.parse_week(data)
    assert week.slot("security-review").time == "08:00"
    assert week.token_sha256 == (SHA,)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.update(extra=1), "unknown keys"),
        (lambda d: d.update(department="no/slash"), "Keycloak group"),
        (lambda d: d.update(delivery={"token_sha256": ["abc"]}), "64 lowercase hex"),
        (lambda d: d["delivery"].update(other=1), "unknown keys"),
        (lambda d: d["slot"][0].update(id="Bad_Id"), "id must be"),
        (lambda d: d["slot"][1].update(id="security-review"), "twice"),
        (lambda d: d["slot"][0].update(days=["monday"]), "unknown days"),
        (lambda d: d["slot"][0].update(days=[]), "non-empty list"),
        (lambda d: d["slot"][0].update(time="7:30"), "HH:MM"),
        (lambda d: d["slot"][0].update(time="24:00"), "HH:MM"),
        (lambda d: d["slot"][0].update(prompt=" "), "prompt must be"),
        (lambda d: d["slot"][0].update(agent=""), "agent must be"),
        (lambda d: d["slot"][0].update(title="x" * 121), "longer than 120"),
        (lambda d: d["slot"][0].update(cron="* * *"), "unknown keys"),
        (lambda d: d["slot"][0].update(**{"for": []}), "non-empty list of groups"),
    ],
)
def test_week_refuses(change, message):
    data = week_data()
    change(data)
    with pytest.raises(briefing.WeekError, match=message):
        briefing.parse_week(data)


def test_load_week_names_the_file(tmp_path):
    path = tmp_path / "week.toml"
    path.write_text('department = "dev"\n[[slot]]\nid = "x"\n')
    with pytest.raises(briefing.WeekError, match="week.toml"):
        briefing.load_week(path)
    with pytest.raises(briefing.WeekError, match="not found"):
        briefing.load_week(tmp_path / "nope.toml")


def test_visible_to_ignores_a_leading_slash():
    slot = briefing.parse_week(week_data()).slot("prs")
    assert slot.visible_to(["/dev"])
    assert not slot.visible_to(["staff"])


def test_the_skeleton_week_is_valid():
    week = briefing.load_week(FIXTURE_TEMPLATES / "overlays" / "briefing" / "week.toml")
    assert week.department == "dev"
    assert {s.agent for s in week.slots} == {"Otto"}


# --- answers -------------------------------------------------------------------


def test_answer_alone_and_in_a_fence():
    plain = briefing.parse_answer(card_answer())
    assert plain["title"] == "Alles ruhig"
    fenced = briefing.parse_answer(
        'Ich habe nachgesehen.\n```json\n{"title": "Erst"}\n```\nund dann\n'
        "```json\n" + card_answer("Zweit") + "\n```\n"
    )
    assert fenced["title"] == "Zweit"
    assert fenced["sources"] == ["GitHub"]


def test_answer_defaults_and_ignores_unknown_keys():
    card = briefing.parse_answer('{"title": "T", "date": "today"}')
    assert card == {"title": "T", "summary": "", "items": [], "sources": []}


def test_answer_item_shape():
    card = briefing.parse_answer(
        card_answer(
            items=[{"text": "PR #1", "url": "https://github.com/x", "todo": True}, {"text": "b"}]
        )
    )
    assert card["items"] == [
        {"text": "PR #1", "url": "https://github.com/x", "todo": True},
        {"text": "b", "url": None, "todo": False},
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "empty"),
        ("kein JSON", "no JSON object"),
        ("[1, 2]", "not an object"),
        ('{"summary": "x"}', "title must be"),
        ('{"title": " "}', "title is empty"),
        ('{"title": "a\\nb"}', "one line"),
        (json.dumps({"title": "x" * 121}), "longer than 120"),
        (json.dumps({"title": "t", "summary": "x" * 4001}), "longer than 4000"),
        (json.dumps({"title": "t", "items": {}}), "items must be a list"),
        (json.dumps({"title": "t", "items": [{"text": "a"}] * 31}), "more than 30"),
        (json.dumps({"title": "t", "items": ["a"]}), "must be an object"),
        (json.dumps({"title": "t", "items": [{"text": "x" * 301}]}), "longer than 300"),
        (json.dumps({"title": "t", "items": [{"text": "a", "url": "http://x"}]}), "https://"),
        (json.dumps({"title": "t", "items": [{"text": "a", "url": "javascript:x"}]}), "https://"),
        (json.dumps({"title": "t", "items": [{"text": "a", "url": "https://a b"}]}), "https URL"),
        (json.dumps({"title": "t", "items": [{"text": "a", "todo": "yes"}]}), "true or false"),
        (json.dumps({"title": "t", "sources": ["s"] * 21}), "more than 20"),
        (json.dumps({"title": "t", "sources": ["x" * 201]}), "longer than 200"),
        (json.dumps({"title": "t", "sources": "GitHub"}), "sources must be a list"),
    ],
)
def test_answer_refuses(text, message):
    with pytest.raises(briefing.AnswerError, match=message):
        briefing.parse_answer(text)


# --- Markdown ------------------------------------------------------------------


def test_markdown_subset():
    html = briefing.to_html(
        "# Kopf\n- **a** und *b*\n- `c`\n1. eins\n\nText [Link](https://x.de/a?b=1)"
    )
    assert html == (
        "<p><strong>Kopf</strong></p><ul><li><strong>a</strong> und <em>b</em></li>"
        "<li><code>c</code></li></ul><ol><li>eins</li></ol>"
        '<p>Text <a href="https://x.de/a?b=1" rel="noopener noreferrer">Link</a></p>'
    )


@pytest.mark.parametrize(
    "text",
    [
        "<script>alert(1)</script>",
        "[x](javascript:alert(1))",
        "[x](http://plain.de)",
        '[x](https://a.de/"onmouseover="alert(1))',
        "<img src=x onerror=alert(1)>",
    ],
)
def test_markdown_is_safe(text):
    html = briefing.to_html(text)
    assert "<script" not in html
    assert "<img" not in html
    # Every tag is one the subset makes; a link has exactly href (https) and rel.
    for tag in re.findall(r"<([a-z]+)([^>]*)>", html):
        assert tag[0] in {"p", "ul", "ol", "li", "strong", "em", "code", "a"}, tag
        if tag[0] == "a":
            assert re.fullmatch(r' href="https://[^"]*" rel="noopener noreferrer"', tag[1]), tag
        else:
            assert tag[1] == "", tag


# --- routes --------------------------------------------------------------------


@pytest.fixture
def store():
    return briefing.MemoryStore()


@pytest.fixture
def clock():
    return {"now": MONDAY}


@pytest.fixture
def client(store, clock, monkeypatch):
    """The page in German (most checks below read German words); the
    English page is checked on its own."""
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    app = FastAPI()
    briefing.mount(
        app,
        briefing.parse_week(week_data()),
        store=store,
        now=lambda: clock["now"],
        app_name="briefing-dev",
        app_title="Dev-Briefing",
    )
    return TestClient(app, follow_redirects=False)


DEV = {
    "X-Auth-Request-User": "anna",
    "X-Auth-Request-Email": "anna@nexpatch.ai",
    "X-Auth-Request-Groups": "staff,dev",
}
FORM = {**DEV, "Origin": "http://testserver"}


def put(client, slot="prs", day="2026-12-14", answer=None, headers=AUTH, **body):
    return client.put(
        f"/_briefing/cards/{slot}/{day}",
        headers=headers,
        json={"answer": answer if answer is not None else card_answer(), "run": "r1", **body},
    )


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong"}, {"Authorization": TOKEN}, {"Authorization": "Basic x"}],
)
def test_machine_paths_need_the_token(client, headers):
    for response in (
        client.get("/_briefing/schedule", headers=headers),
        put(client, headers=headers),
    ):
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "token"
        assert response.headers["www-authenticate"] == "Bearer"


def test_no_fingerprint_refuses_everything():
    app = FastAPI()
    briefing.mount(app, briefing.parse_week(week_data(delivery={})), store=briefing.MemoryStore())
    assert TestClient(app).get("/_briefing/schedule", headers=AUTH).status_code == 401


def test_schedule(client):
    body = client.get("/_briefing/schedule", headers=AUTH).json()
    assert body["app"] == "briefing-dev"
    assert body["department"] == "dev"
    prs = next(s for s in body["slots"] if s["id"] == "prs")
    assert prs == {
        "id": "prs",
        "title": "Pull requests",
        "days": ["mon", "tue", "wed", "thu", "fri"],
        "time": "07:45",
        "agent": "Otto",
        "for": ["dev"],
        "prompt": "Open pull requests." + ANSWER_FORMAT,
    }


def test_put_card_stores_and_replaces(client, store):
    response = put(client)
    assert response.status_code == 200
    assert response.json() == {"card": "prs/2026-12-14"}
    assert put(client, answer=card_answer("Neu")).status_code == 200
    cards = store.cards(datetime.date(2026, 12, 14))
    assert cards["prs"]["title"] == "Neu"
    assert cards["prs"]["run"] == "r1"


@pytest.mark.parametrize(
    ("kwargs", "status", "code"),
    [
        ({"slot": "nope"}, 404, "slot"),
        ({"day": "14.12.2026"}, 404, "date"),
        ({"answer": "kein json"}, 422, "shape"),
        ({"answer": '{"title": "t", "items": [{"text": "a", "url": "http://x"}]}'}, 422, "shape"),
    ],
)
def test_put_card_refuses(client, kwargs, status, code):
    response = put(client, **kwargs)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["message"]


@pytest.mark.parametrize(
    "body",
    [b"not json", b"[]", b'{"run": "x"}', b'{"answer": 1}', b'{"answer": "x", "run": 5}'],
)
def test_put_card_refuses_bad_bodies(client, body):
    response = client.put(
        "/_briefing/cards/prs/2026-12-14",
        headers={**AUTH, "Content-Type": "application/json"},
        content=body,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "body"


def test_put_card_checks_the_token_before_the_slot(client):
    assert put(client, slot="nope", headers={}).status_code == 401


def test_today_without_sign_in(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Niemand ist angemeldet" in response.text


def test_today_states_and_groups(client, clock):
    put(client, slot="security-review")
    html = client.get("/", headers=DEV).text
    assert 'lang="de"' in html
    assert "Montag, 14.12.2026" in html
    assert "Alles ruhig" in html  # delivered
    assert "<strong>Dringendes</strong>" in html
    assert "Nicht geliefert" in html  # prs: 07:45 has passed
    assert "liefert diese Karte um 14:00" in html  # later: waiting
    assert "Sales" not in html  # another group's slot
    assert "/_kit/briefing.css" in html


def test_today_for_someone_outside_the_department(client):
    html = client.get(
        "/", headers={"X-Auth-Request-User": "bob", "X-Auth-Request-Groups": "staff"}
    ).text
    assert "nichts im festen Wochenplan" in html


def test_card_text_is_escaped(client):
    put(
        client,
        answer=card_answer(
            "<b>x</b>", items=[{"text": "<script>x</script>", "url": "https://a.de/?q=<x>"}]
        ),
    )
    html = client.get("/", headers=DEV).text
    assert "<script>x</script>" not in html
    assert "&lt;b&gt;x&lt;/b&gt;" in html


def order(client):
    html = client.get("/", headers=DEV).text
    return re.findall(r'id="slot-([a-z0-9-]+)"', html)


def test_pin_hide_and_move(client):
    assert order(client) == ["security-review", "prs", "later"]
    assert (
        client.post("/me/pin", headers=FORM, data={"slot": "later", "on": "1"}).status_code == 303
    )
    assert order(client) == ["later", "security-review", "prs"]
    client.post("/me/pin", headers=FORM, data={"slot": "later", "on": "0"})
    client.post("/me/move", headers=FORM, data={"slot": "prs", "dir": "up"})
    assert order(client) == ["prs", "security-review", "later"]
    client.post("/me/move", headers=FORM, data={"slot": "prs", "dir": "up"})  # already first
    assert order(client) == ["prs", "security-review", "later"]
    client.post("/me/hide", headers=FORM, data={"slot": "security-review", "on": "1"})
    assert order(client) == ["prs", "later"]
    assert "Ausgeblendet (1)" in client.get("/", headers=DEV).text
    client.post("/me/hide", headers=FORM, data={"slot": "security-review", "on": "0"})
    assert "security-review" in order(client)


def test_prefs_are_per_person(client):
    client.post("/me/hide", headers=FORM, data={"slot": "prs", "on": "1"})
    other = {"X-Auth-Request-User": "ben", "X-Auth-Request-Groups": "dev"}
    assert 'id="slot-prs"' in client.get("/", headers=other).text


def test_ticks_today_and_yesterday(client, clock, store):
    todo = [{"text": "Fix CVE", "todo": True}, {"text": "Info"}]
    put(client, slot="prs", day="2026-12-14", answer=card_answer(items=todo))
    client.post(
        "/me/tick", headers=FORM, data={"slot": "prs", "day": "2026-12-14", "item": "0", "on": "1"}
    )
    assert store.ticks("anna", datetime.date(2026, 12, 14)) == {("prs", 0)}
    # Tuesday: Monday's unticked to-dos are listed; the ticked one is not.
    put(
        client,
        slot="prs",
        day="2026-12-14",
        answer=card_answer(items=[*todo, {"text": "Offen", "todo": True}]),
    )
    clock["now"] = MONDAY + datetime.timedelta(days=1)
    html = client.get("/", headers=DEV).text
    assert "Von gestern noch offen (1)" in html
    assert "Offen" in html
    # Two days back is refused.
    response = client.post(
        "/me/tick", headers=FORM, data={"slot": "prs", "day": "2026-12-12", "item": "0", "on": "1"}
    )
    assert response.status_code == 422


def test_own_items(client, store):
    form = {"text": "Inbox leeren", "day_mon": "1", "day_tue": "1"}
    assert client.post("/me/own", headers=FORM, data=form).status_code == 303
    html = client.get("/", headers=DEV).text
    assert "Meine Punkte" in html
    item = store.own_items("anna")[0]
    client.post(
        "/me/tick",
        headers=FORM,
        data={"slot": f"own:{item['id']}", "day": "2026-12-14", "item": "0", "on": "1"},
    )
    assert store.ticks("anna", datetime.date(2026, 12, 14)) == {(f"own:{item['id']}", 0)}
    # Someone else cannot delete it.
    client.post(
        "/me/own/delete",
        headers={**FORM, "X-Auth-Request-User": "ben"},
        data={"id": str(item["id"])},
    )
    assert store.own_items("anna")
    client.post("/me/own/delete", headers=FORM, data={"id": str(item["id"])})
    assert store.own_items("anna") == []


@pytest.mark.parametrize(
    "form",
    [
        {"text": "", "day_mon": "1"},
        {"text": "x"},
        {"text": "a\nb", "day_mon": "1"},
        {"text": "x" * 301, "day_mon": "1"},
    ],
)
def test_own_items_refused(client, form):
    assert client.post("/me/own", headers=FORM, data=form).status_code == 422


def test_forms_need_a_person_and_this_origin(client):
    assert client.post("/me/pin", data={"slot": "prs", "on": "1"}).status_code == 401
    cross = {**DEV, "Origin": "https://evil.apps.nexpatch.ai"}
    assert client.post("/me/pin", headers=cross, data={"slot": "prs", "on": "1"}).status_code == 403
    assert client.post("/me/pin", headers=FORM, data={"slot": "nope", "on": "1"}).status_code == 404
    assert (
        client.post("/me/move", headers=FORM, data={"slot": "prs", "dir": "x"}).status_code == 422
    )


def test_default_store_is_memory_without_a_database():
    app = FastAPI()
    briefing.mount(app, briefing.parse_week(week_data()), app_name="x", now=lambda: MONDAY)
    client = TestClient(app)
    assert put(client).status_code == 200
    assert "Alles ruhig" in client.get("/", headers=DEV).text


def test_the_page_uses_only_brand_tokens():
    css = (design.KIT_DIR / "briefing.css").read_text()
    used = set(re.findall(r"var\((--[a-z-]+)", css))
    defined = set(re.findall(r"(--np-[a-z-]+):", (design.BRAND_DIR / "tokens.css").read_text()))
    assert used <= defined, used - defined
    template = (web.TEMPLATES_DIR / "briefing" / "today.html").read_text()
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", template)
    assert "<script" not in template


# --- the skeleton variant ------------------------------------------------------


def test_briefing_skeleton_files():
    """The briefing overlay over web replaces whole files (no patching)."""
    cfg = cli.new_config("briefing-dev", "fabian", needs=["database"], app_id="app_7kq2m9x4tc")
    files = {
        k: v[0]
        for k, v in cli.template_files(
            cfg, cli.load_manifest(FIXTURE_TEMPLATES), ("briefing",)
        ).items()
    }
    assert "week.toml" in files
    assert b"briefing.mount" in files["app/main.py"]
    dockerfile = files["Dockerfile"].decode()
    assert "COPY app.toml week.toml ./" in dockerfile
    assert "COPY --from=build /src/week.toml ./week.toml" in dockerfile
    # .dockerignore lets in only what it names: without this the build fails.
    assert "!week.toml" in files[".dockerignore"].decode().splitlines()
    assert 'needs = ["database"]' in files["app.toml"].decode()
    assert 'template = "web"' in files["app.toml"].decode()


def test_briefing_is_a_container_app(tmp_path, capsys):
    code = cli.main(
        [
            "new",
            "x-y",
            "--owner",
            "fabian",
            "--kind",
            "static",
            "--briefing",
            "--into",
            str(tmp_path / "a"),
        ]
    )
    assert code == 1
    assert "container" in capsys.readouterr().err


def test_check_reads_week_toml(tmp_path):
    target = tmp_path / "app-briefing-dev"
    assert (
        cli.main(["new", "briefing-dev", "--owner", "fabian", "--briefing", "--into", str(target)])
        == 0
    )
    (target / "uv.lock").write_text("")
    assert cli.check_folder(target)[0] == []
    (target / "week.toml").write_text('department = "dev"\n[[slot]]\nid = "BAD"\n')
    problems = cli.check_folder(target)[0]
    assert any("id must be" in p for p in problems)


def test_check_refuses_dockerignore_without_week_toml(tmp_path):
    target = tmp_path / "app-briefing-dev"
    args = ["new", "briefing-dev", "--owner", "fabian", "--briefing", "--into", str(target)]
    assert cli.main(args) == 0
    (target / "uv.lock").write_text("")
    ignore = target / ".dockerignore"
    ignore.write_text(ignore.read_text().replace("!week.toml\n", ""))
    problems = cli.check_folder(target)[0]
    assert any(".dockerignore" in p for p in problems)


# --- plan 042: words, errors, states, lean -------------------------------------


def test_today_in_english(client, monkeypatch):
    put(client, slot="security-review")
    # The page's words follow the language when rendered (the shell's lang
    # attribute is set when the app starts, as in production).
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    html = client.get("/", headers=DEV).text
    assert "<h1>Today</h1>" in html and "Monday, 14 Dec 2026" in html
    assert "Not delivered" in html and "Comes at 14:00" in html
    assert "Heute" not in html and "Ausblenden" not in html


def test_the_words_are_complete_and_say_sie():
    from nexpatch_app.briefing.words import WORDS
    from nexpatch_app.testing import assert_words_complete

    assert_words_complete(WORDS)


def test_states_are_badges_in_their_tokens_not_opacity(client):
    html = client.get("/", headers=DEV).text
    assert '<span class="badge np-state np-state-failed">Nicht geliefert</span>' in html
    assert '<span class="badge np-state np-state-working">Kommt um 14:00</span>' in html
    css = (design.KIT_DIR / "briefing.css").read_text()
    assert not re.search(r"opacity\s*:", css) and ".bf-missing" not in css


def test_the_page_has_no_header_of_its_own_and_no_emoji(client):
    client.post("/me/pin", headers=FORM, data={"slot": "later", "on": "1"})
    html = client.get("/", headers=DEV).text
    page = html.split("<main", 1)[1]
    assert "<header" not in page and "📌" not in page
    assert '<span class="badge">Angeheftet</span>' in html


def test_arranging_is_folded_away_and_never_disabled(client):
    html = client.get("/", headers=DEV).text
    assert html.count('<details class="bf-arrange">') == 3
    assert " disabled" not in html.split("<main", 1)[1]  # no greyed-out first ↑ / last ↓


def test_every_form_answers_at_once(client):
    html = client.get("/", headers=DEV).text
    forms = re.findall(r'<form method="post"[^>]*>', html)
    assert forms and all("data-np-busy" in f for f in forms)


def test_a_bad_own_item_shows_the_page_again_with_what_was_typed(client):
    response = client.post("/me/own", headers=FORM, data={"text": "Inbox <leeren>", "day_mon": ""})
    assert response.status_code == 422
    html = response.text
    assert "<h2>Es gibt ein Problem</h2>" in html
    assert '<a href="#f-days">Bitte wählen Sie mindestens einen Tag.</a>' in html
    assert 'value="Inbox &lt;leeren&gt;"' in html
    assert '<details class="card bf-own" open>' in html
    assert "<title>Fehler: Heute" in html


def test_too_long_text_names_the_limit(client):
    html = client.post("/me/own", headers=FORM, data={"text": "x" * 301, "day_tue": "1"}).text
    assert "höchstens 300 Zeichen" in html
    assert 'name="day_tue" value="1" checked' in html  # the chosen day stays


def test_deleting_takes_a_second_step_that_names_the_item(client, store):
    client.post("/me/own", headers=FORM, data={"text": "Inbox leeren", "day_mon": "1"})
    html = client.get("/", headers=DEV).text
    assert '<details class="bf-delete">' in html
    assert (
        '<button class="bf-danger bf-small" type="submit">„Inbox leeren“ endgültig löschen</button>'
        in html
    )


# --- contract 3: a person's data by e-mail (D258) --------------------------------


def test_the_memory_store_finds_a_person_by_e_mail():
    store = briefing.MemoryStore()
    store.remember("anna", "anna@nexpatch.ai")
    store.set_pref("anna", "prs", pinned=True)
    store.add_own_item("anna", "Call Ben", ["mon"])
    store.set_pref("ben", "prs", hidden=True)
    assert {r["table"] for r in store.export("ANNA@nexpatch.ai")} == {
        "people",
        "prefs",
        "own_items",
    }
    assert store.forget("anna@nexpatch.ai") == 3
    assert store.export("anna@nexpatch.ai") == [] and store.prefs("ben")


def test_a_visit_tells_the_store_who_the_person_is(client, store):
    client.get("/", headers=DEV)
    records = briefing.data_export(DEV["X-Auth-Request-Email"])
    assert {
        "table": "people",
        "person": DEV["X-Auth-Request-User"],
        "email": DEV["X-Auth-Request-Email"],
    } in records
    assert briefing.data_delete(DEV["X-Auth-Request-Email"]) >= 1


def test_a_new_briefing_app_keeps_personal_data(tmp_path):
    target = tmp_path / "app-briefing-dev"
    args = ["new", "briefing-dev", "--owner", "fabian", "--briefing", "--into", str(target)]
    assert cli.main(args) == 0
    cfg = appconfig.load(target / "app.toml")
    assert cfg.personal and cfg.data.owns == (cli.BRIEFING_OWNS,)
    main = (target / "app/main.py").read_text()
    assert "platform.data_export(briefing.data_export)" in main
    assert "platform.data_delete(briefing.data_delete)" in main


def test_data_requests_read_the_store_that_serves_the_pages(client, store):
    """A second briefing app in the same process (as in an app's tests) does
    not take the data requests away from the first once it serves a page."""
    other = FastAPI()
    briefing.mount(
        other, briefing.parse_week(week_data()), store=briefing.MemoryStore(), app_name="other"
    )
    TestClient(other).get("/", headers=DEV)
    client.get("/", headers=DEV)
    assert any(r["table"] == "people" for r in briefing.data_export(DEV["X-Auth-Request-Email"]))
    assert store.export(DEV["X-Auth-Request-Email"])
