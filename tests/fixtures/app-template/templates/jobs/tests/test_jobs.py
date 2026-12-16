from nexpatch_app import platform

from app import jobs


def test_jobs_metrics_and_check(client, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    jobs.register()
    jobs.JOBS.set_counts({"queued": 2})
    jobs.finished("example", "done", 3.0)
    text = client.get("/_app/metrics").text
    assert 'app_jobs{state="queued"} 2.0' in text
    assert 'app_job_duration_seconds_count{kind="example",result="done"} 1.0' in text
    try:
        # No heartbeat yet: the critical check "jobs" makes the app down.
        ready = client.get("/_app/health/ready")
        assert ready.status_code == 503
        assert ready.json()["checks"]["jobs"]["status"] == "down"
        jobs.beat()
        platform.add_check("jobs", platform.heartbeat_check(jobs.last_beat))
        assert client.get("/_app/health/ready").status_code == 200
    finally:
        platform.remove_check("jobs")
