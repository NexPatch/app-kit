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


def drop_queue() -> None:
    """No jobs table and no record of the kit's queue migration."""
    with platform.connect() as conn:
        conn.execute("DROP TABLE IF EXISTS jobs CASCADE")
        if conn.execute("SELECT to_regclass('schema_migrations')").fetchone()[0]:
            conn.execute("DELETE FROM schema_migrations WHERE name LIKE '%%_jobs_%%'")


@pytest.fixture
def queue_db(database_url, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    drop_queue()
    with platform.connect() as conn:
        assert jobs.migrate(conn) == ["0001_jobs_queue.sql"]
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
        assert jobs.migrate(conn) == ["0001_jobs_queue.sql"]
    old = jobs.recent()[0]
    assert old.kind == "old" and old.failure is None
    drop_queue()
