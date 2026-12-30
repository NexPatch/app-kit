"""The agent in the app (infra plan 051, D368) without a database: who the
agents are (NEXPATCH_AGENTS), [agent] panel in app.toml and check, the
items' hook, the prompt, the macros and the routes' answers to a person.
With a database: test_panel_db.py."""

import asyncio
import dataclasses
import json
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import __version__, cli, design, jobs, pages, panel, platform
from nexpatch_app import config as appconfig
from nexpatch_app.testing import PANEL_AGENTS, assert_words_complete
from tests.test_config import AGENT_V3, PANEL_V3

ROOT = Path(__file__).resolve().parent.parent
APP_TOML = """contract = 3
id = "app_1vttp4mhmd"
name = "studio"
kind = "container"
template = "jobs"
owner = "fabian"
tier = "internal"
review_by = "2027-06-01"
title = "Studio"
description = "Posts and videos"
design = "nexpatch/1"
needs = ["database", "volume", "agents"]

[data]
personal = false

[agent]
state = true
panel = {panel}
"""
WORDS = {
    "en": {
        "ask_video": "Ask {agent} for a video from this template",
        "ask_video_text": "Make a video from this template.",
        "ask_changes": "Ask {agent} for changes",
        "step_write": "{agent} writes the script",
    },
    "de": {
        "ask_video": "{agent} um ein Video aus dieser Vorlage bitten",
        "ask_video_text": "Machen Sie ein Video aus dieser Vorlage.",
        "ask_changes": "{agent} um Änderungen bitten",
        "step_write": "{agent} schreibt das Skript",
    },
}


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(panel, "_ABOUT", {})
    monkeypatch.setattr(jobs, "_KIT_KINDS", {})
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(tmp_path / "app.toml"))
    (tmp_path / "app.toml").write_text(APP_TOML.replace("{panel}", "true"))


def _page(monkeypatch, about=None, language="en", path="/posts/7", headers=None, waits=True) -> str:
    monkeypatch.setenv("NEXPATCH_LANGUAGE", language)
    templates = design.templates(ROOT / "tests" / "pages", app_words=WORDS)
    app = FastAPI()

    @app.get("/posts/{post_id}")
    def post(request: Request, post_id: str):
        return pages.render(templates, request, "agent_page.html", about=about, waits=waits)

    return TestClient(app).get(path, headers=headers or {}).text


# --- who ------------------------------------------------------------------------------


def test_agents_come_from_nexpatch_agents_lead_first(monkeypatch):
    assert platform.agents() == [] and platform.lead_agent() is None
    monkeypatch.setenv(
        "NEXPATCH_AGENTS",
        json.dumps(
            [
                {"name": "Bruno", "role": "Editor"},
                {
                    "slug": "iris",
                    "name": "Iris",
                    "role": "Marketing director",
                    "lead": True,
                    "portrait": "/_brand/agents/iris.png",
                },
                {"name": "Nora Docs", "portrait": "https://elsewhere.example/n.png"},
                {"role": "no name"},
                "not an object",
            ]
        ),
    )
    found = platform.agents()
    assert [a.name for a in found] == ["Iris", "Bruno", "Nora Docs"]
    assert [a.lead for a in found] == [True, False, False]
    assert found[0].portrait == "/_brand/agents/iris.png"
    # Only a path of the app's host: the page's CSP loads pictures from itself.
    assert found[2].portrait is None and found[2].initials == "ND"
    assert (found[1].slug, found[1].initials) == ("bruno", "B")
    assert platform.lead_agent() == found[0]


def test_without_a_lead_the_first_leads_and_broken_json_is_no_agent(monkeypatch):
    monkeypatch.setenv("NEXPATCH_AGENTS", json.dumps([{"name": "Nora"}, {"name": "Mira"}]))
    assert [(a.name, a.lead) for a in platform.agents()] == [("Nora", True), ("Mira", False)]
    monkeypatch.setenv("NEXPATCH_AGENTS", "[{")
    assert platform.agents() == []
    monkeypatch.setenv("NEXPATCH_AGENTS", '{"name": "Iris"}')
    assert platform.agents() == []


def test_the_testing_fixture_is_what_apphost_passes(panel_agents):
    assert panel_agents == PANEL_AGENTS
    assert [a.name for a in platform.agents()] == ["Iris", "Lina"]


# --- app.toml and check ----------------------------------------------------------------


def test_panel_in_app_toml_is_no_label():
    cfg = appconfig.parse(PANEL_V3)
    assert cfg.agent == appconfig.AgentFace(state=True, guide="agent.md", panel=True)
    # apphost refuses parts it does not know: the panel stays out of the label.
    assert cfg.labels()["ai.nexpatch.app.agent"] == "state,guide"
    only = appconfig.parse(PANEL_V3 | {"agent": {"panel": True}})
    assert only.agent.panel and only.labels()["ai.nexpatch.app.agent"] == ""


def test_check_says_nothing_about_the_old_panel_key(tmp_path):
    (tmp_path / "app.toml").write_text(cli.app_toml(appconfig.parse(PANEL_V3)))
    (tmp_path / "bare").mkdir()
    lacking = appconfig.parse(AGENT_V3 | {"agent": {"panel": True}})
    assert "agents" not in lacking.needs
    (tmp_path / "bare" / "app.toml").write_text(cli.app_toml(lacking))
    for folder in (tmp_path, tmp_path / "bare"):
        problems, notes = cli.check_folder(folder)
        assert not [n for n in problems + notes if "panel = true" in n]


# --- the items' hook and the prompt --------------------------------------------------------


def test_an_item_resolves_through_the_apps_hook():
    @platform.agent_about("template")
    def template(name: str):
        return (
            platform.About(f"Template {name}", href=f"/templates/{name}")
            if name != "gone"
            else None
        )

    @platform.agent_about("job")
    async def job(job_id: str):
        await asyncio.sleep(0)
        return platform.About("Agent team teaser", conversation="c.1")

    assert panel.resolve("template:flock") == platform.About(
        "Template flock", href="/templates/flock"
    )
    assert panel.resolve("job:42").conversation == "c.1"
    for about in ("template:gone", "post:1", "template", "Template:x", "template:a b"):
        with pytest.raises(panel.AboutGone):
            panel.resolve(about)
    with pytest.raises(ValueError, match="agent_about"):
        platform.agent_about("Post")


def _message(**more) -> panel.Message:
    values = dict(
        id="00000000-0000-0000-0000-000000000001",
        created_at=None,
        who="anna@nexpatch.ai",
        text="Which footage fits?",
        agent="Iris",
        about="template:flock",
        about_title="Flock",
        about_href="/templates/flock",
        answer=None,
        answered_at=None,
        job_id=None,
        job_state="queued",
        failure=None,
    )
    return panel.Message(**(values | more))


def test_the_prompt_names_the_person_the_item_and_the_language(monkeypatch):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    text = panel.prompt(_message(), platform.About("Flock", context="A flock of birds, 9:16."))
    assert text.startswith(
        'anna@nexpatch.ai asks you in the app "Studio", in its chat window, about Flock '
        "(template:flock):"
    )
    assert "\nWhich footage fits?\n" in text
    assert "What the app knows about it:\nA flock of birds, 9:16." in text
    assert "Answer in German" in text and "only through the app's tools" in text
    plain = panel.prompt(_message(about=None, about_title=None), None)
    assert "about" not in plain.splitlines()[0] and "What the app knows" not in plain


def test_a_messages_state_follows_its_job():
    assert _message().state == "pending"
    assert _message(job_state="running", stopping=True).state == "cancelled"
    assert _message(job_state="done", answer="Use the flock clip.").state == "answered"
    assert _message(job_state="failed", failure="agent_answer_failed").state == "failed"
    assert _message(job_state="cancelled").state == "cancelled"


def test_the_kit_kind_is_its_own():
    with pytest.raises(ValueError, match="the kit's own"):
        jobs.register({"agent_ask": jobs.Kind("Mine", ())})
    kind = panel.ask_kind()
    assert (kind.files, kind.review) == (False, False)
    assert [(s.name, s.executor, s.agent) for s in kind.steps] == [("agent_answer", "kit", True)]


# --- the macros ---------------------------------------------------------------------------


def test_the_window_floats_over_every_page(monkeypatch, panel_agents):
    """Plan 057: AgenticOS's launcher and window, drawn by base.html."""
    html = _page(monkeypatch, about="job:7", headers={"x-auth-request-user": "anna.berg"})
    assert f'<link rel="stylesheet" href="/_kit/agent.css?v={__version__}">' in html
    # with_agent draws only the work now: no column beside it.
    assert "np-agent-split" not in html and "<aside" not in html
    assert re.search(
        r'<button type="button" class="np-agent-launch" popovertarget="np-agent-window"'
        r' data-np-state="idle" title="Chat with Iris">',
        html,
    )
    assert re.search(
        r'<section class="np-agent-window" id="np-agent-window" popover="manual" role="dialog"'
        r' aria-label="Iris" data-np-agent data-np-state="idle"',
        html,
    )
    assert html.count('class="np-agent-window"') == 1
    # AgenticOS's faces: the blob drawn from the agent's handle (no picture uploaded).
    launch = html[
        html.index('class="np-agent-launch"') : html.index(
            "</button>", html.index('class="np-agent-launch"')
        )
    ]
    assert 'class="np-agent-face np-agent-face-launch np-agent-alive"' in launch
    assert (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" class="np-agent-blob"'
        in launch
    )
    assert "iris.png" not in html
    assert '<p class="np-agent-name">Iris</p>' in html
    # The welcome greets the person by their first name.
    assert '<h2 class="np-agent-greeting">Hello Anna, I&#39;m Iris. Where do we start?</h2>' in html
    assert '<p class="np-agent-lead">I work with you in this app' in html
    # The page's item goes with every message; so do the page and the way back.
    window = html[html.index('class="np-agent-window"') :]
    assert '<input type="hidden" name="about" value="job:7">' in window
    assert '<input type="hidden" name="back" value="/posts/7">' in window
    assert '<input type="hidden" name="page_path" value="/posts/7">' in window
    assert 'action="/_kit/agent/send" class="np-agent-composer"' in window
    assert 'placeholder="Write to Iris"' in window
    assert "Only you and Iris see this conversation." in window
    for icon in ("message-square-plus", "history", "arrow-up-right", "x", "arrow-up"):
        assert f"/_kit/agent-icons.svg#{icon}" in window, icon
    assert f'<script src="/_kit/agent.js?v={__version__}" defer></script>' in html
    # The kit's tile asks about the page.
    assert "What am I looking at?" in window
    assert "Explain in plain words what I see here" in window


def test_the_start_tiles_come_from_app_toml(monkeypatch, panel_agents, tmp_path):
    (tmp_path / "app.toml").write_text(
        APP_TOML.replace("{panel}", "true")
        + '\n[[agent.start]]\nlabel = "ask_video"\nask = "ask_video_text"\nicon = "film"\n'
    )
    html = _page(monkeypatch, language="de")
    tiles = html[html.index('<ul class="np-agent-tiles">') :]
    tiles = tiles[: tiles.index("</ul>")]
    assert tiles.index("Iris um ein Video aus dieser Vorlage bitten") < tiles.index(
        "Was sehe ich hier?"
    )
    assert 'value="Machen Sie ein Video aus dieser Vorlage.">' in tiles
    assert "icons.svg#film" in tiles and "icons.svg#eye" in tiles


def test_plan_051s_macros_draw_nothing_beside_the_work(monkeypatch, panel_agents):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    templates = design.templates(ROOT / "tests" / "pages", app_words=WORDS)
    page = templates.env.from_string(
        '{% from "nexpatch/agent.html" import agent_panel, agent_bar, with_agent with context %}'
        "<aside>{{ agent_panel(inside=True, waits=False) }}</aside><b>{{ agent_bar() }}</b>"
        "{% call with_agent(waits=False) %}work{% endcall %}"
    ).render(request=None)
    assert page.strip() == "<aside></aside><b></b>work"


def test_ask_buttons_say_the_apps_words_with_the_agents_name(monkeypatch, panel_agents):
    html = _page(monkeypatch, language="de")
    kit_ask, own, prefill = re.findall(
        r'<form method="post" action="([^"]+)" class="np-agent-ask-button"', html
    )
    assert (kit_ask, own, prefill) == ("/_kit/agent/ask", "/jobs/7/changes", "/_kit/agent/ask")
    # The kit's ask opens the window in a new conversation; the app's own does not.
    assert (
        'class="np-agent-ask-button" data-np-agent-send data-np-agent-fresh data-np-busy>' in html
    )
    assert "Iris um ein Video aus dieser Vorlage bitten</button>" in html
    assert (
        '<input type="hidden" name="text" value="Machen Sie ein Video aus dieser Vorlage.">' in html
    )
    assert "Iris um Änderungen bitten</button>" in html
    assert "Nur Sie und Iris sehen diese Unterhaltung." in html


def test_an_ask_button_names_its_item_for_the_composers_chip(monkeypatch, panel_agents):
    """subject and picture travel on the form (escaped): the window shows
    over the composer which item the person asks about (2026-12-21)."""
    html = _page(monkeypatch)
    assert (
        'data-np-agent-prefill data-np-agent-subject="Quote &lt;1:1&gt;"'
        ' data-np-agent-picture="/static/quote.png">' in html
    )
    # The chips wait hidden in the composer, each with a way to take it away.
    assert "data-np-agent-chips hidden></ul>" in html
    assert 'title="Not about this" data-np-agent-chip-clear>' in html
    # A button without them carries neither.
    assert html.count("data-np-agent-prefill data-np-agent-subject=") == 1


def test_add_buttons_gather_items_and_files_need_the_apps_route(monkeypatch, panel_agents):
    """2026-12-22: "Add to Iris" puts one more chip in the message; files can
    be given in the window only where the app said where they go."""
    from nexpatch_app import panel

    monkeypatch.setattr(panel, "_ATTACH", {})
    html = _page(monkeypatch)
    assert (
        '<button type="button" class="secondary np-agent-add" data-np-agent-add="template:quote"'
        ' data-np-agent-subject="Quote &lt;1:1&gt;"' in html
    )
    assert "<span>Add to Iris</span></button>" in html
    assert "data-np-agent-files" not in html and 'data-np-attach=""' in html
    platform.agent_attach("/files/attach", ".png,.pdf")
    html = _page(monkeypatch)
    assert 'data-np-attach="/files/attach"' in html
    assert 'type="file" multiple accept=".png,.pdf" data-np-agent-files>' in html
    with pytest.raises(ValueError):
        platform.agent_attach("https://elsewhere.example/upload")


def test_a_message_about_several_items_names_each_in_the_prompt():
    import datetime as dt
    import uuid

    from nexpatch_app import panel

    message = panel.Message(
        id=uuid.uuid4(),
        created_at=dt.datetime.now(dt.UTC),
        who="Anna",
        text="Make something new from these",
        agent="Iris",
        about="saved:1",
        about_title="Agent team teaser",
        about_href="/templates/saved/1",
        answer=None,
        answered_at=None,
        job_id=None,
        job_state=None,
        failure=None,
        also=[
            {"about": "library:2", "title": "Brand brief", "href": "/materials/2"},
            {"about": "library:3", "title": "Team photo", "href": "/materials/3"},
        ],
    )
    assert [i["about"] for i in message.items] == ["saved:1", "library:2", "library:3"]
    text = panel.prompt(
        message,
        platform.About("Agent team teaser", "A saved video template."),
        [platform.About("Brand brief", "Its words: launch in January."), None],
    )
    assert (
        "about these items together: Agent team teaser (saved:1); Brand brief (library:2);"
        " Team photo (library:3)" in text
    )
    assert "About saved:1:\nA saved video template." in text
    assert "About library:2:\nIts words: launch in January." in text
    assert "About library:3" not in text  # gone meanwhile: named, no facts


def test_a_problem_of_the_last_ask_shows_in_the_window(monkeypatch, panel_agents):
    html = _page(monkeypatch, path="/posts/7?np-ask=busy&tab=2")
    assert 'role="alert">Iris still works on your last questions.' in html
    # The way back keeps the page's own query, never the problem.
    assert '<input type="hidden" name="back" value="/posts/7?tab=2">' in html
    assert "still works" not in _page(monkeypatch, path="/posts/7?np-ask=nonsense")


def test_no_window_without_agents_or_with_window_false(monkeypatch, tmp_path):
    html = _page(monkeypatch)
    assert "np-agent-launch" not in html and "np-agent-window" not in html
    assert "np-agent-ask-button" not in html  # no agent, no name for the button
    monkeypatch.setenv("NEXPATCH_AGENTS", json.dumps(PANEL_AGENTS))
    # Plan 057: panel = false changes nothing (the window is on by default) ...
    (tmp_path / "app.toml").write_text(APP_TOML.replace("{panel}", "false"))
    assert "np-agent-window" in _page(monkeypatch)
    # ... window = false turns it off.
    (tmp_path / "app.toml").write_text(APP_TOML.replace("panel = {panel}", "window = false"))
    html = _page(monkeypatch)
    assert "np-agent-window" not in html and "/_kit/agent/ask" not in html
    assert 'action="/jobs/7/changes"' in html  # the app's own route still works


def test_the_panels_words_are_whole():
    assert_words_complete(pages.UI_WORDS)


# --- the routes -------------------------------------------------------------------------------


def _client(config=PANEL_V3) -> TestClient:
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(config), log_json=False, words=WORDS)
    return TestClient(app)


def test_the_routes_come_with_the_window_only():
    without = _client(AGENT_V3 | {"agent": AGENT_V3["agent"] | {"window": False}})
    # The kit's static files answer there: no route takes a question.
    assert without.post("/_kit/agent/ask").status_code in (404, 405)
    assert "agent_ask" not in jobs.kit_kinds()
    _client()
    assert "agent_ask" in jobs.kit_kinds()


def test_a_person_must_be_signed_in_and_sees_pages(panel_agents):
    client = _client()
    answer = client.post("/_kit/agent/ask", data={"text": "Hi"}, headers={"accept": "text/html"})
    assert answer.status_code == 401 and "<h1>Please sign in</h1>" in answer.text
    assert client.get("/_kit/agent/thread").status_code == 401


def test_problems_go_back_to_the_page_with_a_303(panel_agents, signed_in):
    client = _client()
    head = {**signed_in, "referer": "http://testserver/posts/7?tab=2"}
    empty = client.post(
        "/_kit/agent/ask", data={"text": "  "}, headers=head, follow_redirects=False
    )
    assert empty.status_code == 303
    assert empty.headers["location"] == "/posts/7?tab=2&np-ask=empty#np-agent-thread"
    long = client.post(
        "/_kit/agent/ask",
        data={"text": "x" * 2001, "back": "/posts/7"},
        headers=signed_in,
        follow_redirects=False,
    )
    assert long.headers["location"] == "/posts/7?np-ask=long#np-agent-thread"
    gone = client.post(
        "/_kit/agent/ask",
        data={"text": "Hi", "about": "post:9", "back": "//elsewhere.example/"},
        headers=signed_in,
        follow_redirects=False,
    )
    assert gone.headers["location"] == "/?np-ask=gone#np-agent-thread"


def test_without_an_agent_or_a_database_the_ask_says_so(signed_in, monkeypatch):
    client = _client()
    for _ in range(2):
        answer = client.post(
            "/_kit/agent/ask",
            data={"text": "Hi", "back": "/"},
            headers=signed_in,
            follow_redirects=False,
        )
        assert answer.headers["location"] == "/?np-ask=none#np-agent-thread"
        monkeypatch.setenv("NEXPATCH_AGENTS", json.dumps(PANEL_AGENTS))  # no database


def test_another_sites_post_is_refused(panel_agents, signed_in):
    answer = _client().post(
        "/_kit/agent/ask",
        data={"text": "Hi"},
        headers={**signed_in, "origin": "https://evil.example"},
    )
    assert answer.status_code == 403


def test_now_without_a_database_is_empty(panel_agents):
    now = platform.agent_now()
    assert now.agent.name == "Iris" and now.working == [] and now.waiting == []


# --- the kit's own pages: the workspace layout and a briefing's Today -----------------


def _workspace(monkeypatch, about=None) -> str:
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    templates = design.templates(ROOT / "tests" / "pages", app_words=WORDS)
    app = FastAPI()

    @app.get("/jobs/{job_id}")
    def job(request: Request, job_id: str):
        return pages.render(templates, request, "agent_workspace.html", about=about)

    return TestClient(app).get("/jobs/7").text


def test_a_workspace_names_its_item_for_the_window(monkeypatch, panel_agents):
    html = _workspace(monkeypatch, about="job:7")
    # The work takes the width; the window floats over it (D405).
    assert '<div class="np-workspace">' in html and "<aside" not in html
    window = html[html.index('class="np-agent-window"') :]
    assert '<input type="hidden" name="about" value="job:7">' in window


def test_a_workspace_without_agents_is_the_work_alone(monkeypatch):
    html = _workspace(monkeypatch)
    assert '<div class="np-workspace">' in html and "<aside" not in html


def test_a_briefings_today_has_the_window(monkeypatch, panel_agents):
    from nexpatch_app import briefing
    from tests.test_briefing import DEV, MONDAY, week_data

    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    app = FastAPI()
    briefing.mount(
        app,
        briefing.parse_week(week_data()),
        store=briefing.MemoryStore(),
        now=lambda: MONDAY,
        app_name="briefing-dev",
        app_title="Dev-Briefing",
    )
    html = TestClient(app).get("/", headers=DEV).text
    assert html.index("<h1>Heute</h1>") < html.index('<section class="np-agent-window"')
    assert 'placeholder="An Iris schreiben"' in html


def test_the_panel_keeps_the_kind_and_adds_the_extra(monkeypatch):
    """app-kit#145: an app's own state no longer turns failed items into
    "needs you", and @platform.state_extra joins it, failed last."""
    from nexpatch_app import agent

    monkeypatch.setattr(agent, "_registry", {})
    platform.state(
        lambda: {
            "summary": "s",
            "attention": [
                {"title": "Broken cut", "href": "/jobs/1", "kind": "failed"},
                {"title": "Draft 18", "href": "/p/18"},
            ],
        }
    )
    platform.state_extra(
        lambda: [{"title": "Otto reel", "why": "Otto changed", "href": "/library/7"}]
    )
    waiting = panel._waiting(pages.Words())
    assert [(w.title, w.state) for w in waiting] == [
        ("Draft 18", "needs"),
        ("Otto reel", "needs"),
        ("Broken cut", "failed"),
    ]


def test_a_broken_extra_never_breaks_the_panel(monkeypatch, caplog):
    from nexpatch_app import agent

    monkeypatch.setattr(agent, "_registry", {})
    platform.state(lambda: {"summary": "s", "attention": [{"title": "Draft 18"}]})

    def broken():
        raise RuntimeError("no library")

    platform.state_extra(broken)
    assert [w.title for w in panel._waiting(pages.Words())] == ["Draft 18"]
    assert "state_extra failed" in caplog.text


def test_more_than_three_waiting_go_behind_a_summary(monkeypatch, panel_agents):
    """The window's activity shows three waiting items, the rest behind "N more"
    (UX L3; #155, now in the window of plan 057, its activity 2026-12-22)."""
    waiting = [
        panel.Waiting(f"Post {n}", "waits for review", f"/jobs/{n}", None, "needs")
        for n in range(1, 6)
    ]
    real = panel.agent_now
    monkeypatch.setattr(
        panel,
        "agent_now",
        lambda **kw: panel.AgentNow(real(**kw).agent, [], waiting),
    )
    html = _page(monkeypatch, about="job:7")
    shown, more = html.split('<details class="np-agent-more">')
    assert all(f">Post {n}</a>" in shown for n in (1, 2, 3)) and ">Post 4</a>" not in shown
    assert "<summary>2 more</summary>" in more
    assert ">Post 4</a>" in more and ">Post 5</a>" in more


def test_the_status_line_opens_what_the_agent_does(monkeypatch, panel_agents):
    """2026-12-22: one calm line ("2 in progress · Storyboard: Part two"),
    a button that opens the activity: each job with what it is, its title,
    the app's line of what happens now and since when; what waits after."""
    import datetime as dt
    import uuid

    started = dt.datetime(2026, 12, 22, 9, 0, tzinfo=dt.UTC)
    working = [
        panel.Work(uuid.uuid4(), "storyboard", "draw", "", "Part two", "", "/jobs/a", started,
                   what="Storyboard", subject="Part two", doing="Draws the storyboard", detail="Asks the team"),
        panel.Work(uuid.uuid4(), "post", "direct", "", "Webinar", "", "/jobs/b", None,
                   what="Post", subject="Webinar", doing="Makes the post"),
    ]  # fmt: skip
    waiting = [panel.Waiting("Cut 1", "waits for review", "/jobs/c", None, "needs")]
    real = panel.agent_now
    monkeypatch.setattr(
        panel, "agent_now", lambda **kw: panel.AgentNow(real(**kw).agent, working, waiting)
    )
    html = _page(monkeypatch, about="job:7")
    status = html[html.index('class="np-agent-status np-agent-status-working"') :]
    status = status[: status.index("</button>")]
    assert 'aria-controls="np-agent-activity"' in status
    assert (
        '<span class="np-agent-status-count">2 in progress</span> · <strong>Storyboard</strong>: Part two'
        in status
    )
    assert "+1" not in html and "np-agent-status-more" not in html
    panel_html = html[html.index('id="np-agent-activity"') :]
    assert "<strong>Storyboard</strong> · Part two" in panel_html
    assert 'Asks the team · <time datetime="2026-12-22T09:00:00+00:00" data-np-since>' in panel_html
    assert "Makes the post" in panel_html  # no detail of the app's: the step's words
    assert 'href="/jobs/c">Cut 1</a>' in panel_html  # then what waits for you


def test_the_apps_detail_names_what_happens_now(monkeypatch):
    import uuid

    job = type("J", (), {"id": uuid.uuid4()})()
    monkeypatch.setattr(panel, "_DETAIL", [])
    assert panel._detail(job) == ""
    platform.agent_detail(lambda job_id: "Renders 9:16, 1 of 2\nand more")
    assert panel._detail(job) == "Renders 9:16, 1 of 2 and more"

    def broken(job_id):
        raise RuntimeError("no")

    platform.agent_detail(broken)
    assert panel._detail(job) == ""  # the window never breaks for it


def test_a_page_that_lists_what_waits_leaves_it_out_of_the_panel(monkeypatch, panel_agents):
    """An overview lists what waits itself: with_agent(waits=False) leaves it
    out of the window's strip; the launcher still says something waits."""
    waiting = [panel.Waiting("Post 1", "waits for review", "/jobs/1", None, "needs")]
    real = panel.agent_now
    monkeypatch.setattr(
        panel, "agent_now", lambda **kw: panel.AgentNow(real(**kw).agent, [], waiting)
    )
    assert ">Post 1</a>" in _page(monkeypatch, about="job:7")
    html = _page(monkeypatch, about="job:7", waits=False)
    assert ">Post 1</a>" not in html and "Waits for you" not in html
    assert 'data-np-state="needs"' in html
    assert 'class="np-agent-launch-count" aria-hidden="true" data-np-agent-count>1</span>' in html


# --- only the window talks (Studio 2026-12-20) ------------------------------------------


def _note_page(monkeypatch) -> str:
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    templates = design.templates(ROOT / "tests" / "pages", app_words=WORDS)
    app = FastAPI()

    @app.get("/jobs/7")
    def job(request: Request):
        return pages.render(
            templates,
            request,
            "agent_note_page.html",
            note_text="Bruno checked the <b>headline</b>.",
        )

    return TestClient(app).get("/jobs/7").text


def test_an_items_note_shows_in_the_window_as_text(monkeypatch, panel_agents):
    html = _note_page(monkeypatch)
    window = html[html.index('id="np-agent-window"') :]
    assert "<summary>Note from Iris</summary>" in window
    assert "Bruno checked the &lt;b&gt;headline&lt;/b&gt;." in window
    assert "np-agent-note" not in _page(monkeypatch)  # no note, no fold


def test_a_button_that_fills_the_window_instead_of_sending(monkeypatch, panel_agents):
    html = _note_page(monkeypatch)
    button = html[html.index('class="np-agent-ask-button"') :]
    button = button[: button.index("</form>")]
    assert button.startswith('class="np-agent-ask-button" data-np-agent-prefill>')
    assert "data-np-agent-send" not in button and " data-np-busy>" not in button
    assert '<input type="hidden" name="about" value="template:flock">' in button


def test_waits_false_leaves_what_waits_out_of_the_window_everywhere(monkeypatch, panel_agents):
    from nexpatch_app import frame

    waiting = [panel.Waiting("Post 1", "waits for review", "/jobs/1", None, "needs")]
    real = panel.agent_now
    monkeypatch.setattr(
        panel, "agent_now", lambda **kw: panel.AgentNow(real(**kw).agent, [], waiting)
    )
    assert ">Post 1</a>" in _page(monkeypatch, about="job:7")
    cfg = frame._app_config()
    off = dataclasses.replace(cfg, agent=dataclasses.replace(cfg.agent, waits=False))
    monkeypatch.setattr(frame, "_app_config", lambda: off)
    html = _page(monkeypatch, about="job:7")
    assert ">Post 1</a>" not in html and "Waits for you" not in html
    # The launcher's number still says it.
    assert 'class="np-agent-launch-count" aria-hidden="true" data-np-agent-count>1</span>' in html


def test_agent_waits_in_app_toml():
    from tests.test_config import PANEL_V3

    assert appconfig.parse(PANEL_V3).agent.waits is True
    off = appconfig.parse(PANEL_V3 | {"agent": PANEL_V3["agent"] | {"waits": False}})
    assert off.agent.waits is False
    with pytest.raises(appconfig.AppTomlError, match="agent.waits"):
        appconfig.parse(PANEL_V3 | {"agent": PANEL_V3["agent"] | {"waits": "no"}})


def test_the_window_says_in_one_line_what_the_agent_does(monkeypatch, panel_agents):
    html = _page(monkeypatch, about="job:7", headers={"x-auth-request-user": "anna.berg"})
    head = html[html.index('class="np-agent-head"') : html.index('class="np-agent-body"')]
    assert '<p class="np-agent-name">Iris</p>' in head
    # Idle: the agent's role under its name; no "Now" counter, no disclosure.
    assert re.search(r'<p class="np-agent-status">[^<]+</p>', head)
    assert "np-agent-strip" not in html and "Now" not in head
    assert "data-np-agent-history" in head and "np-agent-menu" not in head
