"""pytest fixtures every app's tests use. In the app's ``tests/conftest.py``:

    pytest_plugins = ["nexpatch_app.testing"]

| Fixture | What |
|---|---|
| ``anyio_backend`` | async tests (``@pytest.mark.anyio``) run on asyncio |
| ``clean_environment`` (autouse) | tests start without any of apphost's variables |
| ``signed_in`` | the headers the gate adds for a signed-in person |
| ``access`` | the app's roles (plan 059): ``access.person("approver")`` and ``access.agent("maker")`` are the headers of somebody with those roles, ``access.person()`` of somebody without; ``access.set(...)`` changes who has them |
| ``database_url`` | ``TEST_DATABASE_URL`` as the app's database, or skip |
| ``model_env`` | a fake relay address and key for ``platform.llm_chat`` |
| ``agents_env`` | a fake relay address and key for ``platform.run_agent`` |
| ``FakeAgents`` | a stand-in for the relay's agents: pass ``.transport`` to ``run_agent`` |
| ``panel_agents`` | ``NEXPATCH_AGENTS`` as apphost sets it: Iris (lead, a portrait) and Lina (initials) (plan 051) |
| ``agent_relay`` | the agent panel's questions answered by a ``FakeAgents`` (``agent_relay.agents["Iris"] = fn``) without waiting: ``agents_env`` and ``panel_agents`` included |
| ``render_view(view, result)`` | a view of the app (plan 049) with a tool's result: its document, its problems, a preview to open in a browser, and what it draws (with Node) |

No test reaches a real host, model or database, except the database tests
when ``TEST_DATABASE_URL`` names a throwaway Postgres (CI starts one).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest

from nexpatch_app import roles as _roles
from nexpatch_app import tools as _tools
from nexpatch_app.platform import NEED_VARIABLES

PLATFORM_VARIABLES = [var for names in NEED_VARIABLES.values() for var in names]
APP_VARIABLES = [
    "APP_NAME",
    "APP_BASE_URL",
    "APP_VERSION",
    "APP_REVISION",
    "PORT",
    "NEXPATCH_AGENTS",
    _roles.ACCESS_ENV,
]
# The agents an app's tests run with (plan 051): what apphost passes.
PANEL_AGENTS = [
    {
        "slug": "iris",
        "name": "Iris",
        "role": "Marketing director",
        "portrait": "/_brand/agents/iris.png",
        "lead": True,
    },
    {"slug": "lina", "name": "Lina", "role": "Copywriter", "portrait": None},
]


@pytest.fixture
def anyio_backend():
    """anyio's pytest plugin comes with FastAPI, so no other test package is needed."""
    return "asyncio"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for var in [*PLATFORM_VARIABLES, *APP_VARIABLES]:
        monkeypatch.delenv(var, raising=False)
    # The agent window's own job loop stays off in tests: a test runs the
    # kit's jobs itself (jobs.Worker().run_one(kit=True)). Its caches start empty.
    try:
        from nexpatch_app import panel
    except ImportError:  # an app without the web extra has no window
        return
    monkeypatch.setattr(panel, "KIT_LOOP", False)
    monkeypatch.setattr(panel, "_MIGRATED", [])
    monkeypatch.setattr(panel, "_PROFILES", {})
    monkeypatch.setattr(panel, "_AVATARS", {})


@pytest.fixture
def signed_in():
    return {
        "X-Auth-Request-User": "anna",
        "X-Auth-Request-Email": "anna@nexpatch.ai",
        "X-Auth-Request-Groups": "staff,founders",
    }


class AppAccess:
    """Who has the app's roles in a test (plan 059), as apphost passes it. At
    first every role of app.toml belongs to a group of its own, and people and
    agents are refused what they may not do::

        def test_only_approvers_approve(client, access):
            assert client.post("/posts/1/approve", headers=access.person()).status_code == 403
            assert client.post(
                "/posts/1/approve", headers=access.person("approver")
            ).status_code == 200
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch):
        self._monkeypatch = monkeypatch
        self.set()

    @staticmethod
    def group(role: str) -> str:
        """The group that has the role in the default access."""
        return f"role-{role}"

    def set(
        self,
        *,
        people: str = _roles.ENFORCE,
        agents: str = _roles.ENFORCE,
        groups: dict[str, list[str]] | None = None,
    ) -> None:
        """Set ``NEXPATCH_ACCESS``: the two modes (``enforce`` or ``log``) and,
        when the test is about real groups, ``{role: [group, ...]}``."""
        if groups is None:
            groups = {r: [self.group(r)] for r in _roles.declared().role_ids}
        for role in groups:
            _roles.known(role)
        entries = [
            {"role": role, "groups": names, "agents": [], "alone": False}
            for role, names in groups.items()
        ]
        value = {"people": people, "agents": agents, "access": entries}
        self._monkeypatch.setenv(_roles.ACCESS_ENV, json.dumps(value))

    def person(self, *roles: str, name: str = "anna") -> dict[str, str]:
        """The gate's headers for a signed-in person with these roles (none:
        signed in, without a role), in the default access."""
        for role in roles:
            _roles.known(role)
        return {
            "X-Auth-Request-User": name,
            "X-Auth-Request-Email": f"{name}@nexpatch.ai",
            "X-Auth-Request-Groups": ",".join(["staff", *(self.group(r) for r in roles)]),
        }

    def agent(self, *roles: str, name: str = "Iris") -> dict[str, str]:
        """The relay's headers for a tool call by an agent with these roles."""
        for role in roles:
            _roles.known(role)
        return {
            _tools.CALLER_HEADER: _roles.AGENT_PREFIX + name,
            _tools.ROLES_HEADER: ",".join(sorted(_roles.declared().expand_roles(roles))),
        }


@pytest.fixture
def access(monkeypatch):
    return AppAccess(monkeypatch)


@pytest.fixture
def database_url(tmp_path, monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    secret = tmp_path / "database_url"
    secret.write_text(url + "\n")
    monkeypatch.setenv("DATABASE_URL_FILE", str(secret))
    yield url
    # platform.connect keeps idle connections: none outlives the test.
    from nexpatch_app import platform

    platform.close_connections()


@pytest.fixture
def model_env(tmp_path, monkeypatch):
    key = tmp_path / "llm_key"
    key.write_text("relay-token\n")
    monkeypatch.setenv("LLM_BASE_URL", "http://relay:8080/v1/")
    monkeypatch.setenv("LLM_API_KEY_FILE", str(key))
    monkeypatch.setenv("LLM_MODEL", "nexpatch-chat")


@pytest.fixture
def agents_env(tmp_path, monkeypatch):
    key = tmp_path / "agents_key"
    key.write_text("relay-token\n")
    monkeypatch.setenv("AGENTS_URL", "http://relay:8080/agents/")
    monkeypatch.setenv("AGENTS_API_KEY_FILE", str(key))


class FakeAgents:
    """The relay's agent routes, in memory, for an app's tests:

        agents = FakeAgents({"Nora": lambda prompt: "It is in the guide."})
        answer = await platform.run_agent("Nora", "Where?", poll=0, transport=agents.transport)

    Each agent is a function from the prompt to its output (a string) or to a
    whole result (a dict with ``output``, ``structured``, ``questions``, and
    ``steps``: the step events its stream sends first). An agent not listed
    answers 403, as the relay does for one not granted. ``prompts`` records
    what each agent was asked, with the ``user`` sent. A run's events stream
    (``agent_events``, plan 057) unless ``events=False`` (404, as a relay
    before it); answers to questions asked back go to the first agent and
    are recorded in ``answers``.
    """

    def __init__(
        self,
        agents: dict[str, Callable[[str], Any]],
        *,
        events: bool = True,
        profiles: dict[str, dict] | None = None,
        avatars: dict[str, tuple[bytes, str]] | None = None,
    ):
        self.agents = agents
        # What GET /agents adds per agent (slug, avatar_color, has_avatar),
        # and the pictures GET /agents/<name>/avatar answers (plan 057).
        self.profiles = profiles or {}
        self.avatars = avatars or {}
        self.avatar_calls = 0
        self.prompts: list[tuple[str, str, str | None]] = []
        self.transport = httpx.MockTransport(self._handle)
        self._done: dict[str, dict] = {}
        self._steps: dict[str, list[dict]] = {}
        # False: a relay without the run's events (before plan 057): 404.
        self.events = events
        self.answers: list[tuple[str, dict]] = []

    def _stream(self, handle: str) -> httpx.Response:
        """A finished run's events, as the relay streams them (plan 057):
        status, the text in pieces, its steps (a result's ``steps``), done."""
        found = self._done.get(handle)
        if found is None or not self.events:
            return httpx.Response(404, json={"error": {"message": "no events"}})
        lines = [": still here", "", "event: status", 'data: {"status":"running"}', ""]
        number = 0
        for step in self._steps.get(handle, []):
            number += 1
            lines += [f"event: step\nid: {number}\ndata: {json.dumps(step)}", ""]
        output = str(found["result"].get("output") or "")
        for start in range(0, len(output), 8):
            number += 1
            piece = json.dumps({"delta": output[start : start + 8]})
            lines += [f"event: text\nid: {number}\ndata: {piece}", ""]
        done = {"status": found["status"], "error": None, "result": found["result"]}
        lines += [f"event: done\ndata: {json.dumps(done)}", ""]
        return httpx.Response(
            200,
            content=("\n".join(lines) + "\n").encode(),
            headers={"content-type": "text/event-stream"},
        )

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/agents").strip("/")
        if request.method == "GET" and path == "":
            listed = [{"name": n, **self.profiles.get(n, {})} for n in self.agents]
            return httpx.Response(200, json={"agents": listed})
        if request.method == "GET" and path.endswith("/avatar"):
            self.avatar_calls += 1
            name = httpx.URL("http://x/" + path.removesuffix("/avatar")).path[1:]
            found = self.avatars.get(name)
            if found is None:
                return httpx.Response(404, json={"error": {"message": "no picture"}})
            return httpx.Response(200, content=found[0], headers={"content-type": found[1]})
        if request.method == "GET" and path.startswith("requests/") and path.endswith("/events"):
            return self._stream(path.removeprefix("requests/").removesuffix("/events"))
        if request.method == "POST" and path.startswith("runs/") and path.endswith("/answers"):
            run = path.removeprefix("runs/").removesuffix("/answers")
            body = json.loads(request.content)
            self.answers.append((run, body.get("responses") or {}))
            name = next(iter(self.agents))
            answer = self.agents[name](json.dumps(body.get("responses")))
            result = answer if isinstance(answer, dict) else {"output": answer}
            return httpx.Response(200, json={"run": run, "status": "completed", **result})
        if request.method == "GET" and path.startswith("requests/"):
            found = self._done.get(path.removeprefix("requests/"))
            if found is None:
                return httpx.Response(404, json={"error": {"message": "not found"}})
            return httpx.Response(200, json=found)
        if request.method == "POST" and path.endswith("/run"):
            name = httpx.URL("http://x/" + path.removesuffix("/run")).path[1:]
            agent = self.agents.get(name)
            if agent is None:
                return httpx.Response(403, json={"error": {"message": "not granted"}})
            body = json.loads(request.content)
            self.prompts.append((name, body["prompt"], body.get("user")))
            answer = agent(body["prompt"])
            result = dict(answer) if isinstance(answer, dict) else {"output": answer}
            number = str(len(self.prompts))
            self._steps[f"request-{number}"] = list(result.pop("steps", []))
            conversation = body.get("conversation") or f"conversation-{number}"
            self._done[f"request-{number}"] = {
                "request": f"request-{number}",
                "status": "completed",
                "conversation": conversation,
                "error": None,
                "result": {"run": f"run-{number}", "status": "completed", **result},
            }
            return httpx.Response(
                202,
                json={
                    "request": f"request-{number}",
                    "status": "queued",
                    "conversation": conversation,
                },
            )
        return httpx.Response(404, json={"error": {"message": "not found"}})


@pytest.fixture
def panel_agents(monkeypatch):
    """``NEXPATCH_AGENTS`` with Iris (the lead) and Lina; returns the list."""
    monkeypatch.setenv("NEXPATCH_AGENTS", json.dumps(PANEL_AGENTS))
    return PANEL_AGENTS


@pytest.fixture
def agent_relay(agents_env, panel_agents, monkeypatch):
    """The agent panel's questions (the kit job ``agent_ask``) go to a
    ``FakeAgents`` that answers at once; set an agent's answer with
    ``agent_relay.agents["Iris"] = lambda prompt: "..."``; ``prompts``
    records what was asked."""
    from nexpatch_app import panel

    fake = FakeAgents({"Iris": lambda prompt: "I will look into it."})
    monkeypatch.setattr(panel, "TRANSPORT", fake.transport)
    monkeypatch.setattr(panel, "POLL_SECONDS", 0)
    return fake


def contrast_ratio(foreground: str, background: str) -> float:
    """The WCAG 2 contrast ratio of two ``#rrggbb`` colours (1.0 to 21.0).

    The style guide's rule 8 asks every text for 4.5:1. Apps and the kit use
    it in tests over the installation's tokens, never to pick colours (D213).
    """

    def luminance(value: str) -> float:
        channels = [int(value.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    light, dark = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


# German says "Sie" (code guidelines): these forms of "du" never appear.
_DU = re.compile(r"\b(du|dich|dir|dein|deine|deinen|deinem|deiner|deines)\b", re.IGNORECASE)


def assert_words_complete(words: dict[str, dict[str, str]]) -> None:
    """An app's ``WORDS`` are whole: ``de`` and ``en`` have the same keys, no
    word is empty, and German says "Sie" (plan 042, D286). Raises
    ``AssertionError`` naming what is wrong."""
    problems = []
    if not {"de", "en"} <= set(words):
        raise AssertionError(f"WORDS needs de and en, has {sorted(words)}")
    de, en = words["de"], words["en"]
    if set(de) != set(en):
        problems.append(
            f"only in de: {sorted(set(de) - set(en))}; only in en: {sorted(set(en) - set(de))}"
        )
    empty = sorted(
        f"{lang} {key}"
        for lang in ("de", "en")
        for key, text in words[lang].items()
        if not str(text).strip()
    )
    if empty:
        problems.append(f"empty words: {empty}")
    du = sorted(key for key, text in de.items() if _DU.search(str(text)))
    if du:
        problems.append(f'German words that say "du", not "Sie": {du}')
    if problems:
        raise AssertionError("; ".join(problems))


# --- views (plan 049, D349) ------------------------------------------------------

HARNESS = Path(__file__).resolve().parent / "view_harness.js"
# A stand-in for the chat, put before the view's script in ``preview``: it
# answers ui/initialize and sends the result, so a browser draws the view.
_PREVIEW_HOST = """<script>(function () {
var page = window, result = __RESULT__, theme = __THEME__;
var host = {postMessage: function (m) { setTimeout(function () { answer(m); }, 0); }};
Object.defineProperty(window, "parent", {value: host, configurable: true});
function deliver(m) { var e = new MessageEvent("message", {data: m});
  Object.defineProperty(e, "source", {value: host}); page.dispatchEvent(e); }
function answer(m) {
  if (m.method === "ui/initialize") deliver({jsonrpc: "2.0", id: m.id, result: {protocolVersion: "2026-01-26",
    hostContext: {theme: theme, locale: "en", displayMode: "inline"}}});
  else if (m.method === "ui/notifications/initialized")
    deliver({jsonrpc: "2.0", method: "ui/notifications/tool-result", params: result});
  else if (m.id !== undefined) deliver({jsonrpc: "2.0", id: m.id,
    error: {code: -32000, message: "the preview has no host for " + m.method}});
}
})();</script>"""


@dataclass
class RenderedView:
    """A view drawn with a tool's result (``render_view``).

    ``document``: what ``GET /_app/views/<name>`` answers; ``problems``: what
    breaks the view's rules (empty when fine); ``preview``: the document with
    a stand-in host that sends the result (write it to a file and open it);
    ``outline``: what the view drew, one line per element (``h2.np-h: Title``),
    ``calls``: the tools it called, ``links``: the links it asked to open,
    ``theme``: the theme it took, and ``errors``: script errors. Without Node
    (``node`` on PATH) only the first three are set and ``drawn`` is False.
    """

    document: str
    problems: list[str]
    preview: str
    drawn: bool = False
    outline: list[str] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    sizes: list[int] = field(default_factory=list)
    theme: str | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        """The outline as one text, to assert on."""
        return "\n".join(self.outline)


def tool_result(structured: dict | None = None, *, error: str | None = None) -> dict:
    """A tool's result as an MCP host passes it to a view (``CallToolResult``)."""
    if error is not None:
        return {"content": [{"type": "text", "text": error}], "isError": True}
    return {
        "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
        "structuredContent": structured,
        "isError": False,
    }


def render_view(
    view: str | Any,
    result: dict,
    *,
    config: Any = None,
    words: dict | None = None,
    theme: str = "dark",
    answers: dict[str, list[dict]] | None = None,
    actions: list[dict] | None = None,
    root: Path | None = None,
) -> RenderedView:
    """Render the app's view ``view`` (a name of ``[[views]]``, or a ``View``)
    with ``result``: the tool's structured output (a dict), or a whole
    ``tool_result(...)``. With Node, drive it like the chat does: ``answers``
    are the results of the tools the view calls, in order (``{"job_status":
    [{...}, {...}]}``, each a structured output or ``{"error": "..."}``), and
    ``actions`` are ``{"click": "<button text>"}`` and ``{"advance": n}`` (n
    timers, such as a job's polling). ``config`` defaults to app.toml, ``words``
    to none of the app's own."""
    from nexpatch_app import config as appconfig
    from nexpatch_app import views

    cfg = config or appconfig.load()
    found = view
    if isinstance(view, str):
        found = next((v for v in cfg.views if v.name == view), None)
        if found is None:
            raise AssertionError(f"no view {view!r} in [[views]] {list(cfg.view_names)}")
    document = views.render(cfg, found, words=words, root=root)
    whole = result if "isError" in result or "structuredContent" in result else tool_result(result)
    host = _PREVIEW_HOST.replace("__RESULT__", json.dumps(whole).replace("<", "\\u003c")).replace(
        "__THEME__", json.dumps(theme)
    )
    preview = document.replace(
        '<script type="application/json"', host + '<script type="application/json"', 1
    )
    rendered = RenderedView(document, views.document_problems(document), preview)
    node = shutil.which("node")
    if node is None:
        return rendered
    feed = {
        "document": document,
        "result": whole,
        "theme": theme,
        "answers": {
            name: [a if "error" in a else tool_result(a) for a in results]
            for name, results in (answers or {}).items()
        },
        "actions": actions or [],
    }
    done = subprocess.run(  # noqa: S603 - node on PATH, the kit's own harness
        [node, str(HARNESS)],
        input=json.dumps(feed),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    try:
        out = json.loads(done.stdout)
    except ValueError:
        raise AssertionError(f"the view harness failed: {done.stderr[-2000:]}") from None
    rendered.drawn = True
    rendered.outline = out.get("outline", [])
    rendered.calls = out.get("calls", [])
    rendered.links = out.get("links", [])
    rendered.sizes = out.get("sizes", [])
    rendered.theme = out.get("theme")
    rendered.errors = out.get("errors", [])
    return rendered
