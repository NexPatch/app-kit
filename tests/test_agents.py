"""platform.run_agent, answer_agent and list_agents against a fake relay (infra#982)."""

import json

import httpx
import pytest

from nexpatch_app import platform
from nexpatch_app.testing import FakeAgents


def _relay(steps: list, seen: list):
    """A relay that answers each request with the next of ``steps``."""

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        status, body = steps.pop(0)
        return httpx.Response(status, json=body)

    return httpx.MockTransport(handler)


QUEUED = {"request": "r1.abc", "status": "queued", "conversation": "c1.abc"}


def _done(result: dict, status: str = "completed", error: str | None = None) -> dict:
    return {
        "request": "r1.abc",
        "status": status,
        "conversation": "c1.abc",
        "error": error,
        "result": result,
    }


@pytest.mark.anyio
async def test_run_agent_starts_and_polls(agents_env):
    seen: list[httpx.Request] = []
    steps = [
        (202, QUEUED),
        (200, {**QUEUED, "status": "running"}),
        (503, {"error": {"message": "restarting"}}),
        (200, _done({"run": "u1.abc", "output": " It is in the guide. ", "status": "completed"})),
    ]
    answer = await platform.run_agent(
        "Nora Docs",
        "Where?",
        user="anna@nexpatch.ai",
        idempotency_key="k1",
        poll=0,
        transport=_relay(steps, seen),
    )
    assert answer == platform.AgentAnswer(
        output="It is in the guide.", status="completed", conversation="c1.abc", run="u1.abc"
    )
    assert not answer.awaiting_answer
    start, *polls = seen
    assert str(start.url) == "http://relay:8080/agents/Nora%20Docs/run"
    assert start.headers["authorization"] == "Bearer relay-token"
    assert start.headers["idempotency-key"] == "k1"
    assert json.loads(start.content) == {"prompt": "Where?", "user": "anna@nexpatch.ai"}
    assert [str(p.url) for p in polls] == ["http://relay:8080/agents/requests/r1.abc"] * 3


@pytest.mark.anyio
async def test_run_agent_continues_a_conversation_with_questions(agents_env):
    seen: list[httpx.Request] = []
    question = {"tool_call_id": "t1", "question": "Which year?"}
    steps = [
        (202, QUEUED),
        (
            200,
            _done(
                {
                    "run": "u1.abc",
                    "output": "",
                    "status": "awaiting_answer",
                    "questions": [question],
                    "structured": {"a": 1},
                }
            ),
        ),
    ]
    answer = await platform.run_agent(
        "Nora", "Hi", conversation="c1.abc", poll=0, transport=_relay(steps, seen)
    )
    assert json.loads(seen[0].content) == {"prompt": "Hi", "conversation": "c1.abc"}
    assert answer.awaiting_answer
    assert answer.questions == [question]
    assert answer.structured == {"a": 1}


@pytest.mark.anyio
async def test_answer_agent(agents_env):
    seen: list[httpx.Request] = []
    steps = [(200, {"run": "u1.abc", "output": "2026.", "status": "completed"})]
    responses = {"t1": [{"selected": ["2026"]}]}
    answer = await platform.answer_agent(
        "u1.abc", responses, conversation="c1.abc", transport=_relay(steps, seen)
    )
    assert answer.output == "2026."
    assert answer.conversation == "c1.abc"
    (request,) = seen
    assert str(request.url) == "http://relay:8080/agents/runs/u1.abc/answers"
    assert json.loads(request.content) == {"responses": responses}


@pytest.mark.anyio
async def test_run_agent_refused(agents_env):
    steps = [(403, {"error": {"message": "the agent Frida is not granted to this app"}})]
    with pytest.raises(platform.AgentError, match="403: the agent Frida") as caught:
        await platform.run_agent("Frida", "x", transport=_relay(steps, []))
    assert caught.value.status == 403


@pytest.mark.anyio
async def test_run_agent_failed_run(agents_env):
    steps = [(202, QUEUED), (200, _done(None, status="failed", error="budget exhausted"))]
    with pytest.raises(platform.AgentError, match="failed: budget exhausted"):
        await platform.run_agent("Nora", "x", poll=0, transport=_relay(steps, []))


@pytest.mark.anyio
async def test_run_agent_times_out(agents_env):
    steps = [(202, QUEUED)] + [(200, {**QUEUED, "status": "running"})] * 50
    with pytest.raises(platform.AgentError, match="did not finish within 0 s"):
        await platform.run_agent("Nora", "x", timeout=0, poll=0, transport=_relay(steps, []))


@pytest.mark.anyio
async def test_run_agent_unexpected_answer(agents_env):
    with pytest.raises(platform.AgentError, match="unexpected shape"):
        await platform.run_agent("Nora", "x", transport=_relay([(202, ["no"])], []))


@pytest.mark.anyio
async def test_run_agent_unreachable(agents_env):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(platform.AgentError, match="could not be reached") as caught:
        await platform.run_agent("Nora", "x", transport=httpx.MockTransport(handler))
    assert caught.value.status == 0


@pytest.mark.anyio
async def test_run_agent_without_agents():
    with pytest.raises(platform.PlatformError, match="AGENTS_URL is not set"):
        await platform.run_agent("Nora", "x")


def test_check_environment_agents():
    with pytest.raises(platform.PlatformError, match="AGENTS_URL, AGENTS_API_KEY_FILE"):
        platform.check_environment(["agents"])


@pytest.mark.anyio
async def test_list_agents(agents_env):
    steps = [(200, {"agents": [{"name": "Nora"}, {"name": "Mira"}, {"x": 1}]})]
    seen: list[httpx.Request] = []
    assert await platform.list_agents(transport=_relay(steps, seen)) == ["Nora", "Mira"]
    assert str(seen[0].url) == "http://relay:8080/agents"


@pytest.mark.anyio
async def test_fake_agents(agents_env):
    agents = FakeAgents(
        {"Nora": lambda prompt: f"echo {prompt}", "Mira": lambda _: {"output": "x"}}
    )
    first = await platform.run_agent("Nora", "hi", user="anna", poll=0, transport=agents.transport)
    assert first.output == "echo hi"
    again = await platform.run_agent(
        "Nora", "more", conversation=first.conversation, poll=0, transport=agents.transport
    )
    assert again.conversation == first.conversation
    assert agents.prompts == [("Nora", "hi", "anna"), ("Nora", "more", None)]
    assert await platform.list_agents(transport=agents.transport) == ["Nora", "Mira"]
    with pytest.raises(platform.AgentError) as caught:
        await platform.run_agent("Frida", "x", transport=agents.transport)
    assert caught.value.status == 403
