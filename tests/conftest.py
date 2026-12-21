from pathlib import Path

import pytest

pytest_plugins = ["nexpatch_app.testing"]

# A small tree in app-template's layout (template.toml format 1): `new` in the
# tests builds apps from it and never downloads.
FIXTURE_TEMPLATES = Path(__file__).resolve().parent / "fixtures" / "app-template"


@pytest.fixture(autouse=True)
def app_templates(monkeypatch):
    monkeypatch.setenv("NEXPATCH_APP_TEMPLATES", str(FIXTURE_TEMPLATES))
    return FIXTURE_TEMPLATES


@pytest.fixture(autouse=True)
def no_app_checks():
    """Checks added with platform.add_check stay within their test."""
    from nexpatch_app import telemetry

    saved = dict(telemetry._checks)
    yield
    telemetry._checks.clear()
    telemetry._checks.update(saved)


@pytest.fixture(autouse=True)
def no_app_tools():
    """Tools and data handlers registered in a test stay within it."""
    from nexpatch_app import tools

    saved, saved_data = dict(tools._tools), dict(tools._data)
    yield
    tools._tools.clear()
    tools._tools.update(saved)
    tools._data.clear()
    tools._data.update(saved_data)


@pytest.fixture(autouse=True)
def no_app_roles(monkeypatch):
    """The app.toml platform.setup remembers for the roles stays within its test."""
    from nexpatch_app import roles

    monkeypatch.setattr(roles, "_config", None)


@pytest.fixture(autouse=True)
def no_nav_children():
    """Side bar children registered in a test stay within it (plan 045)."""
    from nexpatch_app import frame

    saved, saved_ids = dict(frame._CHILDREN), dict(frame._LIST_IDS)
    yield
    frame._CHILDREN.clear()
    frame._CHILDREN.update(saved)
    frame._LIST_IDS.clear()
    frame._LIST_IDS.update(saved_ids)
