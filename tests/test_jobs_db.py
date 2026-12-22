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


KIT_MIGRATIONS = [
    "0001_jobs_queue.sql",
    "0002_jobs_cancel.sql",
    "0003_jobs_agent_messages.sql",
    "0004_jobs_wake.sql",
    "0005_jobs_agent_conversations.sql",
    "0006_jobs_dismissed.sql",
    "0007_jobs_agent_also.sql",
]


def drop_queue() -> None:
    """No jobs table, no agent thread and no record of the kit's queue migrations."""
    with platform.connect() as conn:
        conn.execute("DROP TABLE IF EXISTS kit_agent_messages")
        conn.execute("DROP TABLE IF EXISTS app_rows")
        conn.execute("DROP TABLE IF EXISTS kit_agent_conversations")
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


# --- a step that waits (jobs.Wait) --------------------------------------------


def waiting_kind(calls: dict, times: int = 1) -> dict:
    """``draft`` once, then ``fetch`` waits ``times`` times before it is done."""

    def draft(job, folder):
        calls["draft"] = calls.get("draft", 0) + 1
        return "wrote"

    def fetch(job, folder):
        calls["fetch"] = calls.get("fetch", 0) + 1
        if calls["fetch"] <= times:
            raise jobs.Wait(30, "render 1 of 1")
        return "fetched"

    steps = (jobs.Step("draft", run=draft), jobs.Step("fetch", run=fetch))
    return {"offer": jobs.Kind("Offer", steps, review=True)}


def wake(job_id) -> None:
    with platform.connect() as conn:
        conn.execute("UPDATE jobs SET wake_at = now() WHERE id = %s", (job_id,))


def test_a_waiting_step_gives_its_worker_back_and_goes_on_later(queue_db):
    calls: dict = {}
    jobs.register(waiting_kind(calls, times=2))
    job_id = jobs.create("offer", {"text": "hi"}, "anna")
    worker = jobs.Worker()
    assert worker.run_one().id == job_id
    parked = jobs.get(job_id)
    assert parked.state == "running" and parked.wake_at is not None
    assert [s["state"] for s in parked.steps] == ["done", "waiting"]
    assert worker.run_one() is None and not worker.running  # not due yet: the loop is free
    started = parked.started_at
    for _ in range(2):
        wake(job_id)
        assert worker.run_one().id == job_id
    job = jobs.get(job_id)
    assert job.state == "needs_review" and job.wake_at is None
    assert calls == {"draft": 1, "fetch": 3}  # the step before is not run again
    assert job.started_at == started and [s["state"] for s in job.steps] == ["done", "done"]
    assert job.log.count("fetch: render 1 of 1") == 1  # the first wait only, no log per wake


def test_a_parked_job_is_never_taken_for_cut_off(queue_db):
    jobs.register(waiting_kind({}))
    job_id = jobs.create("offer", {"text": "hi"}, "anna")
    jobs.Worker().run_one()
    with platform.connect() as conn:
        conn.execute("UPDATE jobs SET beat_at = now() - interval '1 hour' WHERE id = %s", (job_id,))
    jobs.queue.beat([])
    assert jobs.get(job_id).state == "running"


def test_a_parked_job_is_cancelled_at_once(queue_db):
    jobs.register(waiting_kind({}))
    job_id = jobs.create("offer", {"text": "hi"}, "anna")
    jobs.Worker().run_one()
    assert jobs.cancel(job_id) == "cancelled"
    job = jobs.get(job_id)
    assert job.state == "cancelled" and job.wake_at is None and job.finished_at is not None
    wake(job_id)
    assert jobs.Worker().run_one() is None


# --- the app's transaction ---------------------------------------------------------


def app_rows() -> None:
    with platform.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS app_rows (job_id uuid PRIMARY KEY)")


def test_a_job_and_the_apps_row_commit_together(queue_db):
    app_rows()
    with platform.connect() as conn:
        job_id = jobs.create("offer", {"text": "hi"}, "anna", conn=conn)
        assert jobs.Worker().run_one() is None  # not committed: no worker sees it
        conn.execute("INSERT INTO app_rows (job_id) VALUES (%s)", (job_id,))
    assert jobs.Worker().run_one().id == job_id
    with pytest.raises(RuntimeError), platform.connect() as conn:
        lost = jobs.create("offer", {"text": "no"}, "anna", conn=conn)
        raise RuntimeError("the app's insert failed")
    assert jobs.get(lost) is None


def test_approve_inside_the_apps_transaction(queue_db):
    job_id = jobs.create("offer", {"text": "hi"}, "anna")
    jobs.Worker().run_one()
    with pytest.raises(RuntimeError), platform.connect() as conn:
        assert jobs.approve(job_id, conn=conn)
        raise RuntimeError("the app could not record who approved")
    assert jobs.get(job_id).state == "needs_review"
    with platform.connect() as conn:
        assert jobs.approve(job_id, conn=conn)
        assert not jobs.approve(job_id, conn=conn)  # a second approve changes nothing
    assert jobs.get(job_id).state == "done"


def test_recent_by_kind_is_not_crowded_out(queue_db):
    note = jobs.Kind("Note", (jobs.Step("write", run=lambda j, f: "ok"),))
    jobs.register({**KINDS, "note": note})
    first = jobs.create("note", {}, "anna")
    for _ in range(3):
        jobs.create("offer", {"text": "x"}, "anna")
    assert [j.id for j in jobs.recent(limit=2, kinds=["note"])] == [first]
    assert jobs.recent(kinds=[]) == []
    assert len(jobs.recent()) == 4


def test_a_superseded_job_waits_for_nobody(queue_db):
    waiting = jobs.create("offer", {"text": "a"}, "anna")
    jobs.Worker().run_one()
    with platform.connect() as conn:
        assert jobs.supersede(waiting, conn=conn)
        assert not jobs.supersede(waiting, conn=conn)  # once
    assert jobs.get(waiting).state == "cancelled"
    assert jobs.queue.attention(24, 20)[1] == []
    queued = jobs.create("offer", {"text": "b"}, "anna")
    assert not jobs.supersede(queued)  # still to run: a person cancels that instead


def test_a_dismissed_failure_waits_for_nobody(queue_db):
    """Fabian 2026-12-19: old failures kept the agent on "Needs you" with no way
    to clear them. Dismissed, a failure stays failed but leaves the attention."""
    failed = jobs.create("offer", {"text": "a"}, "anna")
    with platform.connect() as conn:
        conn.execute(
            "UPDATE jobs SET state = 'failed', finished_at = now() WHERE id = %s", (failed,)
        )
    assert [j.id for j in jobs.queue.attention(24, 20)[1]] == [failed]
    assert jobs.dismiss(failed, "Ben")
    assert not jobs.dismiss(failed, "Anna")  # once; the first one stays
    job = jobs.get(failed)
    assert (job.state, job.dismissed_by) == ("failed", "Ben") and job.dismissed_at
    counts, needing = jobs.queue.attention(24, 20)
    assert needing == [] and "failed" not in counts
    assert jobs.get(failed).id in [j.id for j in jobs.recent()]  # still listed
    queued = jobs.create("offer", {"text": "b"}, "anna")
    assert not jobs.dismiss(queued, "Ben")  # only a failure is dismissed


def test_a_draining_worker_claims_nothing_and_the_job_waits(queue_db, monkeypatch):
    """infra#1396: the old slot after a switch leaves new jobs to the new one."""
    import threading

    from nexpatch_app.jobs import worker

    monkeypatch.setattr(worker, "_DRAINING", threading.Event())
    job_id = jobs.create("offer", {"text": "hi"}, "anna")
    assert worker.drain() == 0
    assert jobs.Worker().run_one() is None
    assert jobs.get(job_id).state == "queued"
    worker._DRAINING.clear()  # the new slot's process never drained
    assert jobs.Worker().run_one().id == job_id
