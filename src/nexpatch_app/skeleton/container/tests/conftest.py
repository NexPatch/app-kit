"""Shared fixtures: the kit's (``nexpatch_app.testing``: signed_in,
database_url, model_env, a clean environment) and the app's client."""

import pytest
from fastapi.testclient import TestClient

from app.main import app

pytest_plugins = ["nexpatch_app.testing"]


@pytest.fixture
def client():
    """The app without start-up (no migrations): for routes that need no database."""
    return TestClient(app)
