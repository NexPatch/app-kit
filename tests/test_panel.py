"""The agent in the app (infra plan 051, D368) without a database: who the
agents are (NEXPATCH_AGENTS), [agent] panel in app.toml and check, the
items' hook, the prompt, the macros and the routes' answers to a person.
With a database: test_panel_db.py."""

import asyncio
import json
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import cli, design, jobs, pages, panel, platform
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


def test_check_warns_what_the_panel_lacks():
    assert cli.panel_warnings(appconfig.parse(PANEL_V3)) == []
    lacking = appconfig.parse(AGENT_V3 | {"agent": {"panel": True}})
    found = "\n".join(cli.panel_warnings(lacking))
    # Its state is rule S9's; here only what the questions need.
    assert "state" not in found
    assert 'needs "agents"' in found and 'needs "database"' not in found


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
        'anna@nexpatch.ai asks you in the app "Studio", in its agent panel, about Flock '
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


def test_the_panel_beside_the_work(monkeypatch, panel_agents):
    html = _page(monkeypatch, about="job:7")
    assert '<link rel="stylesheet" href="/_kit/agent.css">' in html
    assert '<div class="np-agent-split np-agent-on">' in html
    assert '<div class="np-agent-work">' in html
    # A popover: a column where the page is wide, a sheet over it from the bar.
    assert '<aside class="np-agent" id="np-agent" popover aria-label="Iris in this app">' in html
    assert re.search(r'<button type="button" class="np-agent-bar" popovertarget="np-agent"', html)
    assert 'popovertargetaction="hide">Close panel</button>' in html
    assert re.search(r'<div class="np-agent-in" data-np-agent data-np-state="idle"', html)
    assert '<img src="/_brand/agents/iris.png" alt="">' in html
    assert '<p class="np-agent-name">Iris</p>' in html and "Marketing director" in html
    # Lina has no portrait: her initials, named for screen readers.
    assert 'role="img" aria-label="Lina" title="Lina">L</span>' in html
    assert "Nothing runs right now." in html  # no database here
    assert '<form method="post" action="/_kit/agent/ask" class="np-agent-ask" data-np-busy>' in html
    assert '<input type="hidden" name="about" value="job:7">' in html
    assert '<input type="hidden" name="back" value="/posts/7">' in html
    assert 'placeholder="Ask Iris …"' in html
    assert "Everyone in this app sees the questions and answers." in html
    assert "No questions yet." in html
    assert '<script src="/_kit/agent.js" defer></script>' in html
    assert 'data-np-agent-thread-url="/_kit/agent/thread?about=job%3A7"' in html


def test_inside_a_panel_of_the_page_only_the_content(monkeypatch, panel_agents):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    templates = design.templates(ROOT / "tests" / "pages", app_words=WORDS)
    page = templates.env.from_string(
        '{% from "nexpatch/agent.html" import agent_panel, agent_bar with context %}'
        "<aside>{{ agent_panel(inside=True) }}</aside><button>{{ agent_bar() }}</button>"
    ).render(request=None)
    assert "popover" not in page and "np-agent-close" not in page
    assert '<div class="np-agent-in" data-np-agent' in page
    assert '<span class="np-agent-bar-name">Iris</span>' in page


def test_ask_buttons_say_the_apps_words_with_the_agents_name(monkeypatch, panel_agents):
    html = _page(monkeypatch, language="de")
    kit_ask, own = re.findall(
        r'<form method="post" action="([^"]+)" class="np-agent-ask-button"', html
    )
    assert (kit_ask, own) == ("/_kit/agent/ask", "/jobs/7/changes")
    assert "Iris um ein Video aus dieser Vorlage bitten</button>" in html
    assert (
        '<input type="hidden" name="text" value="Machen Sie ein Video aus dieser Vorlage.">' in html
    )
    assert "Iris um Änderungen bitten</button>" in html
    assert "Frage senden" in html and "Alle in dieser App sehen Fragen und Antworten." in html


def test_a_problem_of_the_last_ask_shows_at_the_box(monkeypatch, panel_agents):
    html = _page(monkeypatch, path="/posts/7?np-ask=busy&tab=2")
    assert 'role="alert">Iris still works on your last questions.' in html
    assert 'aria-invalid="true"' in html
    # The way back keeps the page's own query, never the problem.
    assert '<input type="hidden" name="back" value="/posts/7?tab=2">' in html
    assert "aria-invalid" not in _page(monkeypatch, path="/posts/7?np-ask=nonsense")


def test_no_panel_without_agents_or_without_panel_in_app_toml(monkeypatch, tmp_path):
    html = _page(monkeypatch)
    assert "np-agent-split" not in html and "<aside" not in html
    assert "np-agent-ask-button" not in html  # no agent, no name for the button
    monkeypatch.setenv("NEXPATCH_AGENTS", json.dumps(PANEL_AGENTS))
    (tmp_path / "app.toml").write_text(APP_TOML.replace("{panel}", "false"))
    html = _page(monkeypatch)
    assert "<aside" not in html and "/_kit/agent/ask" not in html
    assert 'action="/jobs/7/changes"' in html  # the app's own route still works


def test_the_panels_words_are_whole():
    assert_words_complete(pages.UI_WORDS)


# --- the routes -------------------------------------------------------------------------------


def _client(config=PANEL_V3) -> TestClient:
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(config), log_json=False, words=WORDS)
    return TestClient(app)


def test_the_routes_come_with_the_panel_only():
    without = _client(AGENT_V3)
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


def test_a_workspace_has_the_agent_panel_by_default(monkeypatch, panel_agents):
    html = _workspace(monkeypatch, about="job:7")
    assert '<div class="np-workspace" data-np-panel>' in html
    aside = html[html.index('<aside class="np-panel"') : html.index("</aside>")]
    # Only the content: the workspace's aside, close button and bar are its own.
    assert '<div class="np-agent-in" data-np-agent' in aside and "np-agent-close" not in aside
    assert 'data-np-agent-thread-url="/_kit/agent/thread?about=job%3A7"' in aside
    assert '<input type="hidden" name="about" value="job:7">' in aside
    bar = html[html.index('class="np-panel-bar"') :]
    assert '<span class="np-agent-barline" data-np-state="idle">' in bar
    assert '<span class="np-agent-bar-open">Open panel</span>' in bar


def test_a_workspace_without_agents_is_the_work_alone(monkeypatch):
    html = _workspace(monkeypatch)
    assert '<div class="np-workspace">' in html and "<aside" not in html


def test_a_briefings_today_has_the_panel(monkeypatch, panel_agents):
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
    work = html.index('<div class="np-agent-work">')
    assert work < html.index("<h1>Heute</h1>") < html.index('<aside class="np-agent"')
    assert 'placeholder="Iris etwas fragen …"' in html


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
    """The panel keeps "now" and the ask box in view: three waiting items,
    the rest behind "N more" (UX L3)."""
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
    assert '<summary class="small">2 more</summary>' in more
    assert ">Post 4</a>" in more and ">Post 5</a>" in more


def test_a_page_that_lists_what_waits_leaves_it_out_of_the_panel(monkeypatch, panel_agents):
    """An overview lists what waits itself: its panel shows "now" and the ask
    box only (waits=False); the panel's state still says something waits."""
    waiting = [panel.Waiting("Post 1", "waits for review", "/jobs/1", None, "needs")]
    real = panel.agent_now
    monkeypatch.setattr(
        panel, "agent_now", lambda **kw: panel.AgentNow(real(**kw).agent, [], waiting)
    )
    assert ">Post 1</a>" in _page(monkeypatch, about="job:7")
    html = _page(monkeypatch, about="job:7", waits=False)
    assert ">Post 1</a>" not in html and "Waits for you" not in html
    assert 'data-np-state="needs"' in html
