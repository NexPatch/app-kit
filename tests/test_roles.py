"""The app's roles (infra plan 059): [[role]] in app.toml, NEXPATCH_ACCESS from
apphost, roles_of / require_role / may, and the kit's refusal of a tool."""

import copy
import dataclasses
import json
import logging
import re
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path
from uuid import UUID

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from nexpatch_app import agent as face
from nexpatch_app import cli, design, jobs, pages, panel, platform, roles, telemetry
from nexpatch_app import config as appconfig
from nexpatch_app.jobs import queue
from tests.test_config import AGENT_V3, CONTAINER_V3, ROLES_V3, role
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


@pytest.fixture
def live(monkeypatch, hooks, access):
    """A running app with roles for `check --live`: serve(data) -> its config."""
    platform.state(lambda: {"summary": "Fine"})
    platform.metrics.jobs()

    def serve(data):
        data = {**data, "agent": {"state": True}, "views": [], "data": {"personal": False}}
        data["provides"] = [{"name": n, "description": "A tool"} for n in ("make", "look")]
        for name in ("make", "look"):

            def run(data: In, call: platform.ToolCall) -> Out:
                raise AssertionError("check --live never runs an app's tool")

            platform.tool(name, "A tool")(run)
        cfg = appconfig.parse(data)
        monkeypatch.setattr(roles, "_config", cfg)
        access.set()  # every role of this app, agents on enforce
        app = FastAPI()
        platform.setup(app, config=cfg, log_json=False)
        _serve(monkeypatch, app)
        return cfg

    return serve


LIVE_ROLES = [
    role("boss", people_only=True, includes=["maker"]),
    role("maker", includes=["looker"], tools=["make"]),
    role("looker", tools=["look"]),
]
LIVE = "http://app.test:8000"


def test_check_live_calls_the_tools_as_an_agent_with_a_role(live, access):
    cfg = live(ROLES_V3 | {"role": LIVE_ROLES})
    assert cli._agent_headers(cfg.describe_roles()["roles"]) == {
        "X-NexPatch-Caller": "agent:nexpatch-app-check",
        "X-NexPatch-Roles": "looker,maker",  # the first an agent may have, expanded
    }
    for known in (cfg, None):  # with app.toml, and from /_app/roles
        assert cli.check_live(LIVE, known) == []
        assert cli.check_live_access(LIVE, known) == ([], [])


def test_check_live_with_roles_only_for_people(live, access):
    only = [role("boss", people_only=True, tools=["make", "look"])]
    cfg = live(ROLES_V3 | {"role": only})
    assert cli.check_live(LIVE, cfg) == [] and cli.check_live_access(LIVE, cfg) == ([], [])


def test_check_live_finds_tools_open_without_a_role(live, access, monkeypatch):
    cfg = live(ROLES_V3 | {"role": LIVE_ROLES})
    access.set(agents="log")
    assert cli.check_live(LIVE, cfg) == []
    # The app is on log and the check knows it, or was not told: a note.
    for told in (True, False):
        if not told:
            monkeypatch.delenv("NEXPATCH_ACCESS")
            monkeypatch.setattr(roles, "refuse_tool", lambda *a: False)
        problems, (note,) = cli.check_live_access(LIVE, cfg)
        assert problems == [] and "['make', 'look', 'state']" in note
    # Told that agents are on enforce: a problem.
    access.set()
    (problem,), notes = cli.check_live_access(LIVE, cfg)
    assert "says agents enforce" in problem and notes == []


def test_check_live_of_an_app_without_roles_sends_no_role(live, monkeypatch):
    cfg = live(PLAIN)
    sent = []
    post = cli._live_post
    monkeypatch.setattr(
        cli, "_live_post", lambda url, body, headers=None: sent.append(headers) or post(url, body)
    )
    assert cli.check_live(LIVE, cfg) == [] and cli.check_live_access(LIVE, cfg) == ([], [])
    assert set(sent) == {None}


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


# --- in a tool: may, need_role, who has a role --------------------------------------


def _by(*mine, caller="agent:Iris"):
    return platform.ToolCall(caller, "", "", frozenset(mine))


def test_may_for_a_tool_call(access):
    assert platform.may(_by("maker", "reader"), "maker")
    assert not platform.may(_by("reader"), "maker") and not platform.may(_by(caller=""), "reader")
    # Another app: its grant is the tool itself, but nothing for people only.
    crm = _by(caller="app_3m8x2k9pqr")
    assert platform.may(crm, "maker") and not platform.may(crm, "approver")
    access.set(people="log")  # agents still enforce
    assert not platform.may(_by("reader"), "maker")
    access.set(agents="log")
    assert platform.may(_by("reader"), "maker") and platform.may(crm, "approver")
    with pytest.raises(ValueError, match="editor"):
        platform.may(_by("reader"), "editor")


def test_need_role_in_a_tool(access, logged):
    platform.need_role(_by("maker"), "maker")
    platform.need_role(_by(caller="app_3m8x2k9pqr"), "maker")
    assert not _decisions(logged)
    with pytest.raises(platform.ToolError, match="maker") as refused:
        platform.need_role(_by("reader"), "maker")
    assert refused.value.status == 403
    access.set(agents="log")
    platform.need_role(_by("reader"), "maker")
    assert [(d["decision"], d["who"], d["role"]) for d in _decisions(logged)] == [
        ("refused", "agent:Iris", "maker"),
        ("would_refuse", "agent:Iris", "maker"),
    ]


def test_role_info_names_every_group_that_may(access, monkeypatch):
    access.set(groups={"maker": ["marketing"], "approver": ["founders", "marketing"]})
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    assert platform.role_info("approver") == platform.RoleInfo(
        "approver", "Gibt frei", "Gibt Beiträge frei", ("founders", "marketing")
    )
    # Also through a role that includes it, each group once.
    assert platform.role_info("maker").groups == ("marketing", "founders")
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    assert platform.role_info("approver").title == "Approves"
    monkeypatch.delenv("NEXPATCH_ACCESS")
    assert platform.role_info("approver").groups == ()


# --- the hooks learn who looks -------------------------------------------------------


@pytest.fixture
def hooks(monkeypatch):
    monkeypatch.setattr(face, "_registry", {})


def test_the_state_hooks_learn_who_asks(access, hooks):
    seen = []

    @platform.state
    def state(viewer=None):
        seen.append(viewer)
        return {"summary": "Fine", "counts": {"drafts": int(platform.may(viewer, "maker"))}}

    @platform.state_extra
    async def extra(viewer):
        seen.append(viewer)
        return []

    client = _client()
    assert _call(client, "state", access.agent("reader")).json()["counts"] == {"drafts": 0}
    assert _call(client, "state", access.agent("maker")).json()["counts"] == {"drafts": 1}
    assert client.get("/_app/state").json()["counts"] == {"drafts": 0}
    assert [getattr(v, "roles", None) for v in seen] == [
        *[frozenset({"reader"})] * 2,
        *[frozenset({"reader", "maker"})] * 2,
        *[None] * 2,
    ]


def test_the_windows_state_is_the_persons(access, hooks, panel_agents, monkeypatch):
    monkeypatch.setattr(platform, "has_database", lambda: True)
    monkeypatch.setattr(panel, "_working", lambda *a: [])

    @platform.state
    def state(viewer):
        shown = [{"title": "A draft"}] if platform.may(viewer, "maker") else []
        return {"summary": "Fine", "attention": shown}

    anna = platform.User("anna", "", (access.group("maker"),))
    assert [w.title for w in panel.agent_now(viewer=anna).waiting] == ["A draft"]
    assert panel.agent_now(viewer=platform.User("ben", "", ())).waiting == []


def _job(kind="post", **more):
    from tests.test_jobs import a_job

    return dataclasses.replace(a_job(state="needs_review", **more), kind=kind)


@pytest.fixture
def made(monkeypatch, hooks):
    """A job of the kind make_post starts waits for review, with one file."""
    job = _job()
    monkeypatch.setattr(jobs, "get", lambda job_id: job)
    monkeypatch.setattr(jobs, "typical", lambda kind: None)
    monkeypatch.setattr(jobs, "files", lambda found: ["draft.png"])
    return job


def test_job_status_keeps_the_result_from_who_does_not_start_such_jobs(access, made):
    calls = []

    @platform.job_result
    def result(job):
        calls.append(job)
        return {"text": "The draft"}

    client = _client()

    def status(headers):
        answer = client.post("/_app/tools/job_status", json={"job": str(made.id)}, headers=headers)
        assert answer.status_code == 200 and answer.json()["state"] == "needs_review"
        return answer.json()["result"]

    whole = {"files": ["draft.png"], "text": "The draft"}
    assert status(access.agent("reader")) is None and not calls
    assert status(access.agent("maker")) == whole
    assert status({"X-NexPatch-Caller": "app_3m8x2k9pqr"}) == whole
    access.set(agents="log")
    assert status(access.agent("reader")) == whole


def test_a_job_result_hook_that_knows_the_viewer_decides(access, made):
    @platform.job_result
    def result(job, viewer):
        return {"text": "The draft"} if platform.may(viewer, "maker") else {"note": "a draft"}

    client = _client()
    body = {"job": str(made.id)}
    seen = client.post("/_app/tools/job_status", json=body, headers=access.agent("reader"))
    assert seen.json()["result"] == {"note": "a draft"}  # never the files
    seen = client.post("/_app/tools/job_status", json=body, headers=access.agent("maker"))
    assert seen.json()["result"] == {"files": ["draft.png"], "text": "The draft"}


def test_a_kind_no_tool_names_needs_job_cancel(access):
    def sees(*mine):
        return roles.sees_result(CFG, "video", "agent:Iris", frozenset(mine))

    assert sees("maker") and not sees("reader")


def test_job_status_without_roles_is_as_before(made):
    client = _client(PLAIN)
    answer = client.post(
        "/_app/tools/job_status",
        json={"job": str(made.id)},
        headers={"X-NexPatch-Caller": "agent:Iris"},
    )
    assert answer.json()["result"] == {"files": ["draft.png"]}


# --- the kit's own person routes and buttons ------------------------------------------

WINDOW_V3 = ROLES_V3 | {
    "needs": ["database", "volume", "agents"],
    "agent": {"state": True, "role": "maker"},
}


def test_agent_role_in_app_toml():
    cfg = appconfig.parse(WINDOW_V3)
    assert cfg.agent.role == "maker"
    assert appconfig.parse(tomllib.loads(cli.app_toml(cfg))) == cfg
    assert cli.role_warnings(cfg) == []
    only = appconfig.parse(WINDOW_V3 | {"agent": {"role": "maker"}})
    assert only.agent == appconfig.AgentFace(role="maker")


def test_check_warns_when_nobody_may():
    cfg = appconfig.parse(WINDOW_V3 | {"agent": {"state": True}})
    (window,) = cli.role_warnings(cfg)
    assert "nobody gets it" in window
    without = copy.deepcopy(WINDOW_V3)
    without["role"][1]["tools"] = ["make_post"]
    (action,) = cli.role_warnings(appconfig.parse(without))
    assert "job_cancel" in action
    assert cli.role_warnings(appconfig.parse(AGENT_V3)) == []


def test_dismiss_needs_a_role_that_names_job_cancel(access, monkeypatch, logged):
    job, calls = _job(), []
    monkeypatch.setattr(queue, "get", lambda job_id: job)
    monkeypatch.setattr(queue, "dismiss", lambda job_id, by: calls.append(by))
    client = _client(WINDOW_V3)

    def dismiss(headers):
        url = f"/_kit/jobs/{job.id}/dismiss"
        return client.post(url, data={"job": "x"}, headers=headers, follow_redirects=False)

    assert dismiss({}).status_code == 401
    refused = dismiss(access.person("reader") | {"Accept": "text/html"})
    assert refused.status_code == 403 and "<h1>No access</h1>" in refused.text and not calls
    assert dismiss(access.person("maker")).status_code == 303
    access.set(people="log")
    assert dismiss(access.person()).status_code == 303 and len(calls) == 2
    assert [(d["decision"], d["tool"]) for d in _decisions(logged)] == [
        ("refused", "job_cancel"),
        ("would_refuse", "job_cancel"),
    ]


def test_the_job_page_shows_its_buttons_to_who_may(access, monkeypatch):
    from tests.test_jobs import a_job, page

    def html(state, groups):
        user = platform.User("anna", "anna@nexpatch.ai", tuple(groups))
        return page(monkeypatch, a_job(state=state), user=user, cancel_url="/cancel")

    maker = [access.group("maker")]
    assert "/dismiss" in html("failed", maker) and "/retry" in html("failed", maker)
    assert 'action="/cancel"' in html("running", maker)
    for state in ("failed", "running"):
        shown = html(state, [access.group("reader")])
        assert not any(
            part in shown
            for part in ("/dismiss", "/retry", 'action="/cancel"', "np-job-dismiss-hint")
        )
    access.set(people="log")
    assert "/dismiss" in html("failed", [])


WINDOW_GETS = (
    "/_kit/agent",
    "/_kit/agent/thread",
    "/_kit/agent/conversations",
    f"/_kit/agent/c/{UUID(int=1)}",
    f"/_kit/agent/m/{UUID(int=1)}",
    f"/_kit/agent/m/{UUID(int=1)}/events",
    "/_kit/agent/now",
)
WINDOW_POSTS = tuple(f"/_kit/agent/{name}" for name in ("send", "ask", "answer", "cancel"))


@pytest.mark.parametrize("declared", [True, False])
def test_the_window_routes_need_the_declared_role(access, panel_agents, declared):
    data = WINDOW_V3 if declared else WINDOW_V3 | {"agent": {"state": True}}
    client = _client(data)
    # Without [agent] role nobody gets the window, whatever roles they have.
    who = access.person("reader") if declared else access.person("approver")
    for path in WINDOW_GETS:
        assert client.get(path, headers=who).status_code == 403, path
        assert client.get(path).status_code == 401, path
    for path in WINDOW_POSTS:
        assert client.post(path, data={"text": "hi"}, headers=who).status_code == 403, path
    # A face is only a picture: for everybody signed in.
    assert client.get("/_kit/agent/face/iris", headers=who).status_code == 200


def test_every_window_route_is_covered():
    paths = {r.path for r in _client(WINDOW_V3).app.routes if r.path.startswith("/_kit/agent")}
    known = {p.replace(str(UUID(int=1)), "*") for p in (*WINDOW_GETS, *WINDOW_POSTS)}
    found = {re.sub(r"\{[^}]*\}", "*", p) for p in paths}
    assert found - known == {"/_kit/agent/face/*"}


def test_the_window_lets_the_role_and_log_mode_in(access, panel_agents, logged):
    client = _client(WINDOW_V3)
    # No database here: past the role check a route looks for one.
    with pytest.raises(platform.PlatformError, match="DATABASE_URL_FILE"):
        client.get("/_kit/agent/conversations", headers=access.person("maker"))
    assert not _decisions(logged)
    access.set(people="log")
    with pytest.raises(platform.PlatformError, match="DATABASE_URL_FILE"):
        client.get("/_kit/agent/conversations", headers=access.person())
    (line,) = _decisions(logged)
    assert (line["decision"], line["role"]) == ("would_refuse", "maker")


@pytest.mark.parametrize("data", [WINDOW_V3, WINDOW_V3 | {"agent": {"state": True}}])
def test_the_launcher_only_for_who_may_ask(access, panel_agents, tmp_path, monkeypatch, data):
    (tmp_path / "app.toml").write_text(cli.app_toml(appconfig.parse(data)))
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(tmp_path / "app.toml"))
    client = _client(data)

    def launcher(headers):
        # The error page of the app: 404 for a maker, 403 for a reader.
        page = client.post("/posts/7/approve", headers=headers | {"Accept": "text/html"})
        assert page.status_code == 403 and "<h1>No access</h1>" in page.text
        return "np-agent-launch" in page.text

    declared = appconfig.parse(data).agent.role == "maker"
    assert launcher(access.person("maker")) is declared
    assert not launcher(access.person("reader")) and not launcher(access.person())


def test_ask_buttons_only_for_who_may_ask(access, panel_agents, tmp_path, monkeypatch):
    (tmp_path / "app.toml").write_text(cli.app_toml(appconfig.parse(WINDOW_V3)))
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(tmp_path / "app.toml"))
    (tmp_path / "x.html").write_text(
        '{% from "nexpatch/agent.html" import ask_button, ask_form with context %}'
        '{{ ask_button("post:1", "Change it") }}{{ ask_form("post:1") }}'
    )
    monkeypatch.setattr(roles, "_config", appconfig.parse(WINDOW_V3))
    templates = design.templates(tmp_path)
    app = FastAPI()

    @app.get("/")
    def home(request: platform.Request):
        return pages.render(templates, request, "x.html")

    client = TestClient(app)
    assert client.get("/", headers=access.person("maker")).text.count("<form") == 2
    assert "<form" not in client.get("/", headers=access.person("reader")).text


# --- CI's pictures (app.yml, canary.yml) ------------------------------------------------

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"


def _script(workflow: str, start: str) -> str:
    """The Python between ``start`` and PY in a workflow, without its indent."""
    text = (WORKFLOWS / workflow).read_text()
    assert text.count(start) == 1
    return textwrap.dedent(text.split(start)[1].split("\n", 1)[1].split("          PY\n")[0])


@pytest.mark.parametrize("data", [ROLES_V3, PLAIN])
def test_the_pictures_get_every_role(tmp_path, monkeypatch, data):
    (tmp_path / "app.toml").write_text(cli.app_toml(appconfig.parse(data)))
    pictures = _script("app.yml", "python3 - > \"$work/pages.json\" <<'PY'")
    out = subprocess.run(  # noqa: S603 - our own workflow's script
        [sys.executable, "-c", pictures], cwd=tmp_path, capture_output=True, text=True, check=True
    )
    value = json.loads(out.stdout)["access"]
    canary = _script("canary.yml", "access=$(python3 - \"$APP/app.toml\" <<'PY'")
    out = subprocess.run(  # noqa: S603 - our own workflow's script
        [sys.executable, "-", str(tmp_path / "app.toml")],
        input=canary,
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.strip() == value
    if data is PLAIN:
        assert value == ""
        return
    monkeypatch.setenv("NEXPATCH_ACCESS", value)
    assert platform.roles_of(platform.User("pages", "", ("staff",))) == set(CFG.role_ids)
