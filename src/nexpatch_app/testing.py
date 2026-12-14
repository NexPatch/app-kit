"""pytest fixtures every app's tests use. In the app's ``tests/conftest.py``:

    pytest_plugins = ["nexpatch_app.testing"]

| Fixture | What |
|---|---|
| ``anyio_backend`` | async tests (``@pytest.mark.anyio``) run on asyncio |
| ``clean_environment`` (autouse) | tests start without any of apphost's variables |
| ``signed_in`` | the headers the gate adds for a signed-in person |
| ``database_url`` | ``TEST_DATABASE_URL`` as the app's database, or skip |
| ``model_env`` | a fake relay address and key for ``platform.llm_chat`` |

No test reaches a real host, model or database, except the database tests
when ``TEST_DATABASE_URL`` names a throwaway Postgres (CI starts one).
"""

from __future__ import annotations

import os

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
