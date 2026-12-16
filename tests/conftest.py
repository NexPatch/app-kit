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
