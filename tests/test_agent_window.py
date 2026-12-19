"""The agent window (infra plan 057, D405–D410) without a database: a run
followed as it is written (platform.start_agent / agent_events /
agent_request), the steps' names, the answer made safe, the questions asked
back, the start tiles in app.toml and the check. With a database:
test_panel_db.py."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from nexpatch_app import config as appconfig
from nexpatch_app import pages, panel, platform, uxcheck
from nexpatch_app.testing import FakeAgents, assert_words_complete
from tests.test_config import PANEL_V3


def _with_start(*tiles: dict) -> appconfig.AppConfig:
    return appconfig.parse(PANEL_V3 | {"agent": PANEL_V3["agent"] | {"start": list(tiles)}})


# --- a run followed as it is written -------------------------------------------------------


def _events(handle: str, **kw):
    async def collect():
        return [e async for e in platform.agent_events(handle, **kw)]

    return asyncio.run(collect())


def test_a_run_is_started_and_followed(agents_env):
    fake = FakeAgents(
        {
            "Iris": lambda prompt: {
                "output": "Use the flock clip, 12 seconds.",
                "steps": [
                    {"id": "c1", "name": "search_library", "state": "running"},
                    {"id": "c1", "state": "done"},
                ],
            }
        }
    )
    started = asyncio.run(
        platform.start_agent("Iris", "Which clip?", user="anna@x.de", transport=fake.transport)
    )
    assert (started.request, started.conversation, started.status) == (
        "request-1",
        "conversation-1",
        "queued",
    )
    events = _events(started.request, transport=fake.transport)
    kinds = [e.kind for e in events]
    assert kinds[0] == "status" and kinds[-1] == "done" and "step" in kinds
    assert "".join(e.data["delta"] for e in events if e.kind == "text") == (
        "Use the flock clip, 12 seconds."
    )
    assert [e.id for e in events if e.kind == "text"][0] == "3"
    done = events[-1].request(started.conversation)
    assert done.finished and done.answer.output == "Use the flock clip, 12 seconds."
    polled = asyncio.run(platform.agent_request(started.request, transport=fake.transport))
    assert polled.status == "completed" and polled.conversation == "conversation-1"


def test_without_events_the_caller_polls(agents_env):
    fake = FakeAgents({"Iris": lambda prompt: "Hi"}, events=False)
    started = asyncio.run(platform.start_agent("Iris", "Hi", transport=fake.transport))
    with pytest.raises(platform.AgentEventsUnavailable) as e:
        _events(started.request, transport=fake.transport)
    assert e.value.status == 404


def test_the_stream_is_read_line_by_line(agents_env):
    body = (
        ": still here\n\n"
        'event: text\nid: 1\ndata: {"delta":"Hallo "}\n\n'
        'event: text\nid: 2\ndata: {"delta":"Welt"}\n\n'
        'event: rewind\nid: 3\ndata: {"length":6}\n\n'
        "event: unknown\ndata: {}\n\n"
        "event: text\nid: 4\ndata: not json\n\n"
        'event: done\ndata: {"status":"failed","error":"budget","result":null}\n\n'
        'event: text\nid: 5\ndata: {"delta":"after done"}\n\n'
    )
    seen = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["last"] = request.headers.get("last-event-id")
        return httpx.Response(200, content=body.encode())

    events = _events("r", last_event_id="7", transport=httpx.MockTransport(handle))
    assert seen["last"] == "7"
    assert [(e.kind, e.id) for e in events] == [
        ("text", "1"),
        ("text", "2"),
        ("rewind", "3"),
        ("done", None),
    ]
    failed = events[-1].request()
    assert (failed.status, failed.error, failed.answer) == ("failed", "budget", None)


def test_too_many_streams_means_poll(agents_env):
    transport = httpx.MockTransport(lambda r: httpx.Response(429, json={}))
    with pytest.raises(platform.AgentEventsUnavailable):
        _events("r", transport=transport)
    refused = httpx.MockTransport(lambda r: httpx.Response(403, json={}))
    with pytest.raises(platform.AgentError) as e:
        _events("r", transport=refused)
    assert not isinstance(e.value, platform.AgentEventsUnavailable)


# --- the steps' names ------------------------------------------------------------------------


def test_a_step_is_named_in_words_and_keeps_its_name():
    known = {}
    running = panel._step({"id": "c1", "name": "search_drive", "state": "running"}, known)
    assert running == {
        "id": "c1",
        "tool": "search_drive",
        "name": "Search drive",
        "state": "running",
    }
    known["c1"] = running
    # done comes with the id only (AgenticOS): the name is the running one's.
    done = panel._step({"id": "c1", "state": "done"}, known)
    assert (done["name"], done["state"]) == ("Search drive", "done")
    assert panel._step({"id": "c2", "state": "done"}, known) is None
    assert panel._step({"name": "x"}, known) is None
    words = {"en": {"tool_search_drive": "Looks in Google Drive"}, "de": {}}
    assert panel.step_label("search_drive", words) == "Looks in Google Drive"
    assert panel.step_label("mcp:nexana.list-tasks") == "Mcp nexana list tasks"


# --- the answer made safe (D409) -------------------------------------------------------------


def test_an_answer_is_markdown_without_html():
    html = str(
        panel.answer_html(
            "# Plan\n\n**Bold** and *soft*\n\n- one\n- two\n\n"
            "<script>alert(1)</script>\n\n<b onclick=x>b</b>\n\n"
            "[ok](https://nexpatch.ai) [own](/posts/7) [bad](javascript:alert(1))"
            " [net](//evil.example) [http](http://plain.example)\n\n"
            "![pic](https://evil.example/x.png)\n\n`code`"
        )
    )
    assert '<p class="np-agent-h">Plan</p>' in html and "<h1" not in html
    assert "<strong>Bold</strong>" in html and "<li>one</li>" in html
    assert "<script" not in html and "&lt;script&gt;" in html
    assert "<b onclick" not in html
    assert '<a href="https://nexpatch.ai" rel="noopener noreferrer" target="_blank">ok</a>' in html
    assert '<a href="/posts/7">own</a>' in html
    for bad in ('href="javascript', 'href="//evil', 'href="http://plain', "<img"):
        assert bad not in html, bad
    assert "<code>code</code>" in html
    assert str(panel.answer_html(None)) == ""


# --- what the agent asks back ---------------------------------------------------------------

PARKED = [
    {
        "tool_call_id": "call-1",
        "questions": [
            {
                "question": "Which format?",
                "header": "Format",
                "options": [{"label": "9:16"}, {"label": "1:1", "description": "square"}],
                "multi_select": False,
                "allow_custom": False,
            },
            {"question": "Anything else?", "options": []},
        ],
    },
    {
        "tool_call_id": "call-2",
        "questions": [
            {
                "question": "Channels?",
                "multi_select": True,
                "options": [{"label": "LinkedIn"}, {"label": "Instagram"}],
            }
        ],
    },
    {"broken": True},
]


def test_questions_asked_back_become_a_form_and_its_answers():
    questions = panel.parked_questions(PARKED)
    assert [(q.call, q.index, q.field, q.free, q.multi) for q in questions] == [
        ("call-1", 0, "0", False, False),
        ("call-1", 1, "1", True, False),
        ("call-2", 0, "2", True, True),
    ]
    responses, said = panel.responses_from(
        questions,
        {"q-0": "9:16", "t-0": "ignored, not free", "q-2": ["LinkedIn", "Instagram", "Fax"]},
    )
    assert responses == {
        "call-1": [{"selected": ["9:16"]}, {"skipped": True}],
        "call-2": [{"selected": ["LinkedIn", "Instagram"]}],
    }
    assert said == "9:16\nLinkedIn, Instagram"
    with pytest.raises(ValueError, match="empty"):
        panel.responses_from(questions, {"q-0": "not a choice"})


# --- the person, the page, the tiles ---------------------------------------------------------


def test_the_window_greets_by_first_name():
    assert panel.first_name(None) == ""
    assert panel.first_name(SimpleNamespace(name="anna", email="")) == "Anna"
    assert panel.first_name(SimpleNamespace(name="", email="anna.berg@x.de")) == "Anna"
    assert panel.first_name(SimpleNamespace(name="emil@x.de", email="emil@x.de")) == "Emil"


def test_the_page_a_message_comes_from():
    assert panel.page_of("Posts · Studio", "/posts/7") == ("Posts · Studio", "/posts/7")
    assert panel.page_of("", "//evil") == (None, None)
    assert panel.page_of("x", "/_kit/agent") == ("x", None)


def test_the_tiles_are_the_apps_then_the_kits():
    cfg = _with_start(
        {"label": "start_post", "ask": "start_post_ask", "icon": "send"},
        {"label": "missing", "ask": "missing_ask"},
    )
    say = pages.Words(
        {"en": {"start_post": "Ask {agent} for a post", "start_post_ask": "A post on {page}."}}
    )
    agent = panel.Agent("iris", "Iris")
    found = panel.tiles(cfg, say, agent, "Brand · Studio", "/brand")
    assert [(t.label, t.ask, t.icon) for t in found][0] == (
        "Ask Iris for a post",
        "A post on Brand · Studio.",
        "send",
    )
    assert len(found) == 2 and found[1].icon == "eye" and "/brand" in found[1].ask
    assert panel.tiles(cfg, say, agent, None, None)[-1].label == "Ask Iris for a post"


def test_agent_start_in_app_toml():
    cfg = _with_start({"label": "a", "ask": "b"})
    assert cfg.agent.start == (appconfig.StartTile("a", "b", ""),)
    for bad, says in [
        ([{"label": "Ask Iris", "ask": "b"}], "key of a word"),
        ([{"label": "a", "ask": "b", "colour": "x"}], "unknown keys"),
        ([{"label": "a", "ask": "b", "icon": "Film!"}], "Lucide"),
        ([{"label": "a", "ask": "b"}] * 5, "at most 4"),
    ]:
        with pytest.raises(appconfig.AppTomlError, match=says):
            _with_start(*bad)


def test_the_check_says_what_the_window_needs(tmp_path):
    cfg = _with_start({"label": "start_post", "ask": "nowhere", "icon": "nope"})
    (tmp_path / "app" / "templates").mkdir(parents=True)
    (tmp_path / "app" / "words.py").write_text(
        'WORDS = {"en": {"start_post": "x", "nowhere": "y"}, "de": {"start_post": "x"}}\n'
    )
    (tmp_path / "app" / "templates" / "post.html").write_text(
        "{% call with_agent('post:1') %}x{% endcall %}"
    )
    found = {
        (f.rule, f.where, f.firm, f.text.split(":")[0])
        for f in uxcheck.agent_window_findings(tmp_path, cfg)
    }
    assert ("A6", "app/templates/post.html", False, "with_agent() is no longer needed") in found
    texts = [f.text for f in uxcheck.agent_window_findings(tmp_path, cfg)]
    assert any("'nowhere' is not in WORDS de" in t for t in texts)
    assert any("'nope' is not one of the kit's icons" in t for t in texts)
    assert not any("'start_post'" in t for t in texts)


def test_the_windows_words_are_whole():
    assert_words_complete(pages.UI_WORDS)
    for key in ("agent_greeting_named", "agent_tile_page_ask", "agent_typing", "agent_private"):
        assert key in pages.UI_WORDS["de"] and key in pages.UI_WORDS["en"]
    assert json.dumps(pages.UI_WORDS["de"]["agent_tile_page_ask"]).count("{page}") == 1


# --- faces: AgenticOS's, from the relay's list (plan 057) ---------------------------------


def test_the_faces_come_from_the_relays_list(agents_env, panel_agents, monkeypatch):
    fake = FakeAgents(
        {"Iris": lambda p: "", "Lina": lambda p: ""},
        profiles={"Iris": {"slug": "iris-marketing", "avatar_color": 4, "has_avatar": False}},
    )
    monkeypatch.setattr(panel, "TRANSPORT", fake.transport)
    iris, lina = panel.agents()
    assert (iris.face_seed, iris.color, iris.has_avatar, iris.listed) == (
        "iris-marketing",
        4,
        False,
        "Iris",
    )
    # Not in AgenticOS's list with a handle: the installation's slug, the handle's colour.
    assert (lina.face_seed, lina.color, lina.has_avatar) == ("lina", None, False)


def test_without_the_relay_the_faces_are_the_installations(panel_agents):
    iris = panel.lead_agent()
    assert (iris.face_seed, iris.color) == ("iris", None)


def _face_client(fake, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from tests.test_config import PANEL_V3

    monkeypatch.setattr(panel, "TRANSPORT", fake.transport)
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(PANEL_V3), log_json=False)
    return TestClient(app)


def test_an_uploaded_picture_comes_through_the_relay(
    agents_env, panel_agents, signed_in, monkeypatch
):
    fake = FakeAgents(
        {"Iris": lambda p: ""},
        profiles={"Iris": {"slug": "iris", "avatar_color": None, "has_avatar": True}},
        avatars={"Iris": (b"\x89PNG picture", "image/png")},
    )
    client = _face_client(fake, monkeypatch)
    for _ in range(2):
        found = client.get("/_kit/agent/face/iris", headers=signed_in)
        assert found.status_code == 200 and found.content == b"\x89PNG picture"
        assert found.headers["content-type"] == "image/png"
        assert found.headers["cache-control"] == "private, max-age=3600"
    assert fake.avatar_calls == 1  # an hour in the cache
    assert client.get("/_kit/agent/face/nobody", headers=signed_in).status_code == 404
    assert client.get("/_kit/agent/face/iris").status_code == 401


def test_without_a_picture_the_face_is_the_blob(agents_env, panel_agents, signed_in, monkeypatch):
    from nexpatch_app import faces

    fake = FakeAgents(
        {"Iris": lambda p: ""},
        profiles={"Iris": {"slug": "iris", "avatar_color": 2, "has_avatar": True}},
    )
    found = _face_client(fake, monkeypatch).get("/_kit/agent/face/iris", headers=signed_in)
    assert found.headers["content-type"].startswith("image/svg+xml")
    assert found.text == faces.blob_svg("iris", 2, background=False, motion=False)
