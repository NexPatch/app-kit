"""The apps `nexpatch-app new` writes from the fixture template tree (the
layout of NexPatch/app-template) pass their own lint and tests with this kit."""

import os
import shutil
import subprocess
import sys

import pytest

from nexpatch_app import cli
from tests.conftest import FIXTURE_TEMPLATES


@pytest.fixture(scope="module")
def new_app(tmp_path_factory):
    target = tmp_path_factory.mktemp("apps") / "app-offers"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("NEXPATCH_APP_TEMPLATES", str(FIXTURE_TEMPLATES))
        assert cli.main(["new", "offers", "--owner", "fabian", "--into", str(target)]) == 0
    return target


@pytest.fixture(scope="module")
def new_jobs_app(tmp_path_factory):
    target = tmp_path_factory.mktemp("apps") / "app-studio"
    args = ["new", "studio", "--owner", "fabian", "--template", "jobs", "--into", str(target)]
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("NEXPATCH_APP_TEMPLATES", str(FIXTURE_TEMPLATES))
        assert cli.main(args) == 0
    return target


@pytest.fixture(scope="module")
def new_briefing_app(tmp_path_factory):
    target = tmp_path_factory.mktemp("apps") / "app-briefing-dev"
    args = ["new", "briefing-dev", "--owner", "fabian", "--briefing", "--into", str(target)]
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("NEXPATCH_APP_TEMPLATES", str(FIXTURE_TEMPLATES))
        assert cli.main(args) == 0
    return target


def _run(args, cwd):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("APP_", "LLM_", "DATABASE"))}
    env["PYTHONPATH"] = str(cwd)
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, check=False)  # noqa: S603


def test_new_app_passes_its_tests(new_app):
    result = _run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], new_app)
    assert result.returncode == 0, result.stdout + result.stderr


def test_new_jobs_app_passes_its_tests(new_jobs_app):
    """The jobs template's hooks: platform.metrics.jobs() and the check "jobs"."""
    result = _run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], new_jobs_app)
    assert result.returncode == 0, result.stdout + result.stderr


def test_new_briefing_app_passes_its_tests(new_briefing_app):
    """A briefing app (infra plan 031) from ``new --briefing``."""
    result = _run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], new_briefing_app
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(
    shutil.which("ruff") is None
    and not os.path.exists(os.path.join(os.path.dirname(sys.executable), "ruff")),
    reason="ruff is not installed",
)
def test_new_app_is_lint_clean(new_app, new_jobs_app, new_briefing_app):
    ruff = shutil.which("ruff") or os.path.join(os.path.dirname(sys.executable), "ruff")
    for folder in (new_app, new_jobs_app, new_briefing_app):
        for args in (["check", "."], ["format", "--check", "."]):
            result = _run([ruff, *args], folder)
            assert result.returncode == 0, folder.name + result.stdout + result.stderr


def test_no_job_is_named_like_the_image_check_run():
    """The check run "image" holds the digest (D208); a job of the same name in
    an app's workflows would post a second check "image" on the commit."""
    for path in (FIXTURE_TEMPLATES / "base" / "dot-github" / "workflows").glob("*.yml"):
        text = path.read_text()
        assert "\n  image:" not in text, path.name
