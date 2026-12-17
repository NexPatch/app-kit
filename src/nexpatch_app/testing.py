"""pytest fixtures every app's tests use. In the app's ``tests/conftest.py``:

    pytest_plugins = ["nexpatch_app.testing"]

| Fixture | What |
|---|---|
| ``anyio_backend`` | async tests (``@pytest.mark.anyio``) run on asyncio |
| ``clean_environment`` (autouse) | tests start without any of apphost's variables |
| ``signed_in`` | the headers the gate adds for a signed-in person |
| ``database_url`` | ``TEST_DATABASE_URL`` as the app's database, or skip |
| ``model_env`` | a fake relay address and key for ``platform.llm_chat`` |
| ``agents_env`` | a fake relay address and key for ``platform.run_agent`` |
| ``FakeAgents`` | a stand-in for the relay's agents: pass ``.transport`` to ``run_agent`` |

No test reaches a real host, model or database, except the database tests
when ``TEST_DATABASE_URL`` names a throwaway Postgres (CI starts one).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from nexpatch_app.platform import NEED_VARIABLES

PLATFORM_VARIABLES = [var for names in NEED_VARIABLES.values() for var in names]
APP_VARIABLES = ["APP_NAME", "APP_BASE_URL", "APP_VERSION", "APP_REVISION", "PORT"]


@pytest.fixture
def anyio_backend():
    """anyio's pytest plugin comes with FastAPI, so no other test package is needed."""
    return "asyncio"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for var in [*PLATFORM_VARIABLES, *APP_VARIABLES]:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def signed_in():
    return {
        "X-Auth-Request-User": "anna",
        "X-Auth-Request-Email": "anna@nexpatch.ai",
        "X-Auth-Request-Groups": "staff,founders",
    }


@pytest.fixture
def database_url(tmp_path, monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    secret = tmp_path / "database_url"
    secret.write_text(url + "\n")
    monkeypatch.setenv("DATABASE_URL_FILE", str(secret))
    return url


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
    whole result (a dict with ``output``, ``structured``, ``questions``). An
    agent not listed answers 403, as the relay does for one not granted.
    ``prompts`` records what each agent was asked, with the ``user`` sent.
    """

    def __init__(self, agents: dict[str, Callable[[str], Any]]):
        self.agents = agents
        self.prompts: list[tuple[str, str, str | None]] = []
        self.transport = httpx.MockTransport(self._handle)
        self._done: dict[str, dict] = {}

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/agents").strip("/")
        if request.method == "GET" and path == "":
            return httpx.Response(200, json={"agents": [{"name": n} for n in self.agents]})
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
            result = answer if isinstance(answer, dict) else {"output": answer}
            number = str(len(self.prompts))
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
