"""Views (infra plan 049, D349): the documents at /_app/views/<name>, the
kit's five layouts driven like the chat drives them (Node, the kit's
view_harness.js speaking AgenticOS's MCP Apps host protocol), an app's own
template, and what `check` and `check --live` say about views."""

import shutil

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexpatch_app import cli, platform, telemetry, testing, viewcheck, views
from nexpatch_app import config as appconfig
from tests.test_config import AGENT_V3

NODE = shutil.which("node") is not None
needs_node = pytest.mark.skipif(not NODE, reason="node is not on PATH: the views are not driven")

VIEWS_V3 = AGENT_V3 | {
    "views": [
        {"name": "job", "layout": "job"},
        {"name": "posts", "layout": "table"},
        {"name": "post", "layout": "media"},
        {"name": "offer", "layout": "card"},
        {"name": "state", "layout": "state"},
    ]
}
CFG = appconfig.parse(VIEWS_V3)
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
JOB = "00000000-0000-0000-0000-000000000042"


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(platform, "metrics", telemetry.Metrics())
    monkeypatch.setattr(telemetry, "READY_CACHE_SECONDS", 0.0)
    (tmp_path / "agent.md").write_text("Short.\n---\nLong.")
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(tmp_path / "app.toml"))
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "en")
    monkeypatch.setenv("APP_BASE_URL", "https://angebote.apps.nexpatch.ai/")


def _app(data=VIEWS_V3) -> FastAPI:
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(data), log_json=False)
    return app


SAMPLES = {
    "offer": {"title": "Offer 7", "state": "needs_review", "customer": "Lindenhof", "total": 1200},
    "posts": {"rows": [{"title": "A", "n": 1}, {"title": "B", "n": 2}]},
    "post": {"title": "Door 18", "media": {"src": PNG, "alt": "A door"}, "text": "Hello"},
    "state": {"summary": "Waiting for you: 1", "counts": {"waiting": 1}, "attention": []},
    "job": {"job": JOB, "state": "done", "href": f"/jobs/{JOB}"},
}


# --- the documents -----------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_each_view_is_one_self_contained_document(name):
    document = views.render(CFG, next(v for v in CFG.views if v.name == name))
    assert viewcheck.document_problems(document) == []
    assert document.count("<style data-np-tokens>") == 1
    assert len(document.encode()) < 64 * 1024
    assert f'"view": "{name}"' in document


def test_the_config_holds_words_and_no_closing_tags(monkeypatch):
    monkeypatch.setenv("NEXPATCH_LANGUAGE", "de")
    cfg = appconfig.parse(VIEWS_V3 | {"title": "</script><b>x"})
    document = views.render(cfg, cfg.views[0])
    assert "In \\u003c/script>\\u003cb>x öffnen" not in document  # words hold {app}, not the title
    assert '"title": "\\u003c/script>\\u003cb>x"' in document
    assert '"view_open": "In {app} öffnen"' in document
    assert '"base_url": "https://angebote.apps.nexpatch.ai"' in document


def test_no_base_url_without_an_address(monkeypatch):
    monkeypatch.setenv("APP_BASE_URL", "javascript:alert(1)")
    assert views.base_url() == ""
    monkeypatch.delenv("APP_BASE_URL")
    assert '"base_url": ""' in views.render(CFG, CFG.views[0])


def test_the_rules_of_a_document():
    good = views.render(CFG, CFG.views[0])
    assert viewcheck.document_problems(good.replace("<style data-np-tokens>", "<style>")) == [
        "0 <style data-np-tokens> elements, not exactly one"
    ]
    remote = good.replace(
        "</head>", '<link rel="stylesheet" href="https://cdn.example/x.css"></head>'
    )
    assert "loads from elsewhere: <link href='https://cdn.example/x.css'>" in (
        viewcheck.document_problems(remote)
    )
    imported = good.replace("</head>", "<style>@import 'x.css';</style></head>")
    assert viewcheck.document_problems(imported) == [
        "loads from elsewhere: a stylesheet imports or a url() names a file"
    ]
    assert "bytes, at most" in viewcheck.document_problems(good + "x" * 600_000)[0]


# --- the routes ------------------------------------------------------------------------


def test_the_view_routes():
    client = TestClient(_app())
    assert client.get("/_app/views").json() == {
        "views": [
            {"name": "job", "layout": "job"},
            {"name": "posts", "layout": "table"},
            {"name": "post", "layout": "media"},
            {"name": "offer", "layout": "card"},
            {"name": "state", "layout": "state"},
        ]
    }
    answer = client.get("/_app/views/post")
    assert answer.status_code == 200
    # AgenticOS shows only exactly this type (the relay passes it on).
    assert answer.headers["content-type"] == "text/html;profile=mcp-app"
    assert answer.headers["content-security-policy"].startswith("default-src 'none'")
    assert viewcheck.document_problems(answer.text) == []
    assert client.get("/_app/views/nope").status_code == 404


def test_no_view_routes_without_views():
    data = AGENT_V3 | {"views": [], "provides": []}
    client = TestClient(_app(data))
    assert client.get("/_app/views").status_code == 404


def test_the_state_tool_draws_the_state_view():
    tools = {t["name"]: t for t in TestClient(_app()).get("/_app/tools").json()["tools"]}
    assert tools["state"]["view"] == "state"
    assert tools["job_status"]["view"] == "job"


def _custom_app(tmp_path, body: str):
    (tmp_path / "app" / "views").mkdir(parents=True, exist_ok=True)
    (tmp_path / "app" / "views" / "post.html").write_text(body)
    return appconfig.parse(
        VIEWS_V3
        | {
            "views": [
                {"name": "job", "layout": "job"},
                {"name": "post", "template": "app/views/post.html"},
            ],
            "provides": [
                {"name": "list_posts", "description": "P", "effect": "read", "view": "post"}
            ],
        }
    )


CUSTOM = """{% extends "nexpatch/views/base.html" %}
{% block draw %}<script>
window.NPView = {draw: function (data, kit) {
  var box = kit.el("section", "np-card");
  box.appendChild(kit.el("h2", "np-h", "Custom: " + data.title));
  return box;
}};
</script>{% endblock %}
"""


def test_an_apps_own_view(tmp_path):
    cfg = _custom_app(tmp_path, CUSTOM)
    document = views.render(cfg, cfg.views[1], root=tmp_path)
    assert viewcheck.document_problems(document) == []
    assert document.index("window.NPView") < document.index("var PROTOCOL")


def test_an_own_view_that_breaks_the_rules_is_refused(tmp_path, monkeypatch):
    cfg = _custom_app(
        tmp_path,
        CUSTOM.replace("<script>", '<script src="https://cdn.example/x.js"></script><script>', 1),
    )
    monkeypatch.setenv("NEXPATCH_APP_TOML", str(tmp_path / "app.toml"))
    app = FastAPI()
    platform.setup(app, config=cfg, log_json=False)
    answer = TestClient(app).get("/_app/views/post")
    assert answer.status_code == 500 and "breaks the contract" in answer.json()["error"]


def test_template_problems():
    assert viewcheck.template_problems(CUSTOM) == []
    assert "does not extend" in viewcheck.template_problems("<p>hi</p>")[0]
    assert viewcheck.template_problems(CUSTOM + '<img src="https://x/y.png">') == [
        "loads from elsewhere: <img src='https://x/y.png'>"
    ]


# --- driven like the chat drives them -----------------------------------------------


@needs_node
@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_each_layout_draws_a_sample(name, theme):
    drawn = testing.render_view(name, SAMPLES[name], config=CFG, theme=theme)
    assert drawn.problems == [] and drawn.errors == []
    assert drawn.drawn and drawn.theme == theme
    assert drawn.sizes, "the view tells the chat its height"
    assert "button.np-button: Open in Angebote" in drawn.text


@needs_node
def test_card_media_and_state():
    card = testing.render_view("offer", SAMPLES["offer"], config=CFG)
    assert "h2.np-h: Offer 7" in card.text
    assert "span.np-badge [state=needs_review]: Needs you" in card.text
    assert "dt: Customer" in card.text and "dd: Lindenhof" in card.text
    post = testing.render_view("post", SAMPLES["post"], config=CFG)
    assert "img [src=data:image/png;base64,… alt=A door]" in post.text
    assert "p.np-text: Hello" in post.text
    state = testing.render_view(
        "state",
        {
            "summary": "Waiting for you: 1",
            "counts": {"waiting": 1},
            "attention": [{"title": "Door 18", "why": "waits for review", "href": "/posts/42"}],
        },
        config=CFG,
        actions=[{"click": "Open"}],
    )
    assert "p.np-summary: Waiting for you: 1" in state.text
    assert "li: Waiting: 1" in state.text
    assert state.links == ["https://angebote.apps.nexpatch.ai/posts/42"]


@needs_node
def test_a_job_is_followed_until_it_ends():
    started = {"job": JOB, "state": "queued", "href": f"/posts/{JOB}"}
    running = {
        "job": JOB,
        "kind": "post",
        "title": "Post",
        "state": "running",
        "step": "render",
        "steps": [{"name": "write", "state": "done"}, {"name": "render", "state": "running"}],
        "typical": [40, 80],
        "result": None,
        "href": f"/posts/{JOB}",
        "updated": "2026-12-18T09:00:00Z",
    }
    done = running | {
        "state": "needs_review",
        "step": None,
        "steps": [{"name": "write", "state": "done"}, {"name": "render", "state": "done"}],
        "result": {"files": ["post.png"], "media": PNG, "text": "Door 18", "check": "The date"},
    }
    drawn = testing.render_view(
        "job",
        started,
        config=CFG,
        answers={"job_status": [running, done]},
        actions=[{"advance": 1}],
    )
    assert drawn.errors == []
    assert drawn.calls == [{"name": "job_status", "arguments": {"job": JOB}}]
    assert "p: Now: render." in drawn.text
    assert "p.np-muted: This usually takes 40–80 seconds." in drawn.text
    assert "button.np-button: Cancel job" in drawn.text
    drawn = testing.render_view(
        "job",
        started,
        config=CFG,
        answers={"job_status": [running, done]},
        actions=[{"advance": 2}, {"advance": 3}, {"click": "Open in Angebote"}],
    )
    assert [c["name"] for c in drawn.calls] == ["job_status", "job_status"]
    assert "span.np-badge [state=needs_review]: Needs you" in drawn.text
    assert "p.np-text: Door 18" in drawn.text
    assert "strong: Check before you approve" in drawn.text
    assert "Cancel job" not in drawn.text, "a finished job is not polled or cancelled"
    assert drawn.links == [f"https://angebote.apps.nexpatch.ai/posts/{JOB}"]


@needs_node
def test_cancel_and_a_refused_call():
    started = {"job": JOB, "state": "running", "href": f"/posts/{JOB}"}
    drawn = testing.render_view(
        "job",
        started,
        config=CFG,
        answers={"job_cancel": [{"error": "needs a person's approval"}]},
        actions=[{"click": "Cancel job"}],
    )
    assert drawn.calls[0] == {"name": "job_cancel", "arguments": {"job": JOB}}
    assert "p.np-error: needs a person's approval" in drawn.text


@needs_node
def test_a_failed_tool_and_text_only_results():
    failed = testing.render_view("offer", testing.tool_result(error="no such offer"), config=CFG)
    assert "p.np-error: The app could not answer: no such offer" in failed.text
    text = testing.render_view(
        "offer", {"content": [{"type": "text", "text": "Just text"}], "isError": False}, config=CFG
    )
    assert "p.np-text: Just text" in text.text


@needs_node
def test_data_is_text_never_markup():
    evil = "<img src=x onerror=alert(1)>"
    drawn = testing.render_view(
        "posts",
        {"rows": [{"title": evil, "href": "//evil.example/x"}, {"title": "ok", "href": "/p/1"}]},
        config=CFG,
        actions=[{"click": "Title"}],
    )
    assert drawn.errors == []
    assert f"td: {evil}" in drawn.text
    assert "img" not in "\n".join(
        line for line in drawn.outline if not line.strip().startswith("td")
    )
    media = testing.render_view(
        "post", {"title": "x", "media": {"src": "https://evil.example/x.png"}}, config=CFG
    )
    assert "img" not in media.text


@needs_node
def test_rows_open_in_the_app_only_on_its_own_address():
    drawn = testing.render_view(
        "posts",
        {"rows": [{"title": "a", "href": "//evil.example/x"}]},
        config=CFG,
        actions=[{"click": "Open in Angebote"}],
    )
    assert drawn.links == ["https://angebote.apps.nexpatch.ai/"]


@needs_node
def test_an_apps_own_view_is_driven(tmp_path):
    cfg = _custom_app(tmp_path, CUSTOM)
    drawn = testing.render_view("post", {"title": "Door"}, config=cfg, root=tmp_path)
    assert drawn.errors == [] and "h2.np-h: Custom: Door" in drawn.text


def test_render_view_without_node(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    drawn = testing.render_view("offer", SAMPLES["offer"], config=CFG)
    assert drawn.problems == [] and not drawn.drawn
    assert drawn.preview.index("the preview has no host") < drawn.preview.index("var PROTOCOL")
    with pytest.raises(AssertionError, match="no view"):
        testing.render_view("nope", {}, config=CFG)


# --- check and check --live ------------------------------------------------------------


def test_check_refuses_an_own_view_that_loads_from_elsewhere(tmp_path):
    cfg = _custom_app(tmp_path, CUSTOM + '<link rel="stylesheet" href="https://x/y.css">')
    (tmp_path / "agent.md").write_text("Short.")
    (tmp_path / "Dockerfile").write_text("COPY agent.md ./\n")
    problems, _ = cli.check_agent(tmp_path, cfg)
    assert problems == [
        "views post: app/views/post.html loads from elsewhere: <link href='https://x/y.css'>"
    ]


def _serve(monkeypatch, app):
    client = TestClient(app, raise_server_exceptions=False)

    def request(method, url, body=None, headers=None):
        response = client.request(
            method, url.removeprefix("http://app.test:8000"), content=body, headers=headers
        )
        return response.status_code, response.headers.get("content-type", ""), response.content

    monkeypatch.setattr(cli, "_live_get", lambda url: request("GET", url))
    monkeypatch.setattr(
        cli, "_live_post", lambda url, body, headers=None: request("POST", url, body, headers)
    )


def _with_tools():
    from pydantic import BaseModel

    class Brief(BaseModel):
        topic: str

    class PostsIn(BaseModel):
        limit: int = 5

    class PostsOut(BaseModel):
        posts: list[str]

    platform.job_tool("make_post", "Start a post from a brief", Brief)

    @platform.tool("list_posts", "Posts")
    def list_posts(data: PostsIn) -> PostsOut:
        return PostsOut(posts=[])

    @platform.tool("send_post", "Send a post")
    def send_post(data: PostsIn) -> PostsOut:
        return PostsOut(posts=[])

    platform.state(lambda: {"summary": "Nothing waits."})
    platform.metrics.jobs()


def test_check_live_checks_each_view(monkeypatch):
    _with_tools()
    _serve(monkeypatch, _app())
    assert cli.check_live("http://app.test:8000", CFG) == []
    other = appconfig.parse(
        VIEWS_V3
        | {"views": VIEWS_V3["views"][:2] + [{"name": "extra", "layout": "card"}]}
        | {"provides": [p for p in VIEWS_V3["provides"] if p.get("view") != "posts"]}
    )
    problems = "\n".join(cli.check_live("http://app.test:8000", other))
    assert (
        "/_app/views: views ['job', 'posts', 'post', 'offer', 'state'], app.toml has ['job', 'posts', 'extra']"
        in problems
    )
    assert "/_app/views/extra: answered 404, not 200" in problems
