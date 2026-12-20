"""The kit's job queue (infra plan 042, D288): executors, the worker's
failures in words, the job page. Database tests: tests/test_jobs_db.py."""

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import design, jobs, pages
from nexpatch_app.jobs import worker

ROOT = Path(__file__).resolve().parent.parent
WORDS = {
    "en": {
        "step_draft": "Write the draft",
        "step_check": "Check the offer",
        "offer_too_long": "The offer is too long.",
    },
    "de": {
        "step_draft": "Entwurf schreiben",
        "step_check": "Angebot prüfen",
        "offer_too_long": "Das Angebot ist zu lang.",
    },
}


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def a_job(state="running", steps=None, **fields) -> jobs.Job:
    now = datetime(2026, 12, 17, 9, 55, tzinfo=UTC)
    return jobs.Job(
        uuid.uuid4(),
        "offer",
        state,
        {"text": "hello"},
        steps or [],
        fields.pop("log", ""),
        "anna@nexpatch.ai",
        now,
        now,
        None,
        now,
        fields.pop("error", None),
        **fields,
    )


def test_a_python_step_writes_its_files(data_dir):
    job = a_job()
    job.folder.mkdir(parents=True)
    step = jobs.Step("draft", run=lambda j, f: (f / "d.txt").write_text("x") and "wrote d.txt")
    assert jobs.LocalExecutor().run(job, step) == jobs.StepResult(True, "wrote d.txt")
    assert job.folder == data_dir / "jobs" / str(job.id)


def test_a_missing_program_fails_the_step(data_dir):
    step = jobs.Step("video", command=lambda job, folder: ["no-such-program-here", "-v"])
    result = jobs.LocalExecutor().run(a_job(), step)
    assert not result.ok and "not in the image" in result.log


def test_the_remote_executor_needs_a_render_service(data_dir):
    step = jobs.Step("pic", executor="remote")
    result = jobs.RemoteExecutor().run(a_job(), step)
    assert not result.ok and result.failure == "job_no_render"


def test_the_remote_executor_writes_what_the_service_drew(data_dir):
    job = a_job()
    job.folder.mkdir(parents=True)
    drawn = []

    def render(html, width, height, fmt):
        drawn.append((html, width, height, fmt))
        return b"PNG"

    step = jobs.Step(
        "pic",
        executor="remote",
        render=lambda j, f: jobs.RenderRequest("<p>x</p>", 1080, 1080, "png", "pic.png"),
    )
    assert jobs.RemoteExecutor(render=render).run(job, step).ok
    assert (job.folder / "pic.png").read_bytes() == b"PNG"
    assert drawn == [("<p>x</p>", 1080, 1080, "png")]
    bad = jobs.Step(
        "pic",
        executor="remote",
        render=lambda j, f: jobs.RenderRequest("", 1, 1, "png", "../x"),
    )
    assert not jobs.RemoteExecutor(render=render).run(job, bad).ok


def test_a_broken_render_service_fails_in_words(data_dir):
    def render(*_):
        raise ConnectionError("relay down")

    step = jobs.Step(
        "pic", executor="remote", render=lambda j, f: jobs.RenderRequest("", 1, 1, "png", "p.png")
    )
    result = jobs.RemoteExecutor(render=render).run(a_job(), step)
    assert not result.ok and result.failure == "job_no_render" and "relay down" in result.log


def test_concurrency(monkeypatch):
    assert worker.concurrency() == 1
    monkeypatch.setenv("JOBS_CONCURRENCY", "3")
    assert worker.concurrency() == 3
    monkeypatch.setenv("JOBS_CONCURRENCY", "99")
    assert worker.concurrency() == 4
    monkeypatch.setenv("JOBS_CONCURRENCY", "many")
    assert worker.concurrency() == 1


class FakeQueue:
    """queue's functions over memory, for the worker without a database."""

    def __init__(self, job):
        self.job, self.finished, self.lines = job, None, []

    def install(self, monkeypatch):
        q = jobs.queue
        monkeypatch.setattr(q, "claim", lambda: self.job if not self.finished else None)
        monkeypatch.setattr(q, "progress", lambda job_id, steps, line: self.lines.append(line))
        monkeypatch.setattr(q, "cancel_requested", lambda job_id: False)
        monkeypatch.setattr(
            q,
            "finish",
            lambda job_id, state, error, failure=None: setattr(
                self, "finished", (state, error, failure)
            ),
        )


def run_kind(monkeypatch, *steps, review=False):
    job = a_job(steps=[{"name": s.name, "state": "queued"} for s in steps])
    fake = FakeQueue(job)
    fake.install(monkeypatch)
    w = jobs.Worker(kinds={"offer": jobs.Kind("Offer", tuple(steps), review=review)})
    w.run_one()
    return job, fake


def test_a_step_that_knows_why_fails_in_words(data_dir, monkeypatch):
    def too_long(job, folder):
        raise jobs.Failure("offer_too_long", "offer has 9000 characters, at most 5000")

    job, fake = run_kind(monkeypatch, jobs.Step("draft", run=too_long))
    assert fake.finished == ("failed", "offer has 9000 characters, at most 5000", "offer_too_long")
    assert job.steps[0]["state"] == "failed"


def test_a_bug_fails_the_job_but_keeps_its_text_for_the_log(data_dir, monkeypatch):
    def bug(job, folder):
        raise TypeError("'NoneType' object is not subscriptable")

    job, fake = run_kind(monkeypatch, jobs.Step("draft", run=bug))
    state, error, failure = fake.finished
    assert (state, failure) == ("failed", None)  # the page shows the kit's general text
    assert error.startswith("TypeError: ")


def test_a_reviewed_kind_waits_for_a_person(data_dir, monkeypatch):
    _, fake = run_kind(monkeypatch, jobs.Step("draft", run=lambda j, f: "ok"), review=True)
    assert fake.finished == ("needs_review", None, None)


def test_registered_kinds_are_the_workers(monkeypatch):
    kinds = {"offer": jobs.Kind("Offer", (jobs.Step("draft", run=lambda j, f: "ok"),))}
    jobs.register(kinds)
    try:
        assert jobs.kinds() == kinds and jobs.Worker().kinds == kinds
        with pytest.raises(ValueError, match="unknown kind"):
            jobs.create("letter", {}, "anna")
    finally:
        jobs.register({})


# --- the page -------------------------------------------------------------------------


def page(monkeypatch, job, language="en", **context):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", language)
    templates = design.templates(ROOT / "tests" / "pages", app_words=WORDS)
    app = FastAPI()

    @app.get("/")
    def show(request: Request):
        ctx = {"job": job, "files": [], "app_name": "offers", "app_title": "Offers"}
        return pages.render(templates, request, "a_job.html", **{**ctx, **context})

    return TestClient(app).get("/", headers={"x-auth-request-user": "anna"}).text


STEPS = [{"name": "draft", "state": "done"}, {"name": "check", "state": "running"}]


def test_the_job_page_is_a_workspace(monkeypatch):
    """Plan 051 (D366): the job is the work; its title and state head it, and
    without an agent in the app there is no panel, so the work takes the width."""
    html = page(monkeypatch, a_job(state="needs_review"))
    assert '<div class="np-head" data-np-layout="workspace">' in html
    assert '<div class="np-workspace">' in html and "<aside" not in html
    title = html[html.index('<div class="np-title">') :]
    assert title.index("<h1>") < title.index('data-state="needs_review"') < title.index("</div>")
    assert '<section class="card"><p>The offer</p></section>' in html


def test_the_job_page_names_who_started_it(monkeypatch):
    html = page(monkeypatch, a_job(state="needs_review"))
    assert "Started by Anna," in html and "anna@nexpatch.ai" not in html


def test_the_job_page_asks_the_window_about_the_job(monkeypatch, panel_agents, tmp_path):
    from tests.test_panel import APP_TOML

    (tmp_path / "app.toml").write_text(APP_TOML.replace("{panel}", "true"))
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(tmp_path / "app.toml"))
    job = a_job(state="needs_review")
    html = page(monkeypatch, job)
    assert '<div class="np-workspace">' in html and 'class="np-agent-window"' in html
    # Questions on the job's page are about the job, unless the app says otherwise.
    assert f'<input type="hidden" name="about" value="job:{job.id}">' in html
    other = page(monkeypatch, job, about="post:7")
    assert '<input type="hidden" name="about" value="post:7">' in other


def test_a_running_job_says_where_it_is_and_reloads(monkeypatch):
    html = page(monkeypatch, a_job(steps=STEPS))
    assert '<meta http-equiv="refresh" content="10">' in html
    assert "Step 2 of 2." in html and "np-ring" in html
    assert "Write the draft" in html  # the app's word for the step
    assert '<link rel="stylesheet" href="/static/offers.css">' in html
    assert "<p>The offer</p>" in html  # the app's result block


def test_a_job_that_needs_you_does_not_reload(monkeypatch):
    html = page(monkeypatch, a_job(state="needs_review"), "de")
    assert "http-equiv" not in html and "Wartet auf Sie" in html
    assert "Gestartet von Anna, 17.12.2026, 10:55" in html


def test_a_failed_job_says_why_in_words_and_starts_again(monkeypatch):
    job = a_job(state="failed", error="TypeError: boom", log="x\n")
    html = page(monkeypatch, job)
    assert "It stopped before the end." in html
    assert f'action="/jobs/{job.id}/retry" data-np-busy' in html
    body = html.split("<details>")[0]
    assert "TypeError" not in body  # the technical text only in the log
    assert "TypeError: boom" in html.split("<details>")[1]
    worded = page(monkeypatch, a_job(state="failed", failure="offer_too_long"), "de")
    assert "Das Angebot ist zu lang." in worded


def test_a_failed_job_can_be_dismissed(monkeypatch):
    """Fabian 2026-12-19: a failure nobody will start again kept the agent on
    "Needs you". Dismiss sits beside Start again and says what it does."""
    job = a_job(state="failed")
    html = page(monkeypatch, job)
    assert f'action="/_kit/jobs/{job.id}/dismiss" data-np-busy' in html
    assert 'class="secondary" aria-describedby="np-job-dismiss-hint"' in html
    assert "it stays failed here but no longer waits for anyone." in html
    gone = a_job(
        state="failed",
        dismissed_at=datetime(2026, 12, 19, 16, 0, tzinfo=UTC),
        dismissed_by="ben@nexpatch.ai",
    )
    html = page(monkeypatch, gone, "de")
    assert "/dismiss" not in html and "Erneut starten" in html
    assert "Ausgeblendet von Ben, 19.12.2026, 17:00: Es wartet auf niemanden mehr." in html


def test_dismiss_is_a_route_of_every_app_with_a_database(monkeypatch):
    from nexpatch_app import config as appconfig
    from nexpatch_app import platform
    from nexpatch_app.jobs import queue
    from tests.test_config import CONTAINER_V2, PANEL_V3

    job = a_job(state="failed")
    calls = []
    monkeypatch.setattr(queue, "get", lambda job_id: job if job_id == job.id else None)
    monkeypatch.setattr(queue, "dismiss", lambda job_id, by: calls.append((job_id, by)) or True)

    def client(config):
        app = FastAPI()
        platform.setup(app, config=appconfig.parse(config), log_json=False)
        return TestClient(app)

    with_db = client(PANEL_V3)
    path = f"/_kit/jobs/{job.id}/dismiss"
    signed_out = with_db.post(path, data={"job": "x"}, headers={"accept": "text/html"})
    assert signed_out.status_code == 401 and "<h1>Please sign in</h1>" in signed_out.text
    head = {"x-auth-request-user": "ben", "x-auth-request-email": "ben@nexpatch.ai"}
    done = with_db.post(path, data={"job": "x"}, headers=head, follow_redirects=False)
    assert done.status_code == 303 and done.headers["location"] == f"/jobs/{job.id}"
    assert calls == [(job.id, "ben@nexpatch.ai")]  # as created_by: the page shows "Ben"
    other = with_db.post(
        f"/_kit/jobs/{uuid.uuid4()}/dismiss",
        data={"job": "x"},
        headers=head,
        follow_redirects=False,
    )
    assert other.status_code == 404
    without = client(CONTAINER_V2)  # no database
    assert without.post(path, data={"job": "x"}, headers=head).status_code in (404, 405)


def test_the_jobs_files_link_to_the_app(monkeypatch):
    job = a_job(state="done")
    html = page(monkeypatch, job, files=["result.txt"], files_url="/x/")
    assert '<a href="/x/result.txt">result.txt</a>' in html


def test_a_running_job_names_its_step_and_its_usual_time(monkeypatch):
    html = page(monkeypatch, a_job(steps=STEPS), typical=(130.0, 250.0))
    assert "Now: Check the offer." in html
    assert "This usually takes 2–5 minutes." in html
    german = page(monkeypatch, a_job(steps=STEPS), "de", typical=(40.0, 55.0))
    assert "Gerade: Angebot prüfen." in german and "Das dauert meist 40–60 Sekunden." in german


def test_without_past_runs_the_page_promises_no_time(monkeypatch):
    assert "usually takes" not in page(monkeypatch, a_job(steps=STEPS), typical=None)


def test_a_running_job_can_be_cancelled_where_the_app_offers_it(monkeypatch):
    job = a_job(steps=STEPS)
    assert "Cancel job" not in page(monkeypatch, job)  # no cancel_url: no button
    html = page(monkeypatch, job, cancel_url=f"/jobs/{job.id}/cancel")
    assert f'action="/jobs/{job.id}/cancel" data-np-busy' in html
    assert 'class="secondary" data-np-busy-label="Cancelling …">Cancel job</button>' in html
    asked = a_job(steps=STEPS, cancel_requested_at=datetime(2026, 12, 17, 10, 0, tzinfo=UTC))
    html = page(monkeypatch, asked, cancel_url="/x")
    assert "it stops after the step that runs now" in html and "Cancel job" not in html


def test_a_cancelled_job_says_so_and_does_not_reload(monkeypatch):
    html = page(monkeypatch, a_job(state="cancelled"), "de")
    assert "np-state-off" in html and "Abgebrochen" in html
    assert "wird nicht verwendet" in html and "http-equiv" not in html


@pytest.mark.parametrize(
    ("seconds", "en", "de"),
    [
        ((35, 52), "40–60 seconds", "40–60 Sekunden"),
        ((60, 60), "about 60 seconds", "etwa 60 Sekunden"),
        ((50, 100), "1–2 minutes", "1–2 Minuten"),
        ((100, 110), "about 2 minutes", "etwa 2 Minuten"),
        (None, "", ""),
    ],
)
def test_a_time_range_in_words(monkeypatch, seconds, en, de):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    assert pages.span(seconds) == en
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    assert pages.span(seconds) == de


def test_a_steps_badge_says_done_in_the_kits_words(monkeypatch):
    """An app may call an approved job "Approved" (state_done); a step that
    ended is "Done", and a step parked by jobs.Wait is waiting, not finished."""
    monkeypatch.setitem(WORDS["en"], "state_done", "Approved")
    try:
        steps = [{"name": "draft", "state": "done"}, {"name": "check", "state": "waiting"}]
        html = page(monkeypatch, a_job(state="running", steps=steps))
    finally:
        WORDS["en"].pop("state_done")
    listed = html[html.index('<ol class="np-steps">') :]
    assert "Write the draft" in listed and ">Done</span>" in listed and "Approved" not in listed
    assert "Waiting for a result" in listed
    status = html[html.index('role="status"') : html.index("</p>", html.index('role="status"'))]
    assert "Check the offer" in status  # the waiting step is what it does now


def test_a_replaced_job_says_so_and_links_the_newer_version(monkeypatch):
    """jobs.supersede ends a job "cancelled"; the page of the app that
    started the newer version passes replaced_by and reads "Replaced"."""
    html = page(monkeypatch, a_job(state="cancelled"), replaced_by="/jobs/new")
    assert 'data-state="replaced">Replaced</span>' in html
    assert '<a href="/jobs/new">Open the newer version</a>' in html
    assert "Cancelled" not in html
    plain = page(monkeypatch, a_job(state="cancelled"))
    assert 'data-state="cancelled">Cancelled</span>' in plain


def test_job_details_false_leaves_steps_and_log_to_the_window(monkeypatch):
    job = a_job(state="needs_review")
    job.steps[:] = [dict(s) for s in STEPS]
    job.log = "draft: started"
    shown = page(monkeypatch, job)
    assert "np-steps" in shown and "draft: started" in shown
    hidden = page(monkeypatch, job, job_details=False)
    assert "np-steps" not in hidden and "draft: started" not in hidden
