"""`nexpatch-app new --template` from an app-template tree, tarball or release
(infra plan 036, D248)."""

import hashlib
import io
import shutil
import tarfile
from pathlib import Path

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
        3,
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
        assert (cfg.kind, cfg.template, cfg.contract) == ("static", "page", 3)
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


def _copy_templates(tmp_path, app_templates, contract_line):
    """The fixture tree with another ``contract`` line in template.toml."""
    tree = tmp_path / "tree"
    shutil.copytree(app_templates, tree)
    manifest = tree / "template.toml"
    text = manifest.read_text().replace("contract = 3\n", contract_line)
    manifest.write_text(text)
    return tree


def test_contract_3_app_toml(tmp_path, monkeypatch):
    """template.toml says contract 3: tier internal, review_by in 180 days, empty [data]."""
    import datetime as dt

    monkeypatch.setattr(cli, "today", lambda: dt.date(2026, 12, 16))
    code, target = _new(tmp_path)
    assert code == 0
    cfg = appconfig.load(target / "app.toml")
    assert (cfg.contract, cfg.tier, cfg.review_by) == (3, "internal", "2027-06-14")
    assert cfg.data == appconfig.DataRules(False, (), ())
    assert cfg.provides == ()
    text = (target / "app.toml").read_text()
    assert '# name = "list_customers"' in text and "\n[[provides]]" not in text
    assert text.index("# [[provides]]") < text.index("\n[data]")
    labels = cfg.labels()
    assert labels["ai.nexpatch.app.review_by"] == "2027-06-14"
    dockerfile = (target / "Dockerfile").read_text()
    assert all(label in dockerfile for label in labels)


def test_contract_3_page_has_no_provides(tmp_path):
    code, target = _new(tmp_path, "--template", "page")
    assert code == 0
    text = (target / "app.toml").read_text()
    assert "provides" not in text and "[data]" in text
    assert appconfig.load(target / "app.toml").contract == 3


def test_a_template_without_contract_gets_contract_2(tmp_path, monkeypatch, app_templates):
    """app-template 1.0.x names no contract: new writes contract 2 as before."""
    tree = _copy_templates(tmp_path, app_templates, "")
    monkeypatch.setenv("NEXPATCH_APP_TEMPLATES", str(tree))
    code, target = _new(tmp_path)
    assert code == 0
    cfg = appconfig.load(target / "app.toml")
    assert (cfg.contract, cfg.tier, cfg.data) == (2, "", None)
    text = (target / "app.toml").read_text()
    assert "review_by" not in text and "[data]" not in text


@pytest.mark.parametrize("line", ["contract = 1\n", "contract = 4\n", 'contract = "3"\n'])
def test_a_template_with_another_contract_is_refused(tmp_path, monkeypatch, app_templates, line):
    tree = _copy_templates(tmp_path, app_templates, line)
    monkeypatch.setenv("NEXPATCH_APP_TEMPLATES", str(tree))
    with pytest.raises(appconfig.AppTomlError, match="update nexpatch-app"):
        cli.load_manifest(tree)


def test_a_templates_pages_go_into_app_toml(tmp_path):
    """pages.toml of each layer (plan 045): in app.toml, never a file of the app."""
    code, target = _new(tmp_path, name="web-x")
    assert code == 0
    cfg = appconfig.load(target / "app.toml")
    assert [(p.path, p.words, p.layout) for p in cfg.pages] == [("/", "notes", "page")]
    assert not (target / "pages.toml").exists()
    code, target = _new(tmp_path, "--template", "jobs", name="jobs-x")
    cfg = appconfig.load(target / "app.toml")
    # A later layer's page replaces an earlier one with the same path.
    assert [(p.path, p.words, p.layout, p.nav) for p in cfg.pages] == [
        ("/", "start", "form", True),
        ("/jobs/{job_id}", "job", "job", False),
    ]
    assert cfg.nav_groups == ("work",)
    text = (target / "app.toml").read_text()
    assert text.index("[nav]") < text.index("[[pages]]")
    assert "nexpatch-app page add" in text


def _face_templates(tmp_path):
    """The fixture with an agent's face in pages.toml (plan 049)."""
    root = tmp_path / "templates"
    shutil.copytree(Path(__file__).parent / "fixtures" / "app-template", root)
    with (root / "templates/web/pages.toml").open("a", encoding="utf-8") as f:
        f.write('\n[agent]\nstate = true\nguide = "agent.md"\n\n[[views]]\nname = "state"\n')
        f.write('layout = "state"\n\n[[provides]]\nname = "latest_notes"\n')
        f.write('description = "The newest notes"\neffect = "read"\n')
    jobs_pages = (root / "templates/jobs/pages.toml").read_text(encoding="utf-8")
    (root / "templates/jobs/pages.toml").write_text(
        'views = [{name = "state", layout = "state"}, {name = "job", layout = "job"}]\n'
        'provides = [{name = "start_example", description = "Start a job", effect = "change",'
        ' job = "example", view = "job"}]\n\n' + jobs_pages,
        encoding="utf-8",
    )
    (root / "overlays/briefing/pages.toml").write_text(
        "# The briefing overlay keeps the guide only: no state, no views, no tools.\n"
        'views = []\nprovides = []\n\n[agent]\nguide = "agent.md"\n',
        encoding="utf-8",
    )
    return root


def test_a_templates_agent_face_goes_into_app_toml(tmp_path):
    """[agent], [[views]] and [[provides]] of pages.toml (plan 049): each from
    the last layer that names it, written into app.toml with the labels."""
    source = str(_face_templates(tmp_path))
    code, target = _new(tmp_path, "--source", source, name="web-face")
    assert code == 0
    cfg = appconfig.load(target / "app.toml")
    assert (cfg.agent.state, cfg.agent.guide) == (True, "agent.md")
    assert [(v.name, v.layout) for v in cfg.views] == [("state", "state")]
    assert [(t.name, t.effect) for t in cfg.provides] == [("latest_notes", "read")]
    assert cfg.labels()["ai.nexpatch.app.agent"] == "state,guide"
    assert not (target / "pages.toml").exists()

    code, target = _new(tmp_path, "--source", source, "--template", "jobs", name="jobs-face")
    cfg = appconfig.load(target / "app.toml")
    # jobs names views and provides: they replace web's whole; [agent] stays web's.
    assert cfg.view_names == ("state", "job")
    assert [(t.name, t.effect, t.job, t.view) for t in cfg.provides] == [
        ("start_example", "change", "example", "job")
    ]
    assert cfg.agent.state is True
    assert 'effect = "change"' in (target / "app.toml").read_text()

    code, target = _new(tmp_path, "--source", source, "--briefing", name="brief-face")
    cfg = appconfig.load(target / "app.toml")
    # An empty list removes the views and the tools; the later [agent] replaces web's.
    assert (cfg.agent.state, cfg.agent.guide) == (False, "agent.md")
    assert cfg.views == () and cfg.provides == ()


def test_a_template_without_a_face_writes_none(tmp_path):
    code, target = _new(tmp_path, name="plain")
    assert code == 0
    cfg = appconfig.load(target / "app.toml")
    assert cfg.agent is None and not cfg.has_agent_face
    assert "[agent]" not in (target / "app.toml").read_text()
