"""`nexpatch-app check --live <base-url>` against apps made with platform.setup."""

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.testclient import TestClient

from nexpatch_app import cli, platform, telemetry
from nexpatch_app import config as appconfig
from tests.test_config import CONTAINER, CONTAINER_V2, JOBS_V2


@pytest.fixture(autouse=True)
def fresh_metrics(monkeypatch):
    """Each app its own registry, so app_info has one sample."""
    monkeypatch.setattr(platform, "metrics", telemetry.Metrics())
    monkeypatch.setattr(telemetry, "READY_CACHE_SECONDS", 0.0)


def _serve(monkeypatch, app: FastAPI) -> None:
    client = TestClient(app, raise_server_exceptions=False)

    def get(url):
        assert url.startswith("http://app.test:8000/")
        response = client.get(url.removeprefix("http://app.test:8000"))
        return response.status_code, response.headers.get("content-type", ""), response.content

    monkeypatch.setattr(cli, "_live_get", get)


def _setup(data) -> FastAPI:
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(data), log_json=False)
    return app


@pytest.mark.parametrize("data", [CONTAINER_V2, JOBS_V2, CONTAINER])
def test_a_kit_app_passes(monkeypatch, capsys, data):
    app = _setup(data)
    if data is JOBS_V2:
        platform.metrics.jobs()
    _serve(monkeypatch, app)
    assert cli.main(["check", "--live", "http://app.test:8000/"]) == 0, capsys.readouterr().err
    assert "ok: http://app.test:8000" in capsys.readouterr().out


def test_jobs_metrics_are_required_for_jobs(monkeypatch, capsys):
    _serve(monkeypatch, _setup(JOBS_V2))
    assert cli.main(["check", "--live", "http://app.test:8000"]) == 1
    err = capsys.readouterr().err
    assert "app_jobs (gauge) is missing" in err
    assert "app_job_duration_seconds (histogram) is missing" in err


def test_a_down_app_still_has_the_right_shape(monkeypatch, capsys):
    app = _setup(CONTAINER_V2)
    platform.add_check("broken", lambda: "no")
    _serve(monkeypatch, app)
    assert cli.main(["check", "--live", "http://app.test:8000"]) == 0, capsys.readouterr().err


def _bare_app(ready=None, metrics_text=None, about=None, live=None):
    """An app in another language, by hand."""
    app = FastAPI()
    about = about or {
        "contract": 2,
        "id": "app_7kq2m9x4tc",
        "name": "x",
        "owner": "fabian",
        "kind": "container",
        "template": "web",
        "version": "1.0.0",
        "revision": "abc",
    }
    ready = ready or {
        "status": "ok",
        "checks": {"database": {"status": "ok", "ms": 2}},
        "version": "1.0.0",
        "revision": "abc",
        "contract": 2,
        "template": "web",
    }
    metrics_text = metrics_text or (
        "# TYPE app_info gauge\n"
        'app_info{version="1.0.0",revision="abc",contract="2",template="web"} 1\n'
        "# TYPE app_http_requests_total counter\n"
        "# TYPE app_http_request_duration_seconds histogram\n"
        "# TYPE app_ready gauge\napp_ready 1\n"
    )
    app.get("/_app/health/live")(lambda: live or {"status": "ok"})
    app.get("/_app/health/ready")(
        lambda: JSONResponse(ready, status_code=503 if ready.get("status") == "down" else 200)
    )
    app.get("/_app/metrics")(lambda: PlainTextResponse(metrics_text))
    app.get("/.well-known/nexpatch-app")(lambda: about)
    return app


def _problems(monkeypatch, app) -> list[str]:
    _serve(monkeypatch, app)
    return cli.check_live("http://app.test:8000")


def test_a_hand_made_app_passes(monkeypatch):
    assert _problems(monkeypatch, _bare_app()) == []


def test_problems_one_line_each(monkeypatch):
    problems = _problems(
        monkeypatch,
        _bare_app(
            live={"status": "fine"},
            ready={
                "status": "maybe",
                "checks": {"database": {"status": "ok"}},
                "version": "1.0.0",
                "revision": "abc",
                "contract": 2,
                "template": "web",
            },
            metrics_text=(
                "# TYPE app_info gauge\n"
                'app_info{version="0.9.0",revision="abc",contract="2",template="web"} 1\n'
                "# TYPE app_http_requests_total gauge\n"
            ),
        ),
    )
    text = "\n".join(problems)
    assert '/_app/health/live: the answer is not {"status": "ok"}' in text
    assert "status 'maybe'" in text
    assert "check database: ms None" in text
    assert "app_http_requests_total is a gauge, not a counter" in text
    assert "app_http_request_duration_seconds (histogram) is missing" in text
    assert "app_ready (gauge) is missing" in text
    assert "app_info version='0.9.0', well-known says '1.0.0'" in text


def test_ready_status_and_http_status_agree(monkeypatch):
    app = FastAPI()
    base = _bare_app()
    for route in base.routes:
        if getattr(route, "path", "") != "/_app/health/ready":
            app.router.routes.append(route)
    app.get("/_app/health/ready")(
        lambda: JSONResponse(
            {
                "status": "ok",
                "checks": {},
                "version": "1.0.0",
                "revision": "abc",
                "contract": 2,
                "template": "web",
            },
            status_code=503,
        )
    )
    assert any("503 only for down" in p for p in _problems(monkeypatch, app))


def test_unreachable_and_bad_addresses(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_live_get", lambda url: (0, "", b"ConnectionRefusedError"))
    problems = cli.check_live("http://app.test:8000")
    assert len(problems) == 4 and all("ConnectionRefusedError" in p for p in problems)
    assert cli.check_live("ftp://x") == ["ftp://x: an http:// or https:// address"]
    assert cli.main(["check", ".", "..", "--live", "http://x"]) == 1
    assert "the app's address and one folder" in capsys.readouterr().err
    assert cli.main(["check", ".", "--live", "http://x"]) == 1
    assert ".: no app.toml" in capsys.readouterr().err


def test_live_get_against_nothing():
    status, _, body = cli._live_get("http://127.0.0.1:9/_app/health/live")
    assert status == 0 and body
