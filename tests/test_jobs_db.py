"""The kit's job queue on Postgres (skipped without TEST_DATABASE_URL)."""

import pytest

from nexpatch_app import jobs, platform

KINDS = {
    "offer": jobs.Kind(
        "Offer",
        (
            jobs.Step("draft", run=lambda j, f: (f / "draft.txt").write_text("x") and "wrote"),
            jobs.Step("check", run=lambda j, f: "checked"),
        ),
        review=True,
    )
}


KIT_MIGRATIONS = ["0001_jobs_queue.sql", "0002_jobs_cancel.sql", "0003_jobs_agent_messages.sql"]


def drop_queue() -> None:
    """No jobs table, no agent thread and no record of the kit's queue migrations."""
    with platform.connect() as conn:
        conn.execute("DROP TABLE IF EXISTS kit_agent_messages")
        conn.execute("DROP TABLE IF EXISTS jobs CASCADE")
        if conn.execute("SELECT to_regclass('schema_migrations')").fetchone()[0]:
            conn.execute("DELETE FROM schema_migrations WHERE name LIKE '%%_jobs_%%'")


@pytest.fixture
def queue_db(database_url, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    drop_queue()
    with platform.connect() as conn:
        assert jobs.migrate(conn) == KIT_MIGRATIONS
    with platform.connect() as conn:
        assert jobs.migrate(conn) == []
    jobs.register(KINDS)
    yield
    jobs.register({})
    drop_queue()


def test_a_job_runs_its_steps_and_waits_for_review(queue_db):
    job_id = jobs.create("offer", {"text": "hi"}, "anna")
    assert jobs.Worker().run_one().id == job_id
    job = jobs.get(job_id)
    assert job.state == "needs_review" and [s["state"] for s in job.steps] == ["done", "done"]
    assert jobs.files(job) == ["draft.txt"] and "check: checked" in job.log
    assert jobs.approve(job_id) and jobs.get(job_id).state == "done"
    assert not jobs.approve(job_id)


def test_a_failed_job_starts_again_and_others_do_not(queue_db):
    def fail(job, folder):
        raise jobs.Failure("offer_too_long", "9000 characters")

    jobs.register({"offer": jobs.Kind("Offer", (jobs.Step("draft", run=fail),))})
    job_id = jobs.create("offer", {"text": "hi"}, "anna")
    jobs.Worker().run_one()
    failed = jobs.get(job_id)
    assert (failed.state, failed.failure, failed.error) == (
        "failed",
        "offer_too_long",
        "9000 characters",
    )
    again = jobs.retry(job_id, "ben")
    assert again and jobs.get(again).state == "queued" and jobs.get(again).input == {"text": "hi"}
    assert jobs.get(again).created_by == "ben"
    assert jobs.retry(again, "ben") is None  # queued, not failed


def test_the_list_shows_who_waits_for_a_person_first(queue_db):
    first = jobs.create("offer", {}, "anna")
    jobs.Worker().run_one()  # needs_review
    later = jobs.create("offer", {}, "anna")
    assert [j.id for j in jobs.recent()][:2] == [first, later]


def test_a_cut_off_job_fails_in_words(queue_db):
    job_id = jobs.create("offer", {}, "anna")
    jobs.queue.claim()
    with platform.connect() as conn:
        conn.execute("UPDATE jobs SET beat_at = now() - interval '1 hour' WHERE id = %s", (job_id,))
    jobs.queue.beat([])
    job = jobs.get(job_id)
    assert (job.state, job.failure) == ("failed", "job_cut_off")


def test_an_app_that_made_the_table_itself_keeps_it(database_url):
    """The jobs template's own 0001_tables.sql made ``jobs`` without ``failure``:
    the kit's migration adds the column and keeps the rows."""
    drop_queue()
    with platform.connect() as conn:
        conn.execute(
            "CREATE TABLE jobs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),"
            " kind text NOT NULL, state text NOT NULL DEFAULT 'queued', input jsonb NOT NULL"
            " DEFAULT '{}', steps jsonb NOT NULL DEFAULT '[]', log text NOT NULL DEFAULT '',"
            " created_by text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),"
            " started_at timestamptz, finished_at timestamptz, beat_at timestamptz, error text)"
        )
        conn.execute("INSERT INTO jobs (kind, created_by) VALUES ('old', 'anna')")
    with platform.connect() as conn:
        assert jobs.migrate(conn) == KIT_MIGRATIONS
    old = jobs.recent()[0]
    assert old.kind == "old" and old.failure is None and old.cancel_requested_at is None
    drop_queue()


def test_an_app_table_with_its_own_state_check_learns_cancelled(database_url):
    """Studio's and the old template's table had an inline CHECK on state."""
    drop_queue()
    with platform.connect() as conn:
        conn.execute(
            "CREATE TABLE jobs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),"
            " kind text NOT NULL, state text NOT NULL DEFAULT 'queued'"
            " CHECK (state IN ('queued', 'running', 'needs_review', 'done', 'failed')),"
            " input jsonb NOT NULL DEFAULT '{}', steps jsonb NOT NULL DEFAULT '[]',"
            " log text NOT NULL DEFAULT '', created_by text NOT NULL,"
            " created_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz,"
            " finished_at timestamptz, beat_at timestamptz, error text)"
        )
    with platform.connect() as conn:
        jobs.migrate(conn)
    jobs.register(KINDS)
    try:
        job_id = jobs.create("offer", {}, "anna")
        assert jobs.cancel(job_id) == "cancelled"
    finally:
        jobs.register({})
        drop_queue()


def test_a_queued_job_is_cancelled_at_once(queue_db):
    job_id = jobs.create("offer", {}, "anna")
    assert jobs.cancel(job_id) == "cancelled"
    job = jobs.get(job_id)
    assert job.state == "cancelled" and job.finished_at and job.cancel_requested_at
    assert jobs.Worker().run_one() is None  # nothing left to claim
    assert jobs.cancel(job_id) is None  # not twice


def test_a_running_job_stops_before_its_next_step(queue_db):
    ran = []

    def draft(job, folder):
        assert jobs.cancel(job.id) == "stopping"  # a person clicks while it runs
        assert jobs.cancel_requested(job.id)
        ran.append("draft")
        return "drafted"

    def check(job, folder):
        ran.append("check")

    jobs.register(
        {
            "offer": jobs.Kind(
                "Offer", (jobs.Step("draft", run=draft), jobs.Step("check", run=check)), review=True
            )
        }
    )
    job_id = jobs.create("offer", {}, "anna")
    jobs.Worker().run_one()
    job = jobs.get(job_id)
    assert ran == ["draft"] and job.state == "cancelled"
    assert "cancelled by a person" in job.log


def test_cancelled_in_the_last_step_is_not_offered_for_review(queue_db):
    def only(job, folder):
        jobs.cancel(job.id)

    jobs.register({"offer": jobs.Kind("Offer", (jobs.Step("only", run=only),), review=True)})
    job_id = jobs.create("offer", {}, "anna")
    jobs.Worker().run_one()
    assert jobs.get(job_id).state == "cancelled"
    assert jobs.cancel(job_id) is None and jobs.retry(job_id, "anna") is None


def test_the_usual_time_comes_from_past_runs(queue_db):
    assert jobs.typical("offer") is None
    for minutes in (2, 3, 4, 5, 30):
        job_id = jobs.create("offer", {}, "anna")
        with platform.connect() as conn:
            conn.execute(
                "UPDATE jobs SET state = 'done', started_at = now() - make_interval(mins => %s),"
                " finished_at = now() WHERE id = %s",
                (minutes, job_id),
            )
    low, high = jobs.typical("offer")
    assert 120 <= low < 180 and 300 <= high < 1800
    assert jobs.typical("letter") is None


def test_attention_for_the_apps_state(queue_db):
    """Plan 049 (D346): what waits for review and what failed lately, oldest first."""
    waiting = jobs.create("offer", {"text": "a"}, "anna")
    jobs.Worker().run_one()
    queued = jobs.create("offer", {"text": "b"}, "anna")
    old_failure = jobs.create("offer", {"text": "c"}, "anna")
    with platform.connect() as conn:
        conn.execute(
            "UPDATE jobs SET state = 'failed', finished_at = now() - interval '2 days'"
            " WHERE id = %s",
            (old_failure,),
        )
    fresh_failure = jobs.create("offer", {"text": "d"}, "anna")
    with platform.connect() as conn:
        conn.execute(
            "UPDATE jobs SET state = 'failed', finished_at = now() WHERE id = %s",
            (fresh_failure,),
        )
    counts, needing = jobs.queue.attention(24, 20)
    assert counts == {"needs_review": 1, "queued": 1, "failed": 1}
    assert [j.id for j in needing] == [waiting, fresh_failure]
    assert queued not in [j.id for j in needing]
    assert len(jobs.queue.attention(24, 1)[1]) == 1
