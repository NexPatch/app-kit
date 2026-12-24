"""The agent window (infra plan 057; before it plan 051) on Postgres: a
message becomes the kit's job in the person's own conversation, the worker
follows the run through a fake relay (its events, else a poll), the
conversation keeps the answer; the window's routes; "now" and "waits for
you" from the app's jobs. Skipped without TEST_DATABASE_URL."""

import datetime as dt
import json
from uuid import UUID

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import agent as face
from nexpatch_app import config as appconfig
from nexpatch_app import design, jobs, pages, panel, platform
from nexpatch_app.jobs import queue
from nexpatch_app.testing import FakeAgents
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


ANNA = "anna@nexpatch.ai"
BEN = "ben@nexpatch.ai"


def _only(who: str = ANNA) -> list[panel.Message]:
    """The messages of the person's latest conversation, oldest first."""
    (latest, *_) = panel.conversations(who)
    return panel.messages(latest.id)


def test_a_message_is_answered_as_it_is_written(thread_db, agent_relay):
    agent_relay.agents["Iris"] = lambda prompt: {
        "output": "Use the **flock** clip, 12 seconds.",
        "steps": [
            {"id": "c1", "name": "search_library", "state": "running"},
            {"id": "c1", "state": "done"},
        ],
    }
    sent = panel.send("Which footage fits?", ANNA, page=("Templates · Studio", "/templates"))
    (conversation,) = panel.conversations(ANNA)
    assert (conversation.id, conversation.title, conversation.agent) == (
        sent.conversation,
        "Which footage fits?",
        "Iris",
    )
    (message,) = panel.messages(sent.conversation)
    assert (message.id, message.state, message.request) == (sent.message, "pending", None)
    # The question is the kit's own job: never in the app's lists or counts.
    assert jobs.recent() == [] and jobs.counts() == {}
    assert _worker().run_one() is None  # an app loop never takes it
    assert _worker().run_one(kit=True).id == message.job_id
    (message,) = panel.messages(sent.conversation)
    assert (message.state, message.answer) == ("answered", "Use the **flock** clip, 12 seconds.")
    assert message.request == "request-1"
    assert [(s["name"], s["state"]) for s in message.steps] == [("Search library", "done")]
    assert panel.get_conversation(sent.conversation, ANNA).conversation == "conversation-1"
    ((name, prompt, user),) = agent_relay.prompts
    assert (name, user) == ("Iris", ANNA)
    assert prompt.startswith(f'{ANNA} asks you in the app "Studio", in its chat window:')
    assert "\nWhich footage fits?\n" in prompt
    assert 'They are on the page "Templates · Studio" (/templates).' in prompt
    # A person's conversation is never in plan 051's shared thread (D406).
    assert platform.agent_thread() == []
    job = jobs.get(message.job_id)
    assert job.state == "done" and job.kind == "agent_ask" and job.created_by == ANNA


def test_without_events_the_job_polls(thread_db, agent_relay, monkeypatch):
    fake = FakeAgents({"Iris": lambda prompt: "Polled."}, events=False)
    monkeypatch.setattr(panel, "TRANSPORT", fake.transport)
    sent = panel.send("Hello?", ANNA)
    _worker().run_one(kit=True)
    (message,) = panel.messages(sent.conversation)
    assert (message.state, message.answer, message.steps) == ("answered", "Polled.", [])


def test_a_conversation_continues_and_is_its_persons_own(thread_db, agent_relay):
    @platform.agent_about("template")
    def template(name: str):
        return platform.About(f"Template {name}", context="16:9, 20 s", href=f"/templates/{name}")

    first = panel.send("First?", ANNA, about="template:flock")
    _worker().run_one(kit=True)
    panel.send("And then?", ANNA, conversation=first.conversation)
    _worker().run_one(kit=True)
    other = panel.send("Mine?", BEN)
    _worker().run_one(kit=True)
    with platform.connect() as conn:
        rows = conn.execute(
            "SELECT text, about, about_title, about_href, conversation FROM kit_agent_messages"
            " ORDER BY created_at"
        ).fetchall()
    assert rows == [
        ("First?", "template:flock", "Template flock", "/templates/flock", "conversation-1"),
        ("And then?", None, None, None, "conversation-1"),
        ("Mine?", None, None, None, "conversation-3"),
    ]
    assert "What the app knows about it:\n16:9, 20 s" in agent_relay.prompts[0][1]
    assert [m.text for m in panel.messages(first.conversation)] == ["First?", "And then?"]
    # Nobody else sees it or writes into it.
    assert [c.id for c in panel.conversations(BEN)] == [other.conversation]
    assert panel.get_conversation(first.conversation, BEN) is None
    with pytest.raises(panel.ConversationGone):
        panel.send("Let me in", BEN, conversation=first.conversation)


def test_a_failed_run_and_a_gone_item_fail_in_words(thread_db, agent_relay):
    gone = {"now": False}

    @platform.agent_about("post")
    def post(post_id: str):
        return None if gone["now"] else platform.About("Post 1")

    del agent_relay.agents["Iris"]  # the relay answers 403: not granted
    sent = panel.send("Hello?", ANNA)
    _worker().run_one(kit=True)
    panel.send("This post?", ANNA, conversation=sent.conversation, about="post:1")
    gone["now"] = True
    _worker().run_one(kit=True)
    failed, gone_one = panel.messages(sent.conversation)
    assert (failed.state, failed.failure) == ("failed", "agent_answer_failed")
    assert (gone_one.state, gone_one.failure) == ("failed", "agent_answer_gone")
    assert jobs.retry(failed.job_id, ANNA) is None  # a question is asked again


def test_a_person_has_at_most_three_open_questions(thread_db, agent_relay):
    for n in range(panel.OPEN_MAX):
        panel.ask(f"Question {n}", ANNA)
    with pytest.raises(panel.TooManyOpen):
        panel.ask("One more", ANNA)
    panel.ask("Mine", BEN)  # others still ask


def test_questions_asked_back_are_answered_in_the_window(thread_db, agent_relay):
    parked = [
        {
            "tool_call_id": "t1",
            "questions": [
                {
                    "question": "9:16 or 16:9?",
                    "options": [{"label": "9:16"}, {"label": "16:9"}],
                    "allow_custom": False,
                }
            ],
        }
    ]
    agent_relay.agents["Iris"] = lambda prompt: {
        "output": "I can do both.",
        "questions": parked,
        "status": "awaiting_answer",
    }
    sent = panel.send("A video?", ANNA)
    _worker().run_one(kit=True)
    (asked,) = panel.messages(sent.conversation)
    assert (asked.answer, asked.run, [q.question for q in asked.asks]) == (
        "I can do both.",
        "run-1",
        ["9:16 or 16:9?"],
    )
    with pytest.raises(panel.ConversationGone):
        panel.answer(asked.id, BEN, {"q-0": "9:16"})
    agent_relay.agents["Iris"] = lambda responses: "A 9:16 cut, then."
    reply = panel.answer(asked.id, ANNA, {"q-0": "9:16"})
    assert reply.conversation == sent.conversation
    _worker().run_one(kit=True)
    _, answered = panel.messages(sent.conversation)
    assert (answered.text, answered.reply_to, answered.answer) == (
        "9:16",
        asked.id,
        "A 9:16 cut, then.",
    )
    assert agent_relay.answers == [("run-1", {"t1": [{"selected": ["9:16"]}]})]


def test_cancelled_while_the_agent_answers_keeps_no_answer(thread_db, agent_relay):
    def answer(prompt):
        (message,) = _only()
        jobs.cancel(message.job_id)
        return "Too late."

    agent_relay.agents["Iris"] = answer
    panel.ask("Slow?", ANNA)
    job = _worker().run_one(kit=True)
    (message,) = _only()
    assert (message.state, message.answer) == ("cancelled", None)
    assert jobs.get(job.id).state == "cancelled"


def test_the_message_its_conversation_and_its_job_are_written_together(thread_db, agent_relay):
    message_id = panel.ask("Atomic?", ANNA)
    message = panel.get_message(message_id)
    job = jobs.get(message.job_id)
    assert job.input == {"message": str(message_id)} and job.state == "queued"
    assert isinstance(message.created_at, dt.datetime) and isinstance(message.job_id, UUID)
    assert panel.get_conversation(message.conversation_id, ANNA).title == "Atomic?"


def test_plan_051s_thread_stays_readable(thread_db, agent_relay):
    with platform.connect() as conn:
        conn.execute(
            "INSERT INTO kit_agent_messages (who, text, agent, answer, answered_at)"
            " VALUES (%s, 'Old?', 'Iris', 'Old answer.', now())",
            (ANNA,),
        )
    panel.ask("New?", ANNA)
    assert [m.text for m in platform.agent_thread()] == ["Old?"]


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


def _state_with_one_waiting():
    @platform.state
    async def state():
        return {
            "summary": "1 card missing",
            "attention": [{"title": "Open pull requests", "why": "not delivered", "href": "/"}],
        }


def test_what_waits_shows_on_a_fresh_database(thread_db, panel_agents, caplog):
    """The first page view, before anybody sent the agent a message (#207)."""
    drop_queue()
    _state_with_one_waiting()
    (waiting,) = platform.agent_now().waiting
    assert waiting.title == "Open pull requests"
    assert "could not" not in caplog.text
    assert jobs.create("script", {}, "ben@nexpatch.ai")  # the tables are there


def test_what_waits_does_not_need_the_jobs(thread_db, panel_agents, monkeypatch, caplog):
    """The app's own state shows although the jobs cannot be read (#207)."""
    drop_queue()

    def refused(conn):
        raise PermissionError

    monkeypatch.setattr(jobs, "migrate", refused)
    _state_with_one_waiting()
    now = platform.agent_now()
    assert now.working == [] and [w.title for w in now.waiting] == ["Open pull requests"]
    assert "could not read the jobs (UndefinedTable)" in caplog.text


def _app() -> FastAPI:
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(PANEL_V3), log_json=False, words=WORDS)
    templates = design.templates(ROOT / "tests" / "pages", app_words=WORDS)

    @app.get("/posts/{post_id}")
    def post(request: Request, post_id: str):
        return pages.render(templates, request, "agent_page.html", about=None)

    return app


JSON = {"accept": "application/json"}


def test_send_in_the_window_then_the_answer(thread_db, agent_relay, signed_in):
    agent_relay.agents["Iris"] = lambda prompt: "Yes.\n\nThe *flock* clip fits."
    client = TestClient(_app())
    sent = client.post(
        "/_kit/agent/send",
        data={"text": "Does it fit?", "back": "/posts/7", "page_path": "/posts/7"},
        headers={**signed_in, **JSON},
    ).json()
    assert sent["events"] == f"/_kit/agent/m/{sent['message']}/events"
    assert '<div class="np-agent-bubble">Does it fit?</div>' in sent["html"]
    assert "data-np-pending" in sent["html"] and "Thinking…" in sent["html"]
    assert "Stop</button>" in sent["html"]  # it is Anna's own
    # The next message continues the conversation.
    more = client.post(
        "/_kit/agent/send",
        data={"text": "And the music?", "conversation": sent["conversation"]},
        headers={**signed_in, **JSON},
    ).json()
    assert more["conversation"] == sent["conversation"]
    _worker().run_one(kit=True)
    done = client.get(f"/_kit/agent/c/{sent['conversation']}", headers=signed_in).text
    assert "<p>Yes.</p>" in done and "<em>flock</em>" in done
    state = client.get(
        f"/_kit/agent/c/{sent['conversation']}", headers={**signed_in, **JSON}
    ).json()
    assert state["pending"] == [more["message"]]
    listed = client.get("/_kit/agent/conversations", headers=signed_in).text
    assert f'data-np-conversation="{sent["conversation"]}"' in listed
    assert "Does it fit?" in listed
    # Another person: not theirs.
    ben = {**signed_in, "X-Auth-Request-Email": BEN, "X-Auth-Request-User": "ben"}
    assert client.get(f"/_kit/agent/c/{sent['conversation']}", headers=ben).status_code == 404
    assert client.get(f"/_kit/agent/m/{sent['message']}", headers=ben).status_code == 404
    assert "Does it fit?" not in client.get("/_kit/agent/conversations", headers=ben).text
    refused = client.post(
        "/_kit/agent/send",
        data={"text": "Hi", "conversation": sent["conversation"]},
        headers={**ben, **JSON},
    )
    assert refused.status_code == 404 and refused.json()["error"] == "gone"


def test_the_stream_shows_the_answer_the_job_kept(thread_db, agent_relay, signed_in):
    client = TestClient(_app())
    agent_relay.agents["Iris"] = lambda prompt: "Kept."
    sent = client.post(
        "/_kit/agent/send", data={"text": "Hi"}, headers={**signed_in, **JSON}
    ).json()
    _worker().run_one(kit=True)
    stream = client.get(sent["events"], headers=signed_in)
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert stream.text.startswith("event: done\n")
    done = json.loads(stream.text.split("data: ", 1)[1].split("\n", 1)[0])
    assert done["state"] == "answered" and "<p>Kept.</p>" in done["html"]


def test_the_stream_passes_the_text_on_while_the_job_works(
    thread_db, agent_relay, signed_in, monkeypatch
):
    """The run's text reaches the browser before the job keeps the answer;
    a stream that ends before that says so (wait), and the script polls."""
    import asyncio

    monkeypatch.setattr(panel, "STREAM_SECONDS", 0.3)
    monkeypatch.setattr(panel, "POLL_PAGE_SECONDS", 0.05)
    monkeypatch.setattr(panel, "STREAM_WAIT_SECONDS", 0.05)
    client = TestClient(_app())
    sent = client.post(
        "/_kit/agent/send", data={"text": "Hi"}, headers={**signed_in, **JSON}
    ).json()
    agent_relay.agents["Iris"] = lambda prompt: {
        "output": "Streamed words",
        "steps": [{"id": "c1", "name": "read_guide", "state": "running"}],
    }
    started = asyncio.run(platform.start_agent("Iris", "Hi", transport=agent_relay.transport))
    with platform.connect() as conn:
        conn.execute(
            "UPDATE kit_agent_messages SET request = %s WHERE id = %s",
            (started.request, sent["message"]),
        )
    text = client.get(sent["events"], headers=signed_in).text
    deltas = [
        json.loads(line.removeprefix("data: "))
        for block in text.split("\n\n")
        if block.startswith("event: text")
        for line in block.splitlines()
        if line.startswith("data: ")
    ]
    assert "".join(d["delta"] for d in deltas) == "Streamed words"
    assert 'event: step\ndata: {"id":"c1","name":"Read guide","state":"running"}' in text
    assert text.rstrip().endswith("event: wait\ndata: {}")


def test_without_a_script_the_window_is_a_page(thread_db, agent_relay, signed_in):
    client = TestClient(_app())
    answer = client.post(
        "/_kit/agent/ask",
        data={"text": "Does it fit?", "back": "/posts/7"},
        headers=signed_in,
        follow_redirects=False,
    )
    assert answer.status_code == 303
    location = answer.headers["location"]
    assert location.startswith("/_kit/agent?c=") and location.endswith(
        "&back=%2Fposts%2F7#np-agent-msgs"
    )
    page = client.get(location.split("#")[0], headers=signed_in).text
    assert '<section class="np-agent-window np-agent-page"' in page
    assert "np-agent-launch" not in page  # the page is the window
    assert '<div class="np-agent-bubble">Does it fit?</div>' in page
    assert '<a href="/posts/7">Back to the app</a>' in page
    ben = {**signed_in, "X-Auth-Request-Email": BEN, "X-Auth-Request-User": "ben"}
    assert client.get(location.split("#")[0], headers=ben).status_code == 404
    fresh = client.get("/_kit/agent?new=1", headers=signed_in).text
    assert "np-agent-bubble" not in fresh and "Where do we start?" in fresh


def test_a_question_is_cancelled_by_the_one_who_asked(thread_db, agent_relay, signed_in):
    client = TestClient(_app())
    message_id = panel.ask("Never mind?", ANNA)
    other = client.post(
        "/_kit/agent/cancel",
        data={"message": str(message_id)},
        headers={**signed_in, "X-Auth-Request-Email": BEN, "accept": "text/html"},
    )
    assert other.status_code == 403 and "Only the person who asked" in other.text
    for _ in range(2):  # again: nothing changes (N5)
        done = client.post(
            "/_kit/agent/cancel",
            data={"message": str(message_id), "back": "/posts/7"},
            headers=signed_in,
            follow_redirects=False,
        )
        assert done.headers["location"].endswith("&back=%2Fposts%2F7#np-agent-msgs")
    (message,) = _only()
    assert message.state == "cancelled"
    assert _worker().run_one(kit=True) is None
    missing = client.post(
        "/_kit/agent/cancel",
        data={"message": "00000000-0000-0000-0000-000000000000"},
        headers=signed_in,
    )
    assert missing.status_code == 404


def test_a_failure_offers_to_try_again(thread_db, agent_relay, signed_in):
    del agent_relay.agents["Iris"]
    client = TestClient(_app())
    sent = client.post(
        "/_kit/agent/send", data={"text": "Hi"}, headers={**signed_in, **JSON}
    ).json()
    _worker().run_one(kit=True)
    html = client.get(f"/_kit/agent/m/{sent['message']}", headers=signed_in)
    assert html.headers["x-np-state"] == "failed"
    assert '<p class="np-agent-failed-why">Iris could not answer.' in html.text
    assert f'<input type="hidden" name="conversation" value="{sent["conversation"]}">' in html.text
    assert "Retry</button>" in html.text
