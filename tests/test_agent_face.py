"""The agent's face (infra plan 049, D345-D351): [agent], [[views]] and the
tools' effect, job and view in app.toml; /_app/agent, /_app/state and the
kit's reserved tools; job tools; and what `nexpatch-app check` and
`check --live` say about them."""

import datetime as dt
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from nexpatch_app import agent, cli, jobs, platform, telemetry
from nexpatch_app import config as appconfig
from nexpatch_app.jobs import Job, Kind, Step
from tests.test_config import AGENT_V3, CONTAINER_V3

CFG = appconfig.parse(AGENT_V3)
GUIDE = "Studio makes posts.\nCall `brand` first.\n---\n## Procedures\nLong text."


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(platform, "metrics", telemetry.Metrics())
    monkeypatch.setattr(telemetry, "READY_CACHE_SECONDS", 0.0)
    monkeypatch.setattr(agent, "_registry", {})
    saved = dict(jobs.kinds())
    jobs.register({"post": Kind("Post", (Step("write", run=lambda job, folder: None),))})
    (tmp_path / "agent.md").write_text(GUIDE)
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(tmp_path / "app.toml"))
    yield
    jobs.register(saved)


class Brief(BaseModel):
    topic: str


class PostsIn(BaseModel):
    limit: int = 5


class PostsOut(BaseModel):
    posts: list[str]


def _register_tools():
    platform.job_tool("make_post", "Start a post from a brief", Brief)

    @platform.tool("list_posts", "Posts")
    def list_posts(data: PostsIn) -> PostsOut:
        return PostsOut(posts=["a", "b"][: data.limit])

    @platform.tool("send_post", "Send a post")
    def send_post(data: PostsIn) -> PostsOut:
        return PostsOut(posts=[])


def _app(data=AGENT_V3) -> FastAPI:
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(data), log_json=False)
    return app


def _job(state="running", **more) -> Job:
    values = dict(
        id=uuid.UUID("00000000-0000-0000-0000-000000000042"),
        kind="post",
        state=state,
        input={"topic": "x"},
        steps=[{"name": "write", "state": "running" if state == "running" else "done"}],
        log="",
        created_by="anna@nexpatch.ai",
        created_at=dt.datetime(2026, 12, 18, 8, 10, tzinfo=dt.UTC),
        started_at=None,
        finished_at=None,
        beat_at=None,
        error=None,
    )
    return Job(**(values | more))


# --- app.toml -----------------------------------------------------------------------


def test_the_agent_face_in_app_toml():
    assert CFG.agent == appconfig.AgentFace(state=True, guide="agent.md")
    assert CFG.view_names == ("job", "posts")
    assert CFG.provided("make_post") == appconfig.Provided(
        "make_post", "Start a post from a brief", "change", "post", "job"
    )
    assert CFG.jobs_offered and CFG.has_agent_face
    assert not appconfig.parse(CONTAINER_V3).has_agent_face


def test_the_labels_grow_only_with_an_agent_face():
    labels = CFG.labels()
    assert labels["ai.nexpatch.app.agent"] == "state,guide"
    assert labels["ai.nexpatch.app.views"] == "job,posts"
    assert labels["ai.nexpatch.app.provides"] == "make_post,list_posts,send_post"
    assert CFG.build_args()["APP_VIEWS"] == "job,posts"
    plain = appconfig.parse(CONTAINER_V3)
    assert "ai.nexpatch.app.agent" not in plain.labels()
    assert set(plain.build_args()) == {"APP_" + k.upper() for k in appconfig.LABEL_KEYS_V3}
    only_views = appconfig.parse(
        AGENT_V3 | {"agent": {"guide": "agent.md"}, "provides": [], "views": []}
    )
    assert only_views.labels()["ai.nexpatch.app.agent"] == "guide"
    assert only_views.labels()["ai.nexpatch.app.views"] == ""


def test_app_toml_round_trips_the_agent_face():
    again = appconfig.parse(__import__("tomllib").loads(cli.app_toml(CFG)))
    assert again == CFG


@pytest.mark.parametrize(
    "text, short, long",
    [
        ("Short.\n---\nLong.", "Short.", "Long."),
        ("Only short.", "Only short.", ""),
        ("A\n---  \nB", "A", "B"),
        ("A\n --- \nB", "A\n --- \nB", ""),
        ("A\n----\nB", "A\n----\nB", ""),
        ("A\r\n---\r\nB\n---\nC", "A", "B\n---\nC"),
    ],
)
def test_split_guide(text, short, long):
    assert appconfig.split_guide(text) == (short, long)


def test_guide_limits():
    assert appconfig.guide_problems("Fine.\n---\nlong") == []
    assert "empty" in appconfig.guide_problems("---\nonly long")[0]
    assert "2000" in appconfig.guide_problems("x" * 2001)[0]
    assert "50000" in appconfig.guide_problems("s\n---\n" + "x" * 50001)[0]


# --- /_app/agent, /_app/state and the reserved tools -----------------------------


def test_agent_describes_the_face():
    client = TestClient(_app())
    assert client.get("/_app/agent").json() == {
        "contract": 3,
        "app": CFG.id,
        "instructions": "Studio makes posts.\nCall `brand` first.",
        "guide": True,
        "state": True,
        "views": ["job", "posts"],
    }


def test_an_app_without_a_face_still_answers_agent(tmp_path):
    client = TestClient(_app(CONTAINER_V3))
    body = client.get("/_app/agent").json()
    assert (body["instructions"], body["guide"], body["state"], body["views"]) == (
        "",
        False,
        False,
        [],
    )
    assert client.get("/_app/state").status_code == 404
    assert [t["name"] for t in client.get("/_app/tools").json()["tools"]] == []


def test_a_missing_guide_gives_no_instructions(tmp_path):
    (tmp_path / "agent.md").unlink()
    body = TestClient(_app()).get("/_app/agent").json()
    assert (body["instructions"], body["guide"]) == ("", False)


def test_the_listing_carries_effect_view_and_the_kits_tools():
    _register_tools()
    listing = TestClient(_app()).get("/_app/tools").json()
    tools = {t["name"]: t for t in listing["tools"]}
    assert list(tools) == [
        "make_post",
        "list_posts",
        "send_post",
        "state",
        "guide",
        "job_status",
        "job_cancel",
    ]
    assert (tools["make_post"]["effect"], tools["make_post"]["view"]) == ("change", "job")
    assert (tools["list_posts"]["effect"], tools["list_posts"]["view"]) == ("read", "posts")
    assert tools["send_post"]["effect"] == "outside" and "view" not in tools["send_post"]
    assert "reserved" not in tools["make_post"]
    assert tools["state"] | {"input_schema": None, "output_schema": None} == {
        "name": "state",
        "description": tools["state"]["description"],
        "input_schema": None,
        "output_schema": None,
        "effect": "read",
        "reserved": True,
    }
    assert tools["job_status"]["visibility"] == ["app"]
    assert tools["job_status"]["view"] == "job"
    assert tools["job_cancel"]["effect"] == "change"
    assert tools["state"]["output_schema"]["type"] == "object"
    assert tools["make_post"]["output_schema"]["required"] == ["job", "state", "href"]


def test_state_from_the_apps_function():
    @platform.state
    def now_state():
        return {
            "summary": "2 drafts wait",
            "attention": [{"title": "Advent door 18", "why": "waits", "href": "/posts/42"}],
            "counts": {"waiting": 2},
        }

    client = TestClient(_app())
    body = client.get("/_app/state").json()
    assert body["summary"] == "2 drafts wait"
    assert body["attention"][0]["href"] == "/posts/42"
    assert body["counts"] == {"waiting": 2}
    assert body["updated"]
    tool = client.post("/_app/tools/state", json={}).json()
    assert tool["summary"] == "2 drafts wait"


@pytest.mark.parametrize(
    "bad",
    [
        {"summary": "two\nlines"},
        {"summary": "x" * 201},
        {"summary": "ok", "attention": [{"title": "t", "href": "https://elsewhere"}]},
        {"summary": "ok", "counts": {f"c{i}": i for i in range(11)}},
        {"summary": "ok", "counts": {"Bad-Key": 1}},
        {"summary": "ok", "counts": {"n": -1}},
        {"summary": "ok", "secret": "no"},
        {"summary": "ok", "attention": [{"title": "t", "kind": "later"}]},
    ],
)
def test_a_state_beyond_the_limits_is_refused(bad):
    platform.state(lambda: bad)
    client = TestClient(_app(), raise_server_exceptions=False)
    assert client.get("/_app/state").status_code == 500
    assert client.post("/_app/tools/state", json={}).status_code == 500


def test_state_without_a_function_in_a_web_app():
    web = AGENT_V3 | {
        "template": "web",
        "provides": [],
        "views": [],
        "needs": ["database"],
    }
    client = TestClient(_app(web), raise_server_exceptions=False)
    assert client.get("/_app/state").status_code == 501
    assert client.post("/_app/tools/state", json={}).status_code == 501


def test_a_jobs_apps_default_state(monkeypatch):
    jobs_needing = [_job("needs_review"), _job("failed", failure="job_cut_off")]
    monkeypatch.setattr(
        jobs.queue,
        "attention",
        lambda hours, limit: ({"needs_review": 1, "running": 2, "failed": 1}, jobs_needing),
    )
    platform.job_page("/posts/{id}")
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    body = TestClient(_app()).get("/_app/state").json()
    assert body["summary"] == "Waiting for you: 1 · Running: 2 · Failed in the last 24 hours: 1"
    assert body["counts"] == {"waiting": 1, "running": 2, "queued": 0, "failed": 1}
    first, second = body["attention"]
    assert first["title"].startswith("Post, ")
    assert first["why"] == "waits for review"
    assert first["href"] == "/posts/00000000-0000-0000-0000-000000000042"
    assert second["why"] == "failed"
    assert (first["kind"], second["kind"]) == ("needs", "failed")


def test_nothing_waits(monkeypatch):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    found = agent.summarise_jobs({}, [])
    assert found.summary == "Nichts wartet und nichts läuft."
    assert found.attention == []


def test_the_guide_tool_returns_the_long_part():
    client = TestClient(_app())
    assert client.post("/_app/tools/guide", json={}).json() == {
        "guide": "## Procedures\nLong text."
    }
    assert client.post("/_app/tools/guide", json={"x": 1}).status_code == 400


def test_no_guide_tool_without_a_long_part(tmp_path):
    (tmp_path / "agent.md").write_text("Only short.")
    client = TestClient(_app())
    names = [t["name"] for t in client.get("/_app/tools").json()["tools"]]
    assert "guide" not in names
    assert client.post("/_app/tools/guide", json={}).status_code == 404


def test_the_kit_keeps_its_tool_names():
    with pytest.raises(ValueError, match="kit's own"):

        @platform.tool("state", "Mine")
        def mine(data: PostsIn) -> PostsOut: ...

    with pytest.raises(ValueError, match="kit's own"):
        platform.job_tool("job_status", "Mine", Brief)
    with pytest.raises(TypeError, match="Pydantic"):
        platform.job_tool("make_more", "Mine", dict)


def test_job_page_needs_an_id():
    with pytest.raises(ValueError, match="{id}"):
        platform.job_page("/posts")
    with pytest.raises(ValueError):
        platform.job_page("posts/{id}")


# --- jobs started by a tool ------------------------------------------------------------


def test_a_job_tool_queues_the_job_and_answers_at_once(monkeypatch):
    created = []

    def create(kind, data, created_by):
        created.append((kind, data, created_by))
        return uuid.UUID("00000000-0000-0000-0000-000000000007")

    monkeypatch.setattr(jobs, "create", create)
    _register_tools()
    client = TestClient(_app())
    answer = client.post(
        "/_app/tools/make_post",
        json={"topic": "Advent"},
        headers={"X-NexPatch-Caller": "agent:agenticos"},
    )
    assert answer.status_code == 200
    assert answer.json() == {
        "job": "00000000-0000-0000-0000-000000000007",
        "state": "queued",
        "href": "/jobs/00000000-0000-0000-0000-000000000007",
    }
    assert created == [("post", {"topic": "Advent"}, "agent:agenticos")]
    client.post(
        "/_app/tools/make_post",
        json={"topic": "B"},
        headers={"X-NexPatch-Caller": "app_x", "X-Forwarded-Email": "anna@nexpatch.ai"},
    )
    assert created[-1][2] == "anna@nexpatch.ai"
    assert client.post("/_app/tools/make_post", json={}).status_code == 400


def test_a_job_tool_with_prepare(monkeypatch):
    seen = []
    monkeypatch.setattr(jobs, "create", lambda k, d, c: seen.append(d) or uuid.uuid4())

    async def prepare(data: Brief, call: platform.ToolCall) -> dict:
        return {"brief": data.topic.upper(), "from": call.caller}

    platform.job_tool("make_post", "Start a post", Brief, prepare=prepare)
    TestClient(_app()).post(
        "/_app/tools/make_post", json={"topic": "a"}, headers={"X-NexPatch-Caller": "agent:x"}
    )
    assert seen == [{"brief": "A", "from": "agent:x"}]


def test_a_job_tool_needs_its_kind(monkeypatch):
    monkeypatch.setattr(jobs, "create", lambda *a: uuid.uuid4())
    platform.job_tool("list_posts", "Not a job in app.toml", Brief)
    client = TestClient(_app(), raise_server_exceptions=False)
    answer = client.post("/_app/tools/list_posts", json={"topic": "a"})
    assert answer.status_code == 500 and "names no job" in answer.json()["error"]
    jobs.register({})
    platform.job_tool("make_post", "Start", Brief)
    answer = client.post("/_app/tools/make_post", json={"topic": "a"})
    assert answer.status_code == 500 and "not registered" in answer.json()["error"]


def test_job_status_follows_a_job(monkeypatch):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    current = {"job": _job("running")}
    monkeypatch.setattr(jobs, "get", lambda job_id: current["job"])
    monkeypatch.setattr(jobs, "typical", lambda kind: (40.0, 80.0))
    monkeypatch.setattr(jobs, "files", lambda job: ["post.png"])
    platform.job_page("/posts/{id}")
    client = TestClient(_app())
    job_id = "00000000-0000-0000-0000-000000000042"
    body = client.post("/_app/tools/job_status", json={"job": job_id}).json()
    assert body | {"updated": None} == {
        "job": job_id,
        "kind": "post",
        "title": "Post",
        "state": "running",
        "step": "write",
        "steps": [{"name": "write", "state": "running"}],
        "typical": [40.0, 80.0],
        "result": None,
        "href": f"/posts/{job_id}",
        "updated": None,
    }

    @platform.job_result
    def result(job):
        return {"text": "Hello"}

    current["job"] = _job("needs_review")
    body = client.post("/_app/tools/job_status", json={"job": job_id}).json()
    assert body["result"] == {"files": ["post.png"], "text": "Hello"}
    assert body["step"] is None
    current["job"] = _job("failed", failure="job_cut_off")
    body = client.post("/_app/tools/job_status", json={"job": job_id}).json()
    assert body["result"] == {"failure": "The app restarted while it ran. Start it again."}
    current["job"] = None
    assert client.post("/_app/tools/job_status", json={"job": job_id}).status_code == 404
    assert client.post("/_app/tools/job_status", json={"job": "nope"}).status_code == 400


def test_job_cancel(monkeypatch):
    job_id = "00000000-0000-0000-0000-000000000042"
    found = {"job": _job("running"), "cancel": "stopping"}
    monkeypatch.setattr(jobs, "get", lambda i: found["job"])
    monkeypatch.setattr(jobs, "cancel", lambda i: found["cancel"])
    client = TestClient(_app())
    assert client.post("/_app/tools/job_cancel", json={"job": job_id}).json() == {
        "job": job_id,
        "state": "stopping",
    }
    found["cancel"] = None
    assert client.post("/_app/tools/job_cancel", json={"job": job_id}).status_code == 409
    found["job"] = None
    assert client.post("/_app/tools/job_cancel", json={"job": job_id}).status_code == 404


def test_job_status_names_the_job_view_only_when_there_is_one():
    """The relay lets a page call job_status only when that tool's view is the
    page's own; a view a tool names must exist (apphost#87)."""
    data = AGENT_V3 | {
        "provides": [
            {"name": "make_post", "description": "Start", "effect": "change", "job": "post"}
        ],
        "views": [{"name": "posts", "layout": "table"}],
    }
    tools = {t["name"]: t for t in TestClient(_app(data)).get("/_app/tools").json()["tools"]}
    assert "view" not in tools["job_status"] and "visibility" not in tools["job_status"]
    assert (tools["job_cancel"]["effect"], tools["job_status"]["effect"]) == ("change", "read")


@pytest.mark.parametrize(
    "agent_table, long_part",
    [
        ({"state": True, "guide": "agent.md"}, True),
        ({"state": True, "guide": "agent.md"}, False),
        ({"guide": "agent.md"}, True),
        ({"state": True}, True),
    ],
)
def test_agent_labels_and_reserved_tools_agree(tmp_path, agent_table, long_part):
    """What apphost's deploy check holds (apphost#87): `app` is the image's id;
    `guide` is true exactly when the tool `guide` is listed; `instructions`
    only when the label `agent` names guide; `state` listed exactly when the
    label names state; job_status and job_cancel together; every reserved
    tool with reserved and its effect; each view a tool names declared."""
    (tmp_path / "agent.md").write_text("Short." + ("\n---\nLong." if long_part else ""))
    data = AGENT_V3 | {"agent": agent_table}
    cfg = appconfig.parse(data)
    client = TestClient(_app(data))
    face = client.get("/_app/agent").json()
    tools = {t["name"]: t for t in client.get("/_app/tools").json()["tools"]}
    label = cfg.labels()["ai.nexpatch.app.agent"].split(",")
    assert face["app"] == cfg.labels()["ai.nexpatch.app.id"]
    assert face["guide"] == ("guide" in tools)
    assert bool(face["instructions"]) <= ("guide" in label)
    assert ("state" in tools) == ("state" in label)
    assert ("job_status" in tools) == ("job_cancel" in tools)
    effects = {"state": "read", "guide": "read", "job_status": "read", "job_cancel": "change"}
    for name, tool in tools.items():
        if name in effects:
            assert tool["reserved"] is True and tool["effect"] == effects[name]
        if "view" in tool:
            assert tool["view"] in cfg.view_names
    assert set(cfg.labels()["ai.nexpatch.app.provides"].split(",")).isdisjoint(effects)


def test_no_job_tools_without_a_job(monkeypatch):
    data = AGENT_V3 | {
        "provides": [{"name": "list_posts", "description": "Posts", "effect": "read"}]
    }
    client = TestClient(_app(data))
    names = [t["name"] for t in client.get("/_app/tools").json()["tools"]]
    assert "job_status" not in names
    assert client.post("/_app/tools/job_status", json={"job": str(uuid.uuid4())}).status_code == 404


# --- nexpatch-app check ------------------------------------------------------------


def _write_app(folder, cfg=CFG, dockerfile_extra="COPY agent.md ./\n"):
    (folder / "app.toml").write_text(cli.app_toml(cfg))
    for name in cli.CONTAINER_FILES:
        (folder / name).write_text("")
    (folder / "Dockerfile").write_text(
        "RUN python -m nexpatch_app.config --check\n" + dockerfile_extra + "\n".join(cfg.labels())
    )
    (folder / "pyproject.toml").write_text(
        '[project]\ndependencies = ["nexpatch-app[web] @ https://x/y.whl"]\n'
    )
    (folder / "app").mkdir(exist_ok=True)
    (folder / "app" / "main.py").write_text("")
    return folder


def test_check_an_app_with_a_face(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "today", lambda: dt.date(2026, 12, 18))
    folder = _write_app(tmp_path)
    assert cli.main(["check", str(folder)]) == 0, capsys.readouterr().err
    out = capsys.readouterr().out
    assert "agent ['state', 'guide'], views ['job', 'posts']" in out


def test_check_finds_the_guides_problems(tmp_path):
    folder = _write_app(tmp_path, dockerfile_extra="")
    problems, _ = cli.check_agent(folder, CFG)
    assert problems == ["Dockerfile does not copy agent.md into the image"]
    (folder / "agent.md").write_text("x" * 2001)
    problems, _ = cli.check_agent(folder, CFG)
    assert "2001 characters" in problems[0]
    (folder / "agent.md").unlink()
    problems, _ = cli.check_agent(folder, CFG)
    assert problems == ["agent.guide: agent.md is missing"]


def test_check_dockerignore_and_guide_in_app(tmp_path):
    folder = _write_app(tmp_path)
    (folder / ".dockerignore").write_text("*\n!app\n")
    problems, _ = cli.check_agent(folder, CFG)
    assert problems == [".dockerignore keeps agent.md out of the image build (add !agent.md)"]
    inside = appconfig.parse(AGENT_V3 | {"agent": {"state": True, "guide": "app/agent.md"}})
    (folder / "app" / "agent.md").write_text("Short.")
    assert cli.check_agent(folder, inside) == ([], [])


def test_check_custom_view_templates(tmp_path):
    cfg = appconfig.parse(
        AGENT_V3
        | {
            "views": [
                {"name": "job", "template": "app/views/post.html"},
                {"name": "posts", "layout": "table"},
            ]
        }
    )
    folder = _write_app(tmp_path, cfg)
    problems, _ = cli.check_agent(folder, cfg)
    assert problems == ["views job: app/views/post.html is missing"]


def test_check_warns_on_a_tool_without_effect(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "today", lambda: dt.date(2026, 12, 18))
    cfg = appconfig.parse(
        AGENT_V3
        | {
            "provides": [
                {"name": "list_posts", "description": "Posts"},
                {"name": "read_post", "description": "A post", "effect": "read"},
            ],
            "views": [],
        }
    )
    folder = _write_app(tmp_path, cfg)
    assert cli.main(["check", str(folder)]) == 0, capsys.readouterr().err
    out = capsys.readouterr().out
    assert "list_posts has no effect" in out
    assert "read_post has no effect" not in out


def test_check_without_a_face_has_no_agent_warnings(tmp_path):
    cfg = appconfig.parse(CONTAINER_V3)
    assert cli.check_agent(tmp_path, cfg) == ([], [])


# --- check --live -----------------------------------------------------------------


def _serve(monkeypatch, app: FastAPI) -> list[tuple[str, str]]:
    client = TestClient(app, raise_server_exceptions=False)
    calls = []

    def request(method, url, body=None, headers=None):
        path = url.removeprefix("http://app.test:8000")
        calls.append((method, path))
        response = client.request(method, path, content=body, headers=headers)
        return response.status_code, response.headers.get("content-type", ""), response.content

    monkeypatch.setattr(cli, "_live_get", lambda url: request("GET", url))
    monkeypatch.setattr(
        cli, "_live_post", lambda url, body, headers=None: request("POST", url, body, headers)
    )
    return calls


def test_check_live_passes_an_app_with_a_face(monkeypatch):
    _register_tools()
    platform.state(lambda: {"summary": "Nothing waits."})
    platform.metrics.jobs()
    calls = _serve(monkeypatch, _app())
    assert cli.check_live("http://app.test:8000", CFG) == []
    for call in (
        ("GET", "/_app/agent"),
        ("GET", "/_app/state"),
        ("POST", "/_app/tools/state"),
        ("POST", "/_app/tools/guide"),
    ):
        assert call in calls
    # without app.toml: what well-known and /_app/agent say
    assert cli.check_live("http://app.test:8000") == []


def test_check_live_finds_a_face_that_differs(monkeypatch):
    _register_tools()
    platform.state(lambda: {"summary": "two\nlines"})
    platform.metrics.jobs()
    _serve(monkeypatch, _app())
    other = appconfig.parse(
        AGENT_V3
        | {
            "provides": [
                {"name": "make_post", "description": "d", "effect": "read", "job": "post"},
                {"name": "list_posts", "description": "Posts", "effect": "read", "view": "posts"},
                {"name": "send_post", "description": "Send", "effect": "outside"},
            ],
            "views": [{"name": "posts", "layout": "table"}],
        }
    )
    problems = "\n".join(cli.check_live("http://app.test:8000", other))
    assert "tool make_post: effect 'change', app.toml says 'read'" in problems
    assert "tool make_post: view 'job', app.toml says ''" in problems
    assert "/_app/agent: views ['job', 'posts'], app.toml has ['posts']" in problems
    # the kit refuses such a state itself: 500, and the log says why
    assert "/_app/state: answered 500, not 200" in problems


def test_check_live_a_kit_without_the_face(monkeypatch):
    """An app on a kit from before plan 049 answers 404 at /_app/agent."""
    app = _app(CONTAINER_V3)
    platform.data_export(lambda email: [])
    platform.data_delete(lambda email: 0)

    @platform.tool("list_offers", "Open offers")
    def offers(data: PostsIn) -> PostsOut:
        return PostsOut(posts=[])

    app.router.routes = [r for r in app.router.routes if getattr(r, "path", "") != "/_app/agent"]
    _serve(monkeypatch, app)
    assert cli.check_live("http://app.test:8000", appconfig.parse(CONTAINER_V3)) == []


def test_state_problems():
    assert (
        cli.state_problems({"summary": "ok", "attention": [], "counts": {}, "updated": "x"}) == []
    )
    assert cli.state_problems([]) == ["not a JSON object"]
    found = cli.state_problems(
        {
            "summary": "",
            "attention": [{"title": "t", "href": "//x"}, {}],
            "counts": {"a": True},
            "more": 1,
        }
    )
    assert found == [
        "unknown keys ['more']",
        "summary is not one line of text",
        "attention 't': href is not a path of the app",
        "an attention item has no title",
        "counts holds something that is not a whole number",
        "updated is missing",
    ]


# --- app-kit#145: adding to the state ------------------------------------------------


def test_extra_items_join_a_jobs_apps_default_state(monkeypatch):
    monkeypatch.setattr(
        jobs.queue,
        "attention",
        lambda hours, limit: (
            {"needs_review": 1, "failed": 1},
            [_job("needs_review"), _job("failed", failure="job_cut_off")],
        ),
    )
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")

    @platform.state_extra
    def out_of_date():
        return {
            "attention": [
                {"title": "Otto reel", "why": "Otto changed", "href": "/library/7"},
                {"title": "Old cut", "why": "render failed", "href": "/jobs/9", "kind": "failed"},
            ],
            "counts": {"out_of_date": 1},
            "summary": "Out of date: 1",
        }

    body = TestClient(_app()).get("/_app/state").json()
    assert [(a["why"], a["kind"]) for a in body["attention"]] == [
        ("waits for review", "needs"),
        ("Otto changed", "needs"),
        ("failed", "failed"),
        ("render failed", "failed"),
    ]
    assert body["counts"]["out_of_date"] == 1 and body["counts"]["waiting"] == 1
    assert body["summary"].endswith(" · Out of date: 1")


def test_extra_joins_the_apps_own_state_and_replaces_nothing_waits(monkeypatch):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    platform.state(lambda: {"summary": "Nothing waits and nothing runs.", "counts": {"n": 1}})

    @platform.state_extra
    async def more():
        return [{"title": "Otto reel", "why": "Otto changed", "href": "/library/7"}]

    body = TestClient(_app()).post("/_app/tools/state", json={}).json()
    assert body["summary"] == "Nothing waits and nothing runs."  # a list adds no phrase
    assert body["attention"][0]["title"] == "Otto reel"
    assert body["counts"] == {"n": 1}

    platform.state_extra(lambda: {"summary": "Out of date: 1", "counts": {"n": 2}})
    body = TestClient(_app()).get("/_app/state").json()
    assert body["summary"] == "Out of date: 1"
    assert body["counts"] == {"n": 3}


def test_extra_is_cut_at_the_limit_failed_last():
    platform.state(
        lambda: {"summary": "Many", "attention": [{"title": f"r{i}"} for i in range(15)]}
    )
    platform.state_extra(
        lambda: (
            [{"title": f"f{i}", "kind": "failed"} for i in range(3)]
            + [{"title": f"n{i}"} for i in range(10)]
        )
    )
    body = TestClient(_app()).get("/_app/state").json()
    titles = [a["title"] for a in body["attention"]]
    assert len(titles) == 20
    assert titles[:15] == [f"r{i}" for i in range(15)] and titles[15:] == [
        f"n{i}" for i in range(5)
    ]


def test_a_broken_extra_is_refused_like_a_broken_state():
    platform.state(lambda: {"summary": "ok"})
    platform.state_extra(lambda: {"summary": "two\nlines"})
    client = TestClient(_app(), raise_server_exceptions=False)
    assert client.get("/_app/state").status_code == 500
