import json

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from nexpatch_app import config as appconfig
from nexpatch_app import platform
from tests.test_config import CONTAINER

CFG = appconfig.parse(CONTAINER)


def _request(headers: dict[str, str]) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": raw})


@pytest.fixture
def client():
    app = FastAPI()
    platform.setup(app, config=CFG)

    @app.get("/")
    def home():
        return {"ok": True}

    return TestClient(app)


def test_setup_healthz_and_well_known(client, monkeypatch):
    assert client.get("/healthz").json() == {"status": "ok"}
    about = client.get("/.well-known/nexpatch-app").json()
    assert about == {
        "contract": 1,
        "id": "app_7kq2m9x4tc",
        "name": "angebote",
        "owner": "fabian",
        "kind": "container",
        "template": None,
        "design": "nexpatch/1",
        "version": "0.0.0",
        "revision": "unknown",
    }
    monkeypatch.setenv("APP_VERSION", "1.2.3")
    monkeypatch.setenv("APP_REVISION", "a" * 40)
    about = client.get("/.well-known/nexpatch-app").json()
    assert (about["version"], about["revision"]) == ("1.2.3", "a" * 40)


def test_setup_serves_kit_and_brand(client):
    for path in ("/_kit/app.css", "/_kit/shell.css", "/_brand/tokens.css"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "text/css" in response.headers["content-type"]
    assert client.get("/_brand/logo.svg").status_code == 200
    assert client.get("/_kit/send.js").status_code == 200
    assert client.get("/_kit/../config.py").status_code == 404


def test_setup_security_headers(client):
    response = client.get("/")
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_setup_uses_the_health_path():
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(CONTAINER | {"health": "/ready"}))
    assert TestClient(app).get("/ready").status_code == 200


def test_current_user_from_the_gate_headers(signed_in):
    user = platform.current_user(_request(signed_in))
    assert user == platform.User(
        name="anna", email="anna@nexpatch.ai", groups=("staff", "founders")
    )
    assert user.display == "anna@nexpatch.ai"
    assert user.initials == "AN"
    assert platform.User("max.muster", "", ()).initials == "MM"


def test_no_user_on_a_public_path():
    assert platform.current_user(_request({})) is None


def test_require_user_refuses_without_sign_in():
    with pytest.raises(Exception) as e:
        platform.require_user(_request({}))
    assert e.value.status_code == 401


def test_database_url_reads_the_file(tmp_path, monkeypatch):
    secret = tmp_path / "db"
    secret.write_text("postgresql://u:p@h/d\n")
    monkeypatch.setenv("DATABASE_URL_FILE", str(secret))
    assert platform.has_database()
    assert platform.database_url() == "postgresql://u:p@h/d"


def test_database_url_without_database():
    assert not platform.has_database()
    with pytest.raises(platform.PlatformError, match="DATABASE_URL_FILE is not set"):
        platform.database_url()


def test_database_url_file_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL_FILE", str(tmp_path / "nope"))
    with pytest.raises(platform.PlatformError, match="cannot read"):
        platform.database_url()


def test_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert platform.data_dir() == tmp_path


def test_check_environment_names_what_is_missing(monkeypatch):
    with pytest.raises(platform.PlatformError, match="LLM_BASE_URL, LLM_API_KEY_FILE"):
        platform.check_environment(["model"])
    platform.check_environment([])


def test_check_environment_reads_the_secret_files(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL_FILE", str(tmp_path / "missing"))
    with pytest.raises(platform.PlatformError, match="cannot read"):
        platform.check_environment(["database"])


def test_app_name(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_NAME", "hello")
    assert platform.app_name() == "hello"


def _fake_model(seen: list, status: int = 200, answer: object = None):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if answer is not None:
            return httpx.Response(status, json=answer)
        return httpx.Response(
            status, json={"choices": [{"message": {"role": "assistant", "content": " Hi! "}}]}
        )

    return httpx.MockTransport(handler)


@pytest.mark.anyio
async def test_llm_chat_asks_the_relay(model_env):
    seen: list[httpx.Request] = []
    answer = await platform.llm_chat(
        [{"role": "user", "content": "Hello?"}], max_tokens=20, transport=_fake_model(seen)
    )
    assert answer == "Hi!"
    (request,) = seen
    assert str(request.url) == "http://relay:8080/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer relay-token"
    body = json.loads(request.content)
    assert body == {
        "model": "nexpatch-chat",
        "messages": [{"role": "user", "content": "Hello?"}],
        "max_tokens": 20,
    }


@pytest.mark.anyio
async def test_llm_chat_error_status(model_env):
    with pytest.raises(platform.ModelError, match="503"):
        await platform.llm_chat([], transport=_fake_model([], status=503))


@pytest.mark.anyio
async def test_llm_chat_unexpected_answer(model_env):
    with pytest.raises(platform.ModelError, match="shape"):
        await platform.llm_chat([], transport=_fake_model([], answer={"x": 1}))


@pytest.mark.anyio
async def test_llm_chat_without_model():
    with pytest.raises(platform.PlatformError, match="LLM_BASE_URL is not set"):
        await platform.llm_chat([])


def _form_app():
    app = FastAPI()

    @app.post("/f")
    async def f(request: Request):
        return await platform.read_form(request)

    return TestClient(app)


def test_read_form():
    response = _form_app().post(
        "/f",
        content="a=1&b=x+y&a=2",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert response.json() == {"a": "1", "b": "x y"}


def test_read_form_refuses_another_site():
    response = _form_app().post(
        "/f",
        content="a=1",
        headers={
            "content-type": "application/x-www-form-urlencoded",
            "origin": "https://evil.example",
        },
    )
    assert response.status_code == 403


def test_read_form_refuses_other_content():
    response = _form_app().post("/f", json={"a": 1})
    assert response.status_code == 415


def test_read_form_refuses_large_bodies():
    response = _form_app().post(
        "/f",
        content="a=" + "x" * platform.FORM_LIMIT,
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 413


def test_drain_stops_taking_jobs_and_says_what_still_runs(client, monkeypatch):
    """infra#1396: apphost drains the old slot after a deploy's switch."""
    from nexpatch_app.jobs import worker

    monkeypatch.setattr(worker, "_DRAINING", __import__("threading").Event())
    busy = worker.Worker()
    busy.running.add("job-1")
    assert client.get("/_app/health/drain").json() == {"draining": False, "running": 1}
    assert client.post("/_app/health/drain").json() == {"draining": True, "running": 1}
    assert worker.draining()
    busy.running.clear()
    assert client.get("/_app/health/drain").json() == {"draining": True, "running": 0}


def test_drain_is_refused_through_the_gate(client, monkeypatch):
    from nexpatch_app.jobs import worker

    monkeypatch.setattr(worker, "_DRAINING", __import__("threading").Event())
    response = client.post(
        "/_app/health/drain", headers={"X-Auth-Request-Email": "anna@nexpatch.ai"}
    )
    assert response.status_code == 404 and not worker.draining()


def test_no_drain_route_without_a_database():
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(CONTAINER | {"needs": ["model"]}))
    assert TestClient(app).post("/_app/health/drain").status_code == 404
