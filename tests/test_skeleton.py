"""The app `nexpatch-app new` writes passes its own lint and tests with this
kit (app-template is that output and is checked against it)."""

import os
import shutil
import subprocess
import sys

import pytest

from nexpatch_app import cli


@pytest.fixture(scope="module")
def new_app(tmp_path_factory):
    target = tmp_path_factory.mktemp("apps") / "app-offers"
    assert cli.main(["new", "offers", "--owner", "fabian", "--into", str(target)]) == 0
    return target


@pytest.fixture(scope="module")
def new_briefing_app(tmp_path_factory):
    target = tmp_path_factory.mktemp("apps") / "app-briefing-dev"
    args = ["new", "briefing-dev", "--owner", "fabian", "--briefing", "--into", str(target)]
    assert cli.main(args) == 0
    return target


def _run(args, cwd):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("APP_", "LLM_", "DATABASE"))}
    env["PYTHONPATH"] = str(cwd)
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, check=False)  # noqa: S603


def test_new_app_passes_its_tests(new_app):
    result = _run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], new_app)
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
def test_new_app_is_lint_clean(new_app, new_briefing_app):
    ruff = shutil.which("ruff") or os.path.join(os.path.dirname(sys.executable), "ruff")
    for folder in (new_app, new_briefing_app):
        for args in (["check", "."], ["format", "--check", "."]):
            result = _run([ruff, *args], folder)
            assert result.returncode == 0, folder.name + result.stdout + result.stderr


def test_no_job_is_named_like_the_image_check_run():
    """The check run "image" holds the digest (D208); a job of the same name in
    an app's workflows would post a second check "image" on the commit."""
    for path in (cli.SKELETON / "container" / "dot-github" / "workflows").glob("*.yml"):
        text = path.read_text()
        assert "\n  image:" not in text, path.name
