"""Contract v3 (infra plan 037): provided tools, call_tool, the data endpoints,
well-known, and what `nexpatch-app check` and `check --live` say about them."""

import asyncio
import datetime as dt
import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from nexpatch_app import cli, platform, telemetry, tools
from nexpatch_app import config as appconfig
from tests.test_config import CONTAINER_V2, CONTAINER_V3, MINIMAL_V3, STATIC_V3

# CONTAINER_V3 provides list_offers and keeps personal data.
CFG = appconfig.parse(CONTAINER_V3)


class OffersIn(BaseModel):
    customer: str
    limit: int = 10


class Offer(BaseModel):
    id: int
    title: str


class OffersOut(BaseModel):
    offers: list[Offer]


def _register_list_offers():
    @platform.tool("list_offers", "Open offers")
    def list_offers(data: OffersIn, call: platform.ToolCall) -> OffersOut:
        if data.customer == "missing":
            raise platform.ToolError("no such customer", 404)
        if data.customer == "broken":
            raise RuntimeError("secret detail")
        if data.customer == "wrong":
            return {"offers": "not a list"}
        title = f"{data.customer} for {call.email or '-'} via {call.caller or '-'}"
        return OffersOut(offers=[Offer(id=i, title=title) for i in range(min(data.limit, 2))])

    return list_offers


def _register_data(store: dict[str, list[dict]]):
    @platform.data_export
    def export(email: str) -> list[dict]:
        return [{"email": email, "when": dt.date(2027, 1, 2), **r} for r in store.get(email, [])]

    @platform.data_delete
    async def delete(email: str) -> int:
        return len(store.pop(email, []))


@pytest.fixture(autouse=True)
def fresh_metrics(monkeypatch):
    monkeypatch.setattr(platform, "metrics", telemetry.Metrics())
    monkeypatch.setattr(telemetry, "READY_CACHE_SECONDS", 0.0)


def _app(data=CONTAINER_V3) -> FastAPI:
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(data), log_json=False)
    return app


# --- the tool routes ------------------------------------------------------------


def test_tools_are_listed_with_their_schemas():
    client = TestClient(_app())
    assert client.get("/_app/tools").json() == {"contract": 3, "app": CFG.id, "tools": []}
    _register_list_offers()  # after setup: the routes read the registry per request
    listing = client.get("/_app/tools").json()
    (tool,) = listing["tools"]
    assert (tool["name"], tool["description"]) == ("list_offers", "Open offers")
    assert tool["input_schema"]["type"] == "object"
    assert tool["input_schema"]["required"] == ["customer"]
    assert tool["input_schema"]["$schema"].endswith("2020-12/schema")
    assert "Offer" in tool["output_schema"]["$defs"]


def test_a_tool_runs_with_who_called():
    _register_list_offers()
    client = TestClient(_app())
    response = client.post(
        "/_app/tools/list_offers",
        json={"customer": "acme", "limit": 1},
        headers={"X-NexPatch-Caller": "app_3m8x2k9pqr", "X-Forwarded-Email": "anna@nexpatch.ai"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "offers": [{"id": 0, "title": "acme for anna@nexpatch.ai via app_3m8x2k9pqr"}]
    }


@pytest.mark.parametrize(
    "body, status, error",
    [
        (b"{not json", 400, "not JSON"),
        (b'{"limit": 2}', 400, "customer"),
        (b'{"customer": "acme", "limit": "many"}', 400, "limit"),
        (b'{"customer": "missing"}', 404, "no such customer"),
        (b'{"customer": "broken"}', 500, "list_offers failed"),
        (b'{"customer": "wrong"}', 500, "output schema"),
    ],
)
def test_tool_errors(body, status, error):
    _register_list_offers()
    client = TestClient(_app(), raise_server_exceptions=False)
    response = client.post("/_app/tools/list_offers", content=body)
    assert response.status_code == status
    assert error in response.json()["error"]
    assert "secret detail" not in response.text


def test_unknown_tool_and_size_limit():
    _register_list_offers()
    client = TestClient(_app())
    assert client.post("/_app/tools/nope", json={}).status_code == 404
    big = json.dumps({"customer": "x" * (tools.BODY_LIMIT + 1)})
    assert client.post("/_app/tools/list_offers", content=big).status_code == 413


def test_async_tool_without_call():
    class In(BaseModel):
        n: int

    class Out(BaseModel):
        double: int

    @platform.tool("double_it", "Twice the number")
    async def double_it(data: In) -> Out:
        await asyncio.sleep(0)
        return Out(double=data.n * 2)

    client = TestClient(_app(MINIMAL_V3))
    assert client.post("/_app/tools/double_it", json={"n": 21}).json() == {"double": 42}


def test_the_decorator_refuses_what_cannot_be_a_tool():
    with pytest.raises(ValueError, match="tool name"):
        platform.tool("List", "x")
    with pytest.raises(ValueError, match="one line"):
        platform.tool("list_x", "a\nb")
    with pytest.raises(TypeError, match="first parameter"):

        @platform.tool("list_x", "x")
        def no_model(data: dict) -> OffersOut: ...

    with pytest.raises(TypeError, match="return type"):

        @platform.tool("list_x", "x")
        def no_output(data: OffersIn) -> dict: ...

    with pytest.raises(TypeError, match="neither ToolCall"):

        @platform.tool("list_x", "x")
        def extra(data: OffersIn, other: str) -> OffersOut: ...

    _register_list_offers()
    with pytest.raises(ValueError, match="twice"):
        _register_list_offers()


def test_contract_2_apps_have_no_tool_routes():
    client = TestClient(_app(CONTAINER_V2))
    assert client.get("/_app/tools").status_code == 404
    assert client.get("/_app/data/export?user=a@b.c").status_code == 404


# --- the data endpoints -----------------------------------------------------------


def test_data_export_and_delete():
    store = {"anna@nexpatch.ai": [{"note": "one"}, {"note": "two"}]}
    _register_data(store)
    client = TestClient(_app())
    export = client.get("/_app/data/export", params={"user": "anna@nexpatch.ai"}).json()
    assert export == {
        "user": "anna@nexpatch.ai",
        "app": CFG.id,
        "records": [
            {"email": "anna@nexpatch.ai", "when": "2027-01-02", "note": "one"},
            {"email": "anna@nexpatch.ai", "when": "2027-01-02", "note": "two"},
        ],
    }
    deleted = client.post("/_app/data/delete", params={"user": "anna@nexpatch.ai"}).json()
    assert deleted == {"user": "anna@nexpatch.ai", "deleted": 2}
    assert client.post("/_app/data/delete?user=anna@nexpatch.ai").json()["deleted"] == 0
    assert client.get("/_app/data/export").status_code == 400
    assert client.get("/_app/data/export?user=not-an-address").status_code == 400
    assert client.get("/_app/data/delete?user=anna@nexpatch.ai").status_code == 405


def test_data_endpoints_without_handlers_answer_501():
    client = TestClient(_app())
    assert client.get("/_app/data/export?user=a@b.c").status_code == 501
    assert client.post("/_app/data/delete?user=a@b.c").status_code == 501


def test_no_data_endpoints_without_personal_data():
    _register_data({})
    client = TestClient(_app(MINIMAL_V3))
    assert client.get("/_app/data/export?user=a@b.c").status_code == 404


def test_well_known_of_contract_3():
    about = TestClient(_app()).get("/.well-known/nexpatch-app").json()
    assert about["contract"] == 3
    assert (about["tier"], about["review_by"], about["personal"], about["provides"]) == (
        "internal",
        "2027-06-01",
        True,
        ["list_offers"],
    )
    v2 = TestClient(_app(CONTAINER_V2)).get("/.well-known/nexpatch-app").json()
    assert "tier" not in v2 and "provides" not in v2


# --- call_tool ----------------------------------------------------------------------


@pytest.fixture
def relay(monkeypatch, tmp_path):
    token = tmp_path / "agents_key"
    token.write_text("relay-token\n")
    monkeypatch.setenv("TOOLS_URL", "http://relay:8090/")
    monkeypatch.setenv("AGENTS_API_KEY_FILE", str(token))
    seen = []

    def answer(status=200, body=None):
        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(status, json=body if body is not None else {"offers": []})

        return httpx.MockTransport(handler)

    return seen, answer


def test_call_tool_through_the_relay(relay):
    seen, answer = relay
    user = platform.User(name="anna", email="anna@nexpatch.ai", groups=())
    out = asyncio.run(
        platform.call_tool(
            "crm", "list_customers", OffersIn(customer="acme"), user=user, transport=answer()
        )
    )
    assert out == {"offers": []}
    (request,) = seen
    assert str(request.url) == "http://relay:8090/tools/crm/list_customers"
    assert request.headers["authorization"] == "Bearer relay-token"
    assert request.headers["x-forwarded-user"] == "anna"
    assert request.headers["x-forwarded-email"] == "anna@nexpatch.ai"
    assert json.loads(request.content) == {"customer": "acme", "limit": 10}


def test_call_tool_with_an_address_and_the_model_token(relay, monkeypatch, tmp_path):
    seen, answer = relay
    monkeypatch.delenv("AGENTS_API_KEY_FILE")
    key = tmp_path / "llm_key"
    key.write_text("model-relay-token")
    monkeypatch.setenv("LLM_API_KEY_FILE", str(key))
    asyncio.run(
        platform.call_tool("crm", "list_customers", {}, user="bo@nexpatch.ai", transport=answer())
    )
    (request,) = seen
    assert request.headers["authorization"] == "Bearer model-relay-token"
    assert request.headers["x-forwarded-email"] == "bo@nexpatch.ai"
    assert "x-forwarded-user" not in request.headers


def test_call_tool_errors(relay, monkeypatch):
    _, answer = relay
    with pytest.raises(platform.ToolError, match="403: not granted") as e:
        asyncio.run(
            platform.call_tool(
                "crm", "list_customers", {}, transport=answer(403, {"error": "not granted"})
            )
        )
    assert e.value.status == 403
    with pytest.raises(platform.ToolError) as e:
        asyncio.run(platform.call_tool("crm", "list_customers", {}, transport=answer(200, [1])))
    assert "not a JSON object" in str(e.value)

    def down(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(platform.ToolError) as e:
        asyncio.run(
            platform.call_tool("crm", "list_customers", {}, transport=httpx.MockTransport(down))
        )
    assert e.value.status == 0
    with pytest.raises(platform.ToolError, match="a tool's name"):
        asyncio.run(platform.call_tool("crm", "../admin", {}, transport=answer()))
    monkeypatch.delenv("TOOLS_URL")
    with pytest.raises(platform.ToolError, match="TOOLS_URL"):
        asyncio.run(platform.call_tool("crm", "list_customers", {}, transport=answer()))


# --- check --live -----------------------------------------------------------------


def _serve(monkeypatch, app: FastAPI) -> list[tuple[str, str]]:
    client = TestClient(app, raise_server_exceptions=False)
    calls = []

    def request(method, url, body=None, headers=None):
        assert url.startswith("http://app.test:8000/")
        path = url.removeprefix("http://app.test:8000")
        calls.append((method, path))
        response = client.request(method, path, content=body, headers=headers)
        return response.status_code, response.headers.get("content-type", ""), response.content

    monkeypatch.setattr(cli, "_live_get", lambda url: request("GET", url))
    monkeypatch.setattr(
        cli, "_live_post", lambda url, body, headers=None: request("POST", url, body, headers)
    )
    return calls


def test_a_contract_3_kit_app_passes(monkeypatch, capsys):
    _register_list_offers()
    _register_data({})
    calls = _serve(monkeypatch, _app())
    assert cli.check_live("http://app.test:8000", CFG) == []
    assert ("GET", "/_app/tools") in calls
    assert ("POST", "/_app/tools/list_offers") in calls  # with a body that is not JSON
    assert ("POST", "/_app/data/delete?user=nexpatch-app-check%40example.invalid") in calls
    # without app.toml, from what well-known says
    assert cli.check_live("http://app.test:8000") == []


def test_check_live_finds_a_provides_mismatch(monkeypatch):
    _register_data({})

    class In(BaseModel):
        x: int = 0

    @platform.tool("extra_tool", "Not in app.toml")
    def extra_tool(data: In) -> In:
        return data

    _serve(monkeypatch, _app())
    problems = cli.check_live("http://app.test:8000", CFG)
    assert any(
        "differ: served only ['extra_tool'], declared only ['list_offers']" in p for p in problems
    ), problems


def test_check_live_needs_the_data_endpoints(monkeypatch):
    _register_list_offers()
    _serve(monkeypatch, _app())
    problems = "\n".join(cli.check_live("http://app.test:8000", CFG))
    assert "/_app/data/export: answered 501, not 200 (personal = true)" in problems
    assert "/_app/data/delete: answered 501" in problems


def test_check_live_compares_with_app_toml(monkeypatch):
    _register_list_offers()
    _register_data({})
    _serve(monkeypatch, _app())
    other = appconfig.parse(CONTAINER_V3 | {"review_by": "2027-05-01"})
    problems = cli.check_live("http://app.test:8000", other)
    assert problems == [
        "/.well-known/nexpatch-app: review_by '2027-06-01', app.toml says '2027-05-01'"
    ]


def test_check_live_a_contract_3_app_without_tool_routes(monkeypatch):
    """A hand-made app that says contract 3 but serves no /_app/tools."""
    app = _app(CONTAINER_V2)
    about = TestClient(app).get("/.well-known/nexpatch-app").json()
    bare = FastAPI()
    for route in app.routes:
        if getattr(route, "path", "") != "/.well-known/nexpatch-app":
            bare.router.routes.append(route)
    bare.get("/.well-known/nexpatch-app")(lambda: about | {"contract": 3})
    _serve(monkeypatch, bare)
    problems = "\n".join(cli.check_live("http://app.test:8000"))
    assert "['tier', 'review_by', 'personal', 'provides'] missing (contract 3)" in problems
    assert "/_app/tools: answered 404, not 200 (contract 3)" in problems


def test_check_live_from_the_app_folder(monkeypatch, tmp_path, capsys):
    _register_list_offers()
    _register_data({})
    _serve(monkeypatch, _app())
    (tmp_path / "app.toml").write_text(cli.app_toml(CFG))
    assert cli.main(["check", "--live", "http://app.test:8000", str(tmp_path)]) == 0
    assert "as " + str(tmp_path / "app.toml") in capsys.readouterr().out
    monkeypatch.chdir(tmp_path)
    (tmp_path / "app.toml").write_text(cli.app_toml(appconfig.parse(MINIMAL_V3)))
    assert cli.main(["check", "--live", "http://app.test:8000"]) == 1
    assert "declared only []" in capsys.readouterr().err


# --- check: the dates, contract 2, personal data ---------------------------------


def _cfg(**changes):
    return appconfig.parse(CONTAINER_V3 | changes)


@pytest.mark.parametrize(
    "review_by, problem",
    [
        ("2026-12-16", None),
        ("2027-06-17", None),  # 183 days
        ("2027-06-18", "more than 183 days"),
        ("2026-12-15", "has passed"),
    ],
)
def test_review_by_window(review_by, problem):
    problems, warnings = cli.check_dates(_cfg(review_by=review_by), dt.date(2026, 12, 16))
    assert warnings == []
    if problem is None:
        assert problems == []
    else:
        assert len(problems) == 1 and problem in problems[0]


def test_contract_2_warns_and_contract_1_ends():
    v2 = appconfig.parse(CONTAINER_V2)
    problems, warnings = cli.check_dates(v2, dt.date(2026, 12, 16))
    assert problems == [] and "contract 2 is still accepted" in warnings[0]
    v1 = appconfig.parse(
        {k: v for k, v in CONTAINER_V2.items() if k != "template"} | {"contract": 1}
    )
    problems, warnings = cli.check_dates(v1, dt.date(2027, 3, 31))
    assert problems == [] and "accepted until 2027-03-31" in warnings[0]
    problems, warnings = cli.check_dates(v1, dt.date(2027, 4, 1))
    assert "contract 1 ended on 2027-03-31" in problems[0]


def _write_app(tmp_path, cfg, code=""):
    (tmp_path / "app.toml").write_text(cli.app_toml(cfg))
    for name in cli.CONTAINER_FILES:
        (tmp_path / name).write_text("")
    (tmp_path / "Dockerfile").write_text(
        "RUN python -m nexpatch_app.config --check\n" + "\n".join(cfg.labels())
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["nexpatch-app[web] @ https://x/y.whl"]\n'
    )
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text(code)
    return tmp_path


def test_check_a_contract_3_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "today", lambda: dt.date(2026, 12, 16))
    folder = _write_app(tmp_path, CFG, "platform.data_export(f)\nplatform.data_delete(g)\n")
    assert cli.main(["check", str(folder)]) == 0, capsys.readouterr().err
    out = capsys.readouterr().out
    assert "contract 3, tier internal, review by 2027-06-01, provides ['list_offers']" in out
    monkeypatch.setattr(cli, "today", lambda: dt.date(2027, 6, 2))
    assert cli.main(["check", str(folder)]) == 1
    assert "review_by 2027-06-01 has passed" in capsys.readouterr().err


def test_check_personal_data_without_handlers(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "today", lambda: dt.date(2026, 12, 16))
    folder = _write_app(tmp_path, CFG, "platform.data_export(f)\n")
    assert cli.main(["check", str(folder)]) == 1
    assert "never calls ['platform.data_delete']" in capsys.readouterr().err


def test_check_warns_on_contract_2(tmp_path, capsys):
    folder = _write_app(tmp_path, appconfig.parse(CONTAINER_V2))
    assert cli.main(["check", str(folder)]) == 0
    assert "warning: contract 2 is still accepted" in capsys.readouterr().out


def test_check_a_static_contract_3_app(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "today", lambda: dt.date(2026, 12, 16))
    (tmp_path / "app.toml").write_text(cli.app_toml(appconfig.parse(STATIC_V3)))
    (tmp_path / "fields.json").write_text(
        json.dumps({"type": "object", "properties": {"x": {"type": "string"}}})
    )
    (tmp_path / "index.html").write_text(
        '<title>x</title><link rel="stylesheet" href="/_brand/tokens.css">'
        '<link rel="stylesheet" href="/_kit/app.css">'
    )
    assert cli.main(["check", str(tmp_path)]) == 0, capsys.readouterr().err
    assert "provides" not in (tmp_path / "app.toml").read_text()


def test_app_toml_round_trips_contract_3():
    for data in (CONTAINER_V3, MINIMAL_V3, STATIC_V3):
        cfg = appconfig.parse(data)
        import tomllib

        assert appconfig.parse(tomllib.loads(cli.app_toml(cfg))) == cfg


def test_call_tool_prefers_the_tools_token(relay, monkeypatch, tmp_path):
    """apphost gives an app with a grant `uses` TOOLS_API_KEY_FILE."""
    seen, answer = relay
    key = tmp_path / "tools_key"
    key.write_text("tools-token")
    monkeypatch.setenv("TOOLS_API_KEY_FILE", str(key))
    asyncio.run(platform.call_tool("crm", "list_customers", {}, transport=answer()))
    (request,) = seen
    assert request.headers["authorization"] == "Bearer tools-token"
