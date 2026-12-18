"""The agent in the app (infra plan 051, D368) on Postgres: a question
becomes the kit's job, the worker asks the agent through a fake relay, the
thread keeps the answer; "now" and "waits for you" from the app's jobs.
Skipped without TEST_DATABASE_URL."""

import datetime as dt
from uuid import UUID

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import agent as face
from nexpatch_app import config as appconfig
from nexpatch_app import design, jobs, pages, panel, platform
from nexpatch_app.jobs import queue
from tests.test_config import PANEL_V3
from tests.test_jobs_db import drop_queue
from tests.test_panel import APP_TOML, ROOT, WORDS

KINDS = {
    "script": jobs.Kind(
        "Script",
        (
            jobs.Step("write", run=lambda job, folder: "wrote", agent=True),
            jobs.Step("fetch", run=lambda job, folder: "fetched"),
        ),
        review=True,
    ),
    "export": jobs.Kind("Export", (jobs.Step("pack", run=lambda job, folder: "packed"),)),
}


@pytest.fixture
def thread_db(database_url, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(tmp_path / "app.toml"))
    (tmp_path / "app.toml").write_text(APP_TOML.replace("{panel}", "true"))
    monkeypatch.setattr(panel, "_ABOUT", {})
    monkeypatch.setattr(face, "_registry", {})
    monkeypatch.setattr(jobs, "_KIT_KINDS", {})
    drop_queue()
    with platform.connect() as conn:
        jobs.migrate(conn)
    jobs.register(KINDS)
    jobs.register_kit(panel.ASK_KIND, panel.ask_kind())
    yield
    jobs.register({})
    drop_queue()


def _worker() -> jobs.Worker:
    return jobs.Worker()


def test_a_question_is_answered_through_the_relay(thread_db, agent_relay):
    agent_relay.agents["Iris"] = lambda prompt: "Use the flock clip, 12 seconds."
    message_id = panel.ask("Which footage fits?", "anna@nexpatch.ai")
    (message,) = platform.agent_thread()
    assert (message.id, message.state, message.agent, message.about) == (
        message_id,
        "pending",
        "Iris",
        None,
    )
    # The question is the kit's own job: never in the app's lists or counts.
    assert jobs.recent() == [] and jobs.counts() == {}
    assert _worker().run_one() is None  # an app loop never takes it
    assert _worker().run_one(kit=True).id == message.job_id
    (message,) = platform.agent_thread()
    assert (message.state, message.answer) == ("answered", "Use the flock clip, 12 seconds.")
    ((name, prompt, user),) = agent_relay.prompts
    assert (name, user) == ("Iris", "anna@nexpatch.ai")
    assert prompt.startswith('anna@nexpatch.ai asks you in the app "Studio"')
    assert "\nWhich footage fits?\n" in prompt
    job = jobs.get(message.job_id)
    assert job.state == "done" and job.kind == "agent_ask" and job.created_by == "anna@nexpatch.ai"


def test_a_thread_per_item_continues_its_conversation(thread_db, agent_relay):
    @platform.agent_about("template")
    def template(name: str):
        return platform.About(f"Template {name}", context="16:9, 20 s", href=f"/templates/{name}")

    @platform.agent_about("job")
    def job(job_id: str):
        return platform.About("Agent team teaser", conversation="stage-conversation")

    panel.ask("First?", "anna@nexpatch.ai", "template:flock")
    _worker().run_one(kit=True)
    panel.ask("And then?", "anna@nexpatch.ai", "template:flock")
    _worker().run_one(kit=True)
    panel.ask("About the app?", "ben@nexpatch.ai")
    _worker().run_one(kit=True)
    panel.ask("The stage?", "ben@nexpatch.ai", "job:42")
    _worker().run_one(kit=True)
    with platform.connect() as conn:
        rows = conn.execute(
            "SELECT text, about, about_title, about_href, conversation FROM kit_agent_messages"
            " ORDER BY created_at"
        ).fetchall()
    assert rows == [
        ("First?", "template:flock", "Template flock", "/templates/flock", "conversation-1"),
        ("And then?", "template:flock", "Template flock", "/templates/flock", "conversation-1"),
        ("About the app?", None, None, None, "conversation-3"),
        ("The stage?", "job:42", "Agent team teaser", None, "stage-conversation"),
    ]
    assert "What the app knows about it:\n16:9, 20 s" in agent_relay.prompts[0][1]
    assert [m.text for m in platform.agent_thread("template:flock")] == ["And then?", "First?"]
    assert len(platform.agent_thread()) == 4


def test_a_failed_run_and_a_gone_item_fail_in_words(thread_db, agent_relay):
    gone = {"now": False}

    @platform.agent_about("post")
    def post(post_id: str):
        return None if gone["now"] else platform.About("Post 1")

    del agent_relay.agents["Iris"]  # the relay answers 403: not granted
    panel.ask("Hello?", "anna@nexpatch.ai")
    _worker().run_one(kit=True)
    panel.ask("This post?", "anna@nexpatch.ai", "post:1")
    gone["now"] = True
    _worker().run_one(kit=True)
    gone_one, failed = platform.agent_thread()
    assert (failed.state, failed.failure) == ("failed", "agent_answer_failed")
    assert (gone_one.state, gone_one.failure) == ("failed", "agent_answer_gone")
    assert jobs.retry(failed.job_id, "anna@nexpatch.ai") is None  # a question is asked again


def test_a_person_has_at_most_three_open_questions(thread_db, agent_relay):
    for n in range(panel.OPEN_MAX):
        panel.ask(f"Question {n}", "anna@nexpatch.ai")
    with pytest.raises(panel.TooManyOpen):
        panel.ask("One more", "anna@nexpatch.ai")
    panel.ask("Mine", "ben@nexpatch.ai")  # others still ask


def test_now_and_what_waits_come_from_the_apps_jobs(thread_db, panel_agents):
    @platform.agent_about("job")
    def job(job_id: str):
        return platform.About("Agent team teaser", href=f"/jobs/{job_id}")

    review = jobs.create("script", {}, "anna@nexpatch.ai")
    failed = jobs.create("script", {}, "anna@nexpatch.ai")
    with platform.connect() as conn:
        conn.execute(
            "UPDATE jobs SET state = 'needs_review', finished_at = now() WHERE id = %s", (review,)
        )
        conn.execute(
            "UPDATE jobs SET state = 'failed', finished_at = now(), created_at = now() - interval"
            " '1 hour' WHERE id = %s",
            (failed,),
        )
    working = jobs.create("script", {}, "ben@nexpatch.ai")
    pack = jobs.create("export", {}, "ben@nexpatch.ai")
    for _ in (working, pack):
        found = queue.claim()
        found.steps[0].update(state="running", started=queue.now())
        queue.progress(found.id, found.steps, "started")
    now = platform.agent_now(words=WORDS)
    assert now.agent.name == "Iris"
    # Only the step Iris does is hers; the export's step is not an agent's.
    ((work,),) = [now.working]
    assert (work.job, work.text) == (working, "Iris writes the script for Agent team teaser")
    assert (work.before, work.title, work.after) == (
        "Iris writes the script for ",
        "Agent team teaser",
        "",
    )
    assert work.href == f"/jobs/{working}"
    # Needs you first (F3), although the failed one is older.
    assert [(w.state, w.why) for w in now.waiting] == [
        ("needs", "waits for review"),
        ("failed", "failed"),
    ]
    assert now.waiting[0].href == f"/jobs/{review}"


def test_now_without_a_step_word_and_the_apps_own_state(thread_db, panel_agents, monkeypatch):
    working = jobs.create("script", {}, "ben@nexpatch.ai")
    found = queue.claim()
    found.steps[0].update(state="running", started=queue.now())
    queue.progress(found.id, found.steps, "started")
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    (work,) = platform.agent_now().working
    assert (work.job, work.text) == (working, "Iris arbeitet an Script")

    @platform.state
    async def state():
        return {
            "summary": "1 Entwurf wartet",
            "attention": [{"title": "Advent 18", "why": "wartet auf Freigabe", "href": "/p/18"}],
        }

    (waiting,) = platform.agent_now().waiting
    assert (waiting.title, waiting.href, waiting.state) == ("Advent 18", "/p/18", "needs")


def _app() -> FastAPI:
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(PANEL_V3), log_json=False, words=WORDS)
    templates = design.templates(ROOT / "tests" / "pages", app_words=WORDS)

    @app.get("/posts/{post_id}")
    def post(request: Request, post_id: str):
        return pages.render(templates, request, "agent_page.html", about=None)

    return app


def test_ask_on_the_page_then_the_answer_in_the_panel(thread_db, agent_relay, signed_in):
    agent_relay.agents["Iris"] = lambda prompt: "Yes.\nThe flock clip fits."
    client = TestClient(_app())
    answer = client.post(
        "/_kit/agent/ask",
        data={"text": "Does it fit?", "back": "/posts/7"},
        headers=signed_in,
        follow_redirects=False,
    )
    assert (answer.status_code, answer.headers["location"]) == (303, "/posts/7#np-agent-thread")
    page = client.get("/posts/7", headers=signed_in).text
    assert "data-np-pending" in page and "Iris answers …" in page
    assert "Cancel question" in page  # it is Anna's own question
    assert (
        "Cancel question"
        not in client.get(
            "/posts/7", headers={**signed_in, "X-Auth-Request-Email": "ben@nexpatch.ai"}
        ).text
    )
    state = client.get("/_kit/agent/thread?format=json", headers=signed_in).json()
    assert state["pending"] and state["agent"] == "Iris"
    assert state["messages"][0]["text"] == "Does it fit?"
    _worker().run_one(kit=True)
    fragment = client.get("/_kit/agent/thread", headers=signed_in).text
    assert fragment.lstrip().startswith('<li class="np-agent-msg np-agent-msg-answered">')
    assert '<div class="np-agent-a-text">Yes.\nThe flock clip fits.</div>' in fragment
    assert "data-np-pending" not in fragment


def test_a_question_is_cancelled_by_the_one_who_asked(thread_db, agent_relay, signed_in):
    client = TestClient(_app())
    message_id = panel.ask("Never mind?", "anna@nexpatch.ai")
    other = client.post(
        "/_kit/agent/cancel",
        data={"message": str(message_id)},
        headers={**signed_in, "X-Auth-Request-Email": "ben@nexpatch.ai", "accept": "text/html"},
    )
    assert other.status_code == 403 and "Only the person who asked" in other.text
    for _ in range(2):  # again: nothing changes (N5)
        done = client.post(
            "/_kit/agent/cancel",
            data={"message": str(message_id)},
            headers={**signed_in, "referer": "http://testserver/posts/7"},
            follow_redirects=False,
        )
        assert done.headers["location"] == "/posts/7#np-agent-thread"
    (message,) = platform.agent_thread()
    assert message.state == "cancelled"
    assert _worker().run_one(kit=True) is None
    missing = client.post(
        "/_kit/agent/cancel",
        data={"message": "00000000-0000-0000-0000-000000000000"},
        headers=signed_in,
    )
    assert missing.status_code == 404


def test_cancelled_while_the_agent_answers_keeps_no_answer(thread_db, agent_relay):
    def answer(prompt):
        (message,) = platform.agent_thread()
        jobs.cancel(message.job_id)
        return "Too late."

    agent_relay.agents["Iris"] = answer
    panel.ask("Slow?", "anna@nexpatch.ai")
    job = _worker().run_one(kit=True)
    (message,) = platform.agent_thread()
    assert (message.state, message.answer) == ("cancelled", None)
    assert jobs.get(job.id).state == "cancelled"


def test_questions_asked_back_show_in_the_answer(thread_db, agent_relay):
    agent_relay.agents["Iris"] = lambda prompt: {
        "output": "I can do both.",
        "questions": [{"tool_call_id": "t1", "question": "9:16 or 16:9?"}],
    }
    panel.ask("A video?", "anna@nexpatch.ai")
    _worker().run_one(kit=True)
    (message,) = platform.agent_thread()
    assert message.answer == "I can do both.\n\nIris asks back:\n\n– 9:16 or 16:9?"


def test_the_message_and_its_job_are_written_together(thread_db, agent_relay):
    message_id = panel.ask("Atomic?", "anna@nexpatch.ai")
    message = panel.get_message(message_id)
    job = jobs.get(message.job_id)
    assert job.input == {"message": str(message_id)} and job.state == "queued"
    assert isinstance(message.created_at, dt.datetime) and isinstance(message.job_id, UUID)
