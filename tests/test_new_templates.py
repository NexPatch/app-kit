"""`nexpatch-app new --template` from an app-template tree, tarball or release
(infra plan 036, D248)."""

import hashlib
import io
import shutil
import tarfile

import pytest

from nexpatch_app import cli
from nexpatch_app import config as appconfig


def _new(tmp_path, *args, name="offers"):
    target = tmp_path / name
    return cli.main(["new", name, "--owner", "fabian", "--into", str(target), *args]), target


def test_web_is_the_default(tmp_path):
    code, target = _new(tmp_path)
    assert code == 0
    cfg = appconfig.load(target / "app.toml")
    assert (cfg.contract, cfg.kind, cfg.template, cfg.needs) == (
        2,
        "container",
        "web",
        ("database",),
    )
    # dot- names, placeholders including @@TEMPLATE@@
    assert (target / ".github/workflows/app.yml").is_file()
    assert (target / "migrations/.gitkeep").is_file()
    assert 'about["template"] == "web"' in (target / "tests/test_main.py").read_text()
    assert "template `web`" in (target / "README.md").read_text()
    assert not (target / "app/jobs.py").exists()


def test_jobs_lays_its_files_over_web(tmp_path):
    code, target = _new(tmp_path, "--template", "jobs")
    assert code == 0
    cfg = appconfig.load(target / "app.toml")
    assert (cfg.template, cfg.needs) == ("jobs", ("database", "volume"))
    assert (target / "app/jobs.py").is_file() and (target / "app/main.py").is_file()
    assert (target / "Dockerfile").is_file()  # from base
    (target / "uv.lock").write_text("")
    assert cli.main(["check", str(target)]) == 0


def test_page_and_its_alias(tmp_path):
    for args, name in ((["--template", "page"], "one"), (["--kind", "static"], "two")):
        code, target = _new(tmp_path, *args, name=name)
        assert code == 0
        cfg = appconfig.load(target / "app.toml")
        assert (cfg.kind, cfg.template, cfg.contract) == ("static", "page", 2)
        assert not (target / "Dockerfile").exists()
        assert cli.main(["check", str(target)]) == 0


def test_kind_container_means_web(tmp_path):
    code, target = _new(tmp_path, "--kind", "container")
    assert code == 0 and appconfig.load(target / "app.toml").template == "web"
    code, target = _new(tmp_path, "--kind", "container", "--template", "jobs", name="two")
    assert code == 0 and appconfig.load(target / "app.toml").template == "jobs"


@pytest.mark.parametrize(
    "args, message",
    [
        (["--kind", "static", "--template", "web"], "disagree"),
        (["--kind", "container", "--template", "page"], "disagree"),
        (["--template", "jobs", "--briefing"], "--briefing"),
        (["--template", "page", "--briefing"], "--briefing"),
        (["--template", "page", "--frontend"], "--frontend is for"),
        (["--ref", "latest"], "--ref"),
    ],
)
def test_refused_combinations(tmp_path, capsys, args, message):
    code, target = _new(tmp_path, *args)
    assert code == 1
    assert message in capsys.readouterr().err
    assert not target.exists()


def test_frontend_overlay(tmp_path):
    for template in ("web", "jobs"):
        code, target = _new(tmp_path, "--template", template, "--frontend", name=template + "-x")
        assert code == 0
        assert f'"{template}-x-frontend"' in (target / "frontend/package.json").read_text()
        assert appconfig.load(target / "app.toml").template == template


def test_briefing_overlay_replaces_whole_files(tmp_path):
    code, target = _new(tmp_path, "--briefing", name="briefing-dev")
    assert code == 0
    assert "briefing.mount" in (target / "app/main.py").read_text()
    assert "COPY app.toml week.toml ./" in (target / "Dockerfile").read_text()
    assert appconfig.load(target / "app.toml").template == "web"


def test_layer_order_and_overlay_order(tmp_path, app_templates):
    """A later layer's file replaces an earlier one; overlays follow template.toml."""
    root = tmp_path / "tpl"
    shutil.copytree(app_templates, root)
    (root / "templates/jobs/README.md").write_text("jobs @@NAME@@\n")
    (root / "overlays/frontend/README.md").write_text("frontend\n")
    (root / "overlays/briefing/README.md").write_text("briefing\n")
    (root / "templates/web/app.toml").write_text("not = 'used'\n")
    manifest = cli.load_manifest(root)
    jobs = cli.new_config("x-y", "fabian", template="jobs", app_id="app_7kq2m9x4tc")
    files = cli.template_files(jobs, manifest)
    assert files["README.md"][0] == b"jobs x-y\n"
    assert files["app.toml"][0].startswith(b"# What this app is")
    web = cli.new_config("x-y", "fabian", template="web", app_id="app_7kq2m9x4tc")
    files = cli.template_files(web, manifest, ("briefing", "frontend"))
    assert files["README.md"][0] == b"briefing\n"  # [overlays.briefing] comes last
    assert files[".githooks/pre-push"][1]  # the executable bit comes along


def test_manifest_errors(tmp_path, app_templates):
    root = tmp_path / "tpl"
    shutil.copytree(app_templates, root)
    manifest = root / "template.toml"
    text = manifest.read_text()
    manifest.write_text(text.replace("format = 1", "format = 2"))
    with pytest.raises(appconfig.AppTomlError, match="format 2"):
        cli.load_manifest(root)
    manifest.write_text(text.replace('layers = ["templates/page"]', 'layers = ["../x"]'))
    with pytest.raises(appconfig.AppTomlError, match="not a folder"):
        cli.load_manifest(root)
    manifest.write_text(text.replace('kind = "static"', 'kind = "container"'))
    with pytest.raises(appconfig.AppTomlError, match="kind"):
        cli.load_manifest(root)
    with pytest.raises(appconfig.AppTomlError, match="not app-template"):
        cli.load_manifest(tmp_path)


def _tarball(app_templates, path, version="1.2.3"):
    with tarfile.open(path, "w:gz") as tar:
        tar.add(app_templates, arcname=f"app-template-{version}")
    return path


def test_source_tarball_and_env_order(tmp_path, app_templates, monkeypatch, capsys):
    tarball = _tarball(app_templates, tmp_path / "app-template-1.2.3.tar.gz")
    code, target = _new(tmp_path, "--source", str(tarball))
    assert code == 0
    assert "from " + str(tarball) in capsys.readouterr().out
    # The env beats /opt/nexpatch/app-template; --ref is then not used (and says so).
    monkeypatch.setenv("NEXPATCH_APP_TEMPLATES", str(tarball))
    monkeypatch.setattr(cli, "TEMPLATES_DIR", tmp_path / "nothing-here")
    code, target = _new(tmp_path, "--ref", "v9.9.9", name="two")
    assert code == 0
    assert "--ref v9.9.9 not used" in capsys.readouterr().err


def test_opt_folder_before_download(tmp_path, app_templates, monkeypatch, capsys):
    monkeypatch.delenv("NEXPATCH_APP_TEMPLATES")
    monkeypatch.setattr(cli, "TEMPLATES_DIR", app_templates)
    monkeypatch.setattr(cli, "_http_get", lambda *a, **k: pytest.fail("downloaded"))
    code, _ = _new(tmp_path)
    assert code == 0
    assert str(app_templates) in capsys.readouterr().out


def _github(monkeypatch, app_templates, tmp_path, tag="v1.2.3", sha=None):
    data = _tarball(app_templates, tmp_path / "t.tar.gz", tag[1:]).read_bytes()
    digest = sha or hashlib.sha256(data).hexdigest()
    asked = []

    def get(url, accept="*/*"):
        asked.append(url)
        if url == cli.RELEASES_API:
            return b'{"tag_name": "%s"}' % tag.encode()
        asset = f"https://github.com/NexPatch/app-template/releases/download/{tag}/app-template-{tag[1:]}.tar.gz"
        if url == asset:
            return data
        if url == asset + ".sha256":
            return f"{digest}  app-template-{tag[1:]}.tar.gz\n".encode()
        raise appconfig.AppTomlError(f"{url} answered 404")

    monkeypatch.delenv("NEXPATCH_APP_TEMPLATES")
    monkeypatch.setattr(cli, "TEMPLATES_DIR", tmp_path / "no-opt")
    monkeypatch.setattr(cli, "_http_get", get)
    return asked


def test_download_the_newest_release(tmp_path, app_templates, monkeypatch, capsys):
    asked = _github(monkeypatch, app_templates, tmp_path)
    code, target = _new(tmp_path)
    assert code == 0, capsys.readouterr().err
    assert asked[0] == cli.RELEASES_API
    assert asked[1].endswith("/releases/download/v1.2.3/app-template-1.2.3.tar.gz")
    assert "NexPatch/app-template v1.2.3" in capsys.readouterr().out
    assert appconfig.load(target / "app.toml").template == "web"


def test_download_a_given_ref(tmp_path, app_templates, monkeypatch):
    asked = _github(monkeypatch, app_templates, tmp_path, tag="v2.0.0")
    code, _ = _new(tmp_path, "--ref", "v2.0.0")
    assert code == 0
    assert cli.RELEASES_API not in asked


def test_download_refuses_a_wrong_sha256(tmp_path, app_templates, monkeypatch, capsys):
    _github(monkeypatch, app_templates, tmp_path, sha="0" * 64)
    code, target = _new(tmp_path)
    assert code == 1
    assert "sha256" in capsys.readouterr().err
    assert not target.exists()


def test_unpack_refuses_a_tarball_without_manifest(tmp_path):
    path = tmp_path / "x.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        info = tarfile.TarInfo("x/readme")
        info.size = 2
        tar.addfile(info, io.BytesIO(b"hi"))
    with pytest.raises(appconfig.AppTomlError, match="template.toml"):
        cli._unpack(path, tmp_path / "out")
