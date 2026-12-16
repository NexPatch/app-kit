"""Contract v2's endpoints, metrics and logs (infra plan 036, D249)."""

import asyncio
import json
import logging
import time

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from nexpatch_app import config as appconfig
from nexpatch_app import platform, telemetry
from tests.test_config import CONTAINER, CONTAINER_V2, JOBS_V2

V2 = appconfig.parse(CONTAINER_V2)


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    monkeypatch.setattr(telemetry, "READY_CACHE_SECONDS", 0.0)


def _app(config=V2, **kwargs) -> TestClient:
    app = FastAPI()
    platform.setup(app, config=config, log_json=False, **kwargs)

    @app.get("/items/{item_id}")
    def item(item_id: int):
        if item_id == 0:
            raise HTTPException(404)
        if item_id == 5:
            raise RuntimeError("boom")
        return {"id": item_id}

    return TestClient(app, raise_server_exceptions=False)


def _sample(text: str, line_start: str) -> float | None:
    for line in text.splitlines():
        if line.startswith(line_start + " "):
            return float(line.rsplit(" ", 1)[1])
    return None


def test_live():
    assert _app().get("/_app/health/live").json() == {"status": "ok"}


def test_ready_without_needs(monkeypatch):
    monkeypatch.setenv("APP_VERSION", "1.2.3")
    monkeypatch.setenv("APP_REVISION", "abc")
    response = _app().get("/_app/health/ready")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {},
        "version": "1.2.3",
        "revision": "abc",
        "contract": 2,
        "template": "web",
    }


def test_v1_keeps_its_health_path_and_gets_the_new_endpoints():
    client = _app(appconfig.parse(CONTAINER))
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/_app/health/live").status_code == 200
    ready = client.get("/_app/health/ready").json()
    assert (ready["contract"], ready["template"]) == (1, None)
    assert client.get("/.well-known/nexpatch-app").json()["template"] is None


def test_v2_has_no_extra_health_route():
    client = _app()
    assert client.get("/healthz").status_code == 404
    assert client.get("/.well-known/nexpatch-app").json()["template"] == "web"


def test_volume_check(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    client = _app()
    body = client.get("/_app/health/ready").json()
    assert body["checks"]["volume"]["status"] == "ok"
    assert isinstance(body["checks"]["volume"]["ms"], int)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "missing"))
    response = client.get("/_app/health/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "down"
    assert response.json()["checks"]["volume"] == {
        "status": "down",
        "ms": response.json()["checks"]["volume"]["ms"],
        "detail": "DATA_DIR is not a folder",
    }


def test_database_check_is_critical(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL_FILE", str(tmp_path / "missing"))
    response = _app().get("/_app/health/ready")
    assert response.status_code == 503
    check = response.json()["checks"]["database"]
    assert check["status"] == "down" and "cannot read" in check["detail"]


def test_database_check_against_postgres(database_url):
    assert _app().get("/_app/health/ready").json()["checks"]["database"]["status"] == "ok"


def test_model_check_is_not_critical(model_env, monkeypatch):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(503)

    monkeypatch.setattr(platform, "CHECK_TRANSPORT", httpx.MockTransport(handler))
    response = _app().get("/_app/health/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["checks"]["model"]["detail"] == "the model relay answered 503"
    assert str(seen[0].url) == "http://relay:8080/v1/models"
    assert seen[0].headers["authorization"] == "Bearer relay-token"
    monkeypatch.setattr(
        platform, "CHECK_TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    )
    assert _app().get("/_app/health/ready").json()["checks"]["model"]["status"] == "ok"


def test_agents_check(agents_env, monkeypatch):
    def unreachable(request):
        raise httpx.ConnectError("no route to relay.internal")

    monkeypatch.setattr(platform, "CHECK_TRANSPORT", httpx.MockTransport(unreachable))
    body = _app().get("/_app/health/ready").json()
    assert body["status"] == "degraded"
    assert body["checks"]["agents"]["status"] == "degraded"
    assert "relay.internal" not in json.dumps(body)


def test_add_check_sync_async_and_failures():
    async def slow_ok():
        await asyncio.sleep(0)

    platform.add_check("sync_ok", lambda: None)
    platform.add_check("async_ok", slow_ok)
    platform.add_check("true", lambda: True)
    platform.add_check("text", lambda: "the queue is stuck " + "x" * 300, critical=False)
    platform.add_check("raises", lambda: (_ for _ in ()).throw(ValueError("bad")), critical=False)
    body = _app().get("/_app/health/ready").json()
    checks = body["checks"]
    assert [checks[n]["status"] for n in ("sync_ok", "async_ok", "true")] == ["ok"] * 3
    assert checks["text"]["status"] == "degraded" and len(checks["text"]["detail"]) == 200
    assert checks["raises"] == {"status": "degraded", "ms": checks["raises"]["ms"], "detail": "bad"}
    assert body["status"] == "degraded"
    platform.add_check("critical", lambda: False)
    response = _app().get("/_app/health/ready")
    assert response.status_code == 503 and response.json()["status"] == "down"
    platform.remove_check("critical")
    assert _app().get("/_app/health/ready").status_code == 200


def test_add_check_refuses_bad_names():
    with pytest.raises(ValueError):
        platform.add_check("Bad Name", lambda: None)
    with pytest.raises(TypeError):
        platform.add_check("x", "not callable")


def test_checks_run_concurrently_with_a_time_limit(monkeypatch):
    monkeypatch.setattr(telemetry, "CHECK_TIMEOUT", 0.3)
    for name in ("a", "b", "c"):
        platform.add_check(name, lambda: time.sleep(0.2))

    async def hangs():
        await asyncio.sleep(5)

    platform.add_check("hangs", hangs, critical=False)
    started = time.monotonic()
    body = _app().get("/_app/health/ready").json()
    assert time.monotonic() - started < 1.0
    assert body["checks"]["hangs"]["detail"] == "no answer within 0.3 s"
    assert body["checks"]["a"]["status"] == "ok"


def test_ready_is_cached_and_shared(monkeypatch):
    monkeypatch.setattr(telemetry, "READY_CACHE_SECONDS", 5.0)
    calls = []

    async def counted():
        calls.append(1)
        await asyncio.sleep(0.05)

    platform.add_check("counted", counted)
    readiness = telemetry.Readiness(lambda: platform.about(V2), dict, telemetry.Metrics())

    async def many():
        return await asyncio.gather(*(readiness.answer() for _ in range(5)))

    answers = asyncio.run(many())
    assert len(calls) == 1 and all(a is answers[0] for a in answers)
    asyncio.run(readiness.answer())
    assert len(calls) == 1  # within 5 s
    platform.add_check("other", lambda: None)  # a new check: answered afresh
    asyncio.run(readiness.answer())
    assert len(calls) == 2


def test_heartbeat_check():
    assert platform.heartbeat_check(lambda: None)() == "no worker heartbeat yet"
    assert platform.heartbeat_check(lambda: time.time())() is None
    assert "old" in platform.heartbeat_check(lambda: time.time() - 120, max_age=60)()


# --- metrics -------------------------------------------------------------------


def test_metrics_endpoint_and_request_metrics(monkeypatch):
    monkeypatch.setenv("APP_VERSION", "1.2.3")
    client = _app()
    before = client.get("/_app/metrics").text
    route = 'app_http_requests_total{method="GET",route="/items/{item_id}",status="%s"}'
    old = {s: _sample(before, route % s) or 0 for s in ("2xx", "4xx", "5xx")}
    unmatched = (
        _sample(before, 'app_http_requests_total{method="GET",route="<unmatched>",status="4xx"}')
        or 0
    )
    client.get("/items/1?secret=x")
    client.get("/items/0")
    client.get("/items/5")
    client.get("/no/such/path")
    for excluded in ("/_kit/app.css", "/_brand/tokens.css", "/_app/health/live", "/static/x"):
        client.get(excluded)
    response = client.get("/_app/metrics")
    assert response.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"
    text = response.text
    for status in ("2xx", "4xx", "5xx"):
        assert _sample(text, route % status) == old[status] + 1, status
    assert (
        _sample(text, 'app_http_requests_total{method="GET",route="<unmatched>",status="4xx"}')
        == unmatched + 1
    )
    assert "/_kit/" not in text and "/_app/" not in text and "/static/" not in text
    assert "secret" not in text and "/items/1" not in text
    assert (
        'app_http_request_duration_seconds_bucket{le="0.005",method="GET",route="/items/{item_id}"}'
        in text
    )
    assert 'app_info{contract="2",revision="unknown",template="web",version="1.2.3"} 1.0' in text
    assert "# TYPE app_ready gauge" in text
    assert "_created" not in text


def test_app_ready_follows_the_last_answer():
    client = _app()
    client.get("/_app/health/ready")
    assert _sample(client.get("/_app/metrics").text, "app_ready") == 1.0
    platform.add_check("broken", lambda: "no")
    client.get("/_app/health/ready")
    assert _sample(client.get("/_app/metrics").text, "app_ready") == 0.0


def test_own_metrics():
    m = telemetry.Metrics()
    sent = m.counter("app_offers_sent_total", "Offers sent.", ("channel",))
    sent.labels(channel="mail").inc()
    assert m.counter("app_offers_sent_total", "Offers sent.", ("channel",)) is sent
    m.gauge("app_open_offers", "Open offers.").set(3)
    m.histogram("app_render_seconds", "Render time.", buckets=(1, 2)).observe(1.5)
    text = m.exposition().decode()
    assert 'app_offers_sent_total{channel="mail"} 1.0' in text
    assert "app_open_offers 3.0" in text
    assert 'app_render_seconds_bucket{le="2.0"} 1.0' in text
    for bad in ("offers_total", "App_x", "app_info", "app_jobs", "app_http_requests", "app_ready"):
        with pytest.raises(ValueError):
            m.counter(bad, "x")
    with pytest.raises(ValueError, match="another type"):
        m.gauge("app_offers_sent_total", "x", ("channel",))
    with pytest.raises(ValueError, match="label"):
        m.gauge("app_x", "x", ("Bad-Label",))
    assert platform.metrics.registry is not m.registry


def test_jobs_metrics():
    m = telemetry.Metrics()
    jobs = m.jobs()
    assert m.jobs() is jobs
    text = m.exposition().decode()
    for state in telemetry.JOB_STATES:
        assert f'app_jobs{{state="{state}"}} 0.0' in text
    jobs.set_counts({"running": 1, "queued": 4})
    jobs.observe("render", "done", 42)
    text = m.exposition().decode()
    assert 'app_jobs{state="queued"} 4.0' in text
    assert 'app_job_duration_seconds_bucket{kind="render",le="60.0",result="done"} 1.0' in text
    assert 'app_job_duration_seconds_bucket{kind="render",le="30.0",result="done"} 0.0' in text


# --- request id and logs ---------------------------------------------------------


def test_request_id_is_echoed_or_made():
    client = _app()
    assert (
        client.get("/items/1", headers={"X-Request-Id": "abc-123"}).headers["x-request-id"]
        == "abc-123"
    )
    made = client.get("/items/1").headers["x-request-id"]
    assert len(made) == 32
    bad = client.get("/items/1", headers={"X-Request-Id": "a b<script>"}).headers["x-request-id"]
    assert bad != "a b<script>" and len(bad) == 32
    assert client.get("/no/route").headers["x-request-id"]


def test_json_log_lines(capsys):
    telemetry.configure_logging()
    try:
        app = FastAPI()
        platform.setup(app, config=V2, log_json=True)

        @app.get("/hello")
        def hello():
            assert platform.request_id() == "rid-1"
            logging.getLogger("app").warning("said hello")
            return {}

        TestClient(app).get("/hello?name=anna", headers={"X-Request-Id": "rid-1"})
        lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]
        said = next(line for line in lines if line["msg"] == "said hello")
        assert said["level"] == "warning" and said["logger"] == "app"
        assert said["request_id"] == "rid-1"
        assert said["ts"].endswith("Z") and "T" in said["ts"]
        access = next(line for line in lines if line["msg"].startswith("GET /hello"))
        assert access["msg"].startswith("GET /hello 200 ")
        assert "anna" not in json.dumps(lines)
        assert logging.getLogger("uvicorn.access").disabled
    finally:
        root = logging.getLogger()
        for handler in list(root.handlers):
            if isinstance(handler.formatter, telemetry.JsonFormatter):
                root.removeHandler(handler)


def test_jobs_template_config():
    cfg = appconfig.parse(JOBS_V2)
    body = _app(cfg).get("/.well-known/nexpatch-app").json()
    assert body["template"] == "jobs"
