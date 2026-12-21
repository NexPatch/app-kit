"""The app's roles (infra plan 059): [[role]] in app.toml, NEXPATCH_ACCESS from
apphost, roles_of / require_role / may, and the kit's refusal of a tool."""

import copy
import json
import logging
import tomllib

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from nexpatch_app import cli, design, pages, platform, roles, telemetry
from nexpatch_app import config as appconfig
from tests.test_config import AGENT_V3, CONTAINER_V3, ROLES_V3
from tests.test_contract_v3 import _serve, _write_app

CFG = appconfig.parse(ROLES_V3)
PLAIN = {k: v for k, v in ROLES_V3.items() if k != "role"}


class In(BaseModel):
    text: str = ""


class Out(BaseModel):
    roles: list[str]


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(platform, "metrics", telemetry.Metrics())
    monkeypatch.setattr(telemetry, "READY_CACHE_SECONDS", 0.0)
    monkeypatch.setattr(roles, "_config", CFG)


def _tools():
    for name in ("make_post", "list_posts", "send_post"):

        def run(data: In, call: platform.ToolCall) -> Out:
            return Out(roles=sorted(call.roles))

        platform.tool(name, "A tool")(run)


def _client(data=ROLES_V3) -> TestClient:
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(copy.deepcopy(data)), log_json=False)
    if data.get("role"):

        @app.post("/posts/{number}/approve")
        def approve(number: int, user=Depends(platform.require_role("approver"))) -> dict:  # noqa: B008
            return {"by": user.name, "roles": sorted(platform.roles_of(user))}

    return TestClient(app)


def _decisions(caplog) -> list[dict]:
    return [r.fields for r in caplog.records if hasattr(r, "fields")]


@pytest.fixture
def logged(caplog):
    caplog.set_level(logging.INFO, logger="nexpatch_app.access")
    return caplog


# --- app.toml ------------------------------------------------------------------


def test_roles_and_their_label():
    assert CFG.role_ids == ("reader", "maker", "approver")
    assert CFG.role("maker").title == appconfig.RoleText(de="Macht Beiträge", en="Makes posts")
    assert CFG.role("approver").people_only and not CFG.role("maker").people_only
    assert CFG.labels()["ai.nexpatch.app.roles"] == "reader,maker,approver"
    assert CFG.build_args()["APP_ROLES"] == "reader,maker,approver"
    assert CFG.label_keys[-1] == "roles"


def test_docker_args_carry_the_roles(tmp_path, monkeypatch, capsys):
    (tmp_path / "app.toml").write_text(cli.app_toml(CFG))
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(tmp_path / "app.toml"))
    assert appconfig.main(["--docker-args"]) == 0
    assert "--build-arg APP_ROLES=reader,maker,approver" in capsys.readouterr().out


def test_an_app_without_roles_keeps_its_labels():
    for data in (CONTAINER_V3, AGENT_V3, CONTAINER_V3 | {"role": []}):
        cfg = appconfig.parse(data)
        assert cfg.roles == () and "ai.nexpatch.app.roles" not in cfg.labels()
        assert "APP_ROLES" not in cfg.build_args()
        assert "[[role]]" not in cli.app_toml(cfg)


def test_app_toml_round_trips_the_roles():
    assert appconfig.parse(tomllib.loads(cli.app_toml(CFG))) == CFG


def test_a_template_layer_brings_its_roles(tmp_path):
    (tmp_path / "base").mkdir()
    entry = '[[role]]\nid = "reader"\ntitle = { de = "L", en = "R" }\n'
    (tmp_path / "base" / "pages.toml").write_text(entry)
    template = cli.Template("web", "container", ("base",), ())
    found = cli.template_pages(cli.Manifest(tmp_path, "1", {"web": template}, {}), "web")
    assert [r["id"] for r in found["role"]] == ["reader"]


def test_includes_expand():
    assert CFG.expand_roles(["approver"]) == {"approver", "maker", "reader"}
    assert CFG.expand_roles(["maker"]) == {"maker", "reader"}
    assert CFG.expand_roles(["nothing"]) == frozenset()


def test_check_names_the_roles_and_needs_the_label(tmp_path, monkeypatch, capsys):
    import datetime as dt

    monkeypatch.setattr(cli, "today", lambda: dt.date(2026, 12, 21))
    cfg = appconfig.parse({**ROLES_V3, "agent": {"state": True}, "data": {"personal": False}})
    folder = _write_app(tmp_path, cfg)
    assert cli.main(["check", str(folder)]) == 0, capsys.readouterr().err
    assert "roles ['reader', 'maker', 'approver']" in capsys.readouterr().out
    dockerfile = folder / "Dockerfile"
    dockerfile.write_text(dockerfile.read_text().replace("ai.nexpatch.app.roles", ""))
    assert cli.main(["check", str(folder)]) == 1
    assert "does not set the label ai.nexpatch.app.roles" in capsys.readouterr().err


# --- GET /_app/roles -------------------------------------------------------------


def test_the_roles_endpoint():
    answer = _client().get("/_app/roles").json()
    assert (answer["contract"], answer["app"]) == (3, CFG.id)
    assert answer["roles"][0] == {
        "id": "reader",
        "title": {"de": "Liest", "en": "Reads"},
        "description": {"de": "Sieht Beiträge", "en": "Sees posts"},
        "includes": [],
        "tools": ["list_posts"],
        "people_only": False,
    }
    assert answer["roles"][2]["includes"] == ["maker"] and answer["roles"][2]["people_only"]


def test_check_live_compares_the_roles(monkeypatch):
    app = _client().app
    _serve(monkeypatch, app)
    assert cli._roles_live_problems("http://app.test:8000", CFG) == []
    other = appconfig.parse(
        {**ROLES_V3, "role": [*ROLES_V3["role"], ROLES_V3["role"][0] | {"id": "x1"}]}
    )
    assert "differs from app.toml" in cli._roles_live_problems("http://app.test:8000", other)[0]


# --- an app without roles is as before (D433) --------------------------------------


def test_an_app_without_roles_is_as_before(monkeypatch, logged):
    # Even with a variable meant for an app that has roles.
    monkeypatch.setenv("NEXPATCH_ACCESS", json.dumps({"people": "enforce", "agents": "enforce"}))
    _tools()
    client = _client(PLAIN)
    assert client.get("/_app/roles").status_code == 404
    for headers in ({}, {"X-NexPatch-Caller": "agent:Iris"}, {"X-NexPatch-Caller": CFG.id}):
        response = client.post("/_app/tools/send_post", json={}, headers=headers)
        assert (response.status_code, response.json()) == (200, {"roles": []})
    assert platform.roles_of(platform.User("anna", "", ("staff",))) == frozenset()
    with pytest.raises(ValueError, match="not in app.toml"):
        platform.require_role("maker")
    assert platform.ToolCall("agent:Iris", "", "").roles == frozenset()
    assert not _decisions(logged) and "nobody has a role" not in logged.text


# --- people ----------------------------------------------------------------------


def test_require_role(access, logged):
    client = _client()
    url = "/posts/7/approve"
    assert client.post(url).status_code == 401
    assert client.post(url, headers=access.person()).status_code == 403
    assert client.post(url, headers=access.person("maker")).status_code == 403
    response = client.post(url, headers=access.person("approver"))
    assert response.json() == {"by": "anna", "roles": ["approver", "maker", "reader"]}
    assert (
        _decisions(logged)
        == [
            {
                "event": "access",
                "decision": "refused",
                "who": "anna",
                "role": "approver",
                "path": "/posts/{number}/approve",
            }
        ]
        * 2
    )


def test_log_mode_never_blocks_a_person(access, logged):
    access.set(people="log")
    client = _client()
    response = client.post("/posts/7/approve", headers=access.person())
    # Let through, and the truth stays the truth.
    assert response.json() == {"by": "anna", "roles": []}
    assert [d["decision"] for d in _decisions(logged)] == ["would_refuse"]
    assert client.post("/posts/7/approve").status_code == 401  # nobody signed in, in any mode


def test_the_modes_are_apart(access):
    _tools()
    client = _client()
    access.set(people="log", agents="enforce")
    assert client.post("/posts/7/approve", headers=access.person()).status_code == 200
    call = {"json": {}, "headers": access.agent()}
    assert client.post("/_app/tools/send_post", **call).status_code == 403
    access.set(people="enforce", agents="log")
    assert client.post("/posts/7/approve", headers=access.person()).status_code == 403
    assert client.post("/_app/tools/send_post", **call).status_code == 200


def test_roles_come_from_the_groups(access):
    access.set(groups={"maker": ["marketing", "staff"], "approver": ["founders"]})
    user = platform.User("anna", "anna@nexpatch.ai", ("staff",))
    assert platform.roles_of(user) == {"maker", "reader"}
    assert platform.roles_of(platform.User("a", "", ("/founders",))) == set(CFG.role_ids)
    assert platform.roles_of(platform.User("a", "", ("guests",))) == frozenset()
    assert platform.roles_of(None) == frozenset()


def test_may(access):
    anna = platform.User("anna", "", (access.group("maker"),))
    assert platform.may(anna, "reader") and platform.may(anna, "maker")
    assert not platform.may(anna, "approver") and not platform.may(None, "reader")
    access.set(people="log")
    assert platform.may(anna, "approver")
    with pytest.raises(ValueError, match="aprover"):
        platform.may(anna, "aprover")


def test_may_in_a_template(access, tmp_path):
    (tmp_path / "x.html").write_text('{% if may(user, "approver") %}Approve{% else %}-{% endif %}')
    templates = design.templates(tmp_path)
    app = FastAPI()

    @app.get("/")
    def home(request: platform.Request):
        return pages.render(templates, request, "x.html")

    client = TestClient(app)
    assert client.get("/", headers=access.person("approver")).text == "Approve"
    assert client.get("/", headers=access.person("maker")).text == "-"


def test_a_misspelt_role_is_an_error_at_import():
    with pytest.raises(ValueError, match="aprover"):
        platform.require_role("aprover")


def test_a_route_declared_before_setup_reads_app_toml(tmp_path, monkeypatch):
    monkeypatch.setattr(roles, "_config", None)
    (tmp_path / "app.toml").write_text(cli.app_toml(CFG))
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(tmp_path / "app.toml"))
    platform.require_role("approver")
    with pytest.raises(ValueError):
        platform.require_role("aprover")


def test_the_log_never_holds_an_address(access, logged):
    client = _client()
    for name in ("", "anna@nexpatch.ai"):
        headers = access.person() | {"X-Auth-Request-User": name}
        client.post("/posts/7/approve", headers=headers)
    assert [d["who"] for d in _decisions(logged)] == ["anna", "anna"]
    assert "@" not in logged.text


def test_the_log_line_is_one_json_object(logged, access):
    _client().post("/posts/7/approve", headers=access.person())
    (record,) = [r for r in logged.records if hasattr(r, "fields")]
    line = json.loads(telemetry.JsonFormatter().format(record))
    want = {"event": "access", "decision": "refused", "who": "anna", "role": "approver"}
    assert want.items() <= line.items()
    assert line["level"] == "info" and line["path"] == "/posts/{number}/approve"


# --- NEXPATCH_ACCESS missing or broken: closed ---------------------------------------

ENTRY = {"role": "approver", "groups": ["staff"], "agents": [], "alone": False}
GOOD = {"people": "log", "agents": "log", "access": [ENTRY]}


def test_the_value_as_apphost_writes_it(monkeypatch):
    monkeypatch.setenv("NEXPATCH_ACCESS", json.dumps(GOOD, separators=(",", ":")))
    assert roles.access(CFG) == roles.Access("log", "log", (("approver", ("staff",)),))


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "{not json",
        "[]",
        "null",
        GOOD | {"people": "off"},
        GOOD | {"agents": None},
        {"access": [ENTRY]},
        {"people": "log", "agents": "log"},
        GOOD | {"access": {"approver": ["staff"]}},
        GOOD | {"access": ["approver"]},
        GOOD | {"access": [{"groups": ["staff"]}]},
        GOOD | {"access": [ENTRY, ENTRY]},
        GOOD | {"access": [ENTRY | {"groups": "staff"}]},
        GOOD | {"access": [ENTRY | {"groups": [1]}]},
        GOOD | {"access": [ENTRY | {"agents": "Iris"}]},
        GOOD | {"access": [ENTRY | {"alone": "yes"}]},
    ],
)
def test_missing_or_broken_access_fails_closed(monkeypatch, value, caplog):
    if value is not None:
        text = value if isinstance(value, str) else json.dumps(value)
        monkeypatch.setenv("NEXPATCH_ACCESS", text)
    _tools()
    client = _client()  # it starts, and says so
    assert "nobody has a role" in caplog.text
    headers = {"X-Auth-Request-User": "anna", "X-Auth-Request-Groups": "staff"}
    assert client.post("/posts/7/approve", headers=headers).status_code == 403
    assert not platform.may(platform.User("anna", "", ("staff",)), "reader")
    agent = {"X-NexPatch-Caller": "agent:Iris"}
    assert client.post("/_app/tools/list_posts", json={}, headers=agent).status_code == 403


def test_a_role_app_toml_does_not_have_stops_the_start(monkeypatch):
    value = GOOD | {"access": [ENTRY, ENTRY | {"role": "editor"}]}
    monkeypatch.setenv("NEXPATCH_ACCESS", json.dumps(value))
    with pytest.raises(ValueError, match="editor"):
        _client()
    assert roles.access(CFG) == roles.Access()  # and never opens anything


# --- agents and tools --------------------------------------------------------------


def _call(client, tool, headers, body=None):
    return client.post(f"/_app/tools/{tool}", json=body or {}, headers=headers)


def test_the_kit_refuses_a_tool_outside_the_roles(access, logged):
    _tools()
    client = _client()
    assert _call(client, "list_posts", access.agent("reader")).json() == {"roles": ["reader"]}
    maker = _call(client, "list_posts", access.agent("maker"))
    assert maker.json() == {"roles": ["maker", "reader"]}
    refused = _call(client, "make_post", access.agent("reader"))
    assert refused.status_code == 403 and "make_post" in refused.json()["error"]
    assert _decisions(logged) == [
        {
            "event": "access",
            "decision": "refused",
            "who": "agent:Iris",
            "tool": "make_post",
            "path": "/_app/tools/make_post",
        }
    ]


def test_log_mode_never_blocks_an_agent(access, logged):
    access.set(agents="log")
    _tools()
    # Today's relay sends no roles at all.
    assert _call(_client(), "send_post", {"X-NexPatch-Caller": "agent:Iris"}).status_code == 200
    assert [d["decision"] for d in _decisions(logged)] == ["would_refuse"]


def test_another_app_needs_no_role(access, logged):
    _tools()
    headers = {"X-NexPatch-Caller": "app_3m8x2k9pqr", "X-NexPatch-Roles": "maker"}
    response = _call(_client(), "send_post", headers)
    assert (response.status_code, response.json()) == (200, {"roles": []})
    assert not _decisions(logged)


@pytest.mark.parametrize("caller", ["", "agent:", "agent:app_3m8x2k9pqr", "crm"])
def test_a_caller_that_is_no_app_needs_a_role(access, caller):
    _tools()
    assert _call(_client(), "list_posts", {"X-NexPatch-Caller": caller}).status_code == 403


def test_an_agent_never_has_a_people_only_or_unknown_role(access):
    _tools()
    client = _client()
    headers = {"X-NexPatch-Caller": "agent:Iris", "X-NexPatch-Roles": "approver, editor"}
    assert _call(client, "send_post", headers).status_code == 403
    headers["X-NexPatch-Roles"] = "approver, reader"
    assert _call(client, "list_posts", headers).json() == {"roles": ["reader"]}


def test_the_kits_own_tools(access):
    client = _client()

    def status(tool, headers):
        return _call(client, tool, headers, {"job": "no uuid"}).status_code

    # 400: past the refusal, the input is looked at.
    for tool in ("state", "job_status"):
        assert status(tool, access.agent("reader")) == 400
        assert status(tool, access.agent()) == 403
    assert status("job_cancel", access.agent("reader")) == 403
    assert status("job_cancel", access.agent("maker")) == 400


def test_check_lives_probes_answer_as_before(access):
    """`check --live` and apphost send no caller: 404 and 400, not 403."""
    _tools()
    client = _client()
    assert client.post("/_app/tools/nothing", content=b"{}").status_code == 404
    assert client.post("/_app/tools/make_post", content=b"{not json").status_code == 400


def test_the_testing_helper_knows_the_roles(access):
    with pytest.raises(ValueError, match="editor"):
        access.person("editor")
    with pytest.raises(ValueError, match="editor"):
        access.set(groups={"editor": ["staff"]})
