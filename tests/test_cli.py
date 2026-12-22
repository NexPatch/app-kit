import json
import tomllib

import pytest

from nexpatch_app import cli
from nexpatch_app import config as appconfig
from tests.test_config import CONTAINER


def test_new_container(tmp_path, capsys):
    target = tmp_path / "app-offers"
    code = cli.main(["new", "offers", "--owner", "fabian", "--into", str(target)])
    assert code == 0
    cfg = appconfig.load(target / "app.toml")
    assert (cfg.name, cfg.owner, cfg.kind, cfg.title) == ("offers", "fabian", "container", "Offers")
    assert (cfg.contract, cfg.template, cfg.needs) == (3, "web", ("database",))
    assert "health" not in (target / "app.toml").read_text()
    assert appconfig.ID_RE.match(cfg.id) and cfg.id != appconfig.TEMPLATE_ID
    for path in (
        "Dockerfile",
        "pyproject.toml",
        "app/main.py",
        "app/templates/index.html",
        ".github/workflows/app.yml",
        ".github/workflows/release-please.yml",
        ".githooks/pre-push",
        ".gitignore",
        "migrations/.gitkeep",
        "tests/test_main.py",
    ):
        assert (target / path).is_file(), path
    assert (target / ".githooks/pre-push").stat().st_mode & 0o111
    text = "".join(p.read_text() for p in target.rglob("*") if p.is_file() and p.suffix != ".woff2")
    assert "@@" not in text
    assert f"| Id | `{cfg.id}` |" in (target / "README.md").read_text()
    assert (
        "NexPatch/app-kit/.github/workflows/app.yml@v1"
        in (target / ".github/workflows/app.yml").read_text()
    )
    # Without uv.lock (`uv lock` makes it), check names exactly that.
    capsys.readouterr()
    assert cli.main(["check", str(target)]) == 1
    assert "uv.lock is missing" in capsys.readouterr().err
    (target / "uv.lock").write_text("")
    assert cli.main(["check", str(target)]) == 0


def test_new_ids_differ(tmp_path):
    for name in ("one", "two"):
        cli.main(["new", name, "--owner", "fabian", "--into", str(tmp_path / name)])
    ids = {appconfig.load(tmp_path / n / "app.toml").id for n in ("one", "two")}
    assert len(ids) == 2


def test_new_refuses_a_full_folder(tmp_path, capsys):
    (tmp_path / "x").write_text("")
    assert cli.main(["new", "offers", "--owner", "fabian", "--into", str(tmp_path)]) == 1
    assert "not empty" in capsys.readouterr().err


def test_new_refuses_a_bad_owner(tmp_path):
    assert cli.main(["new", "offers", "--owner", "Staff Group", "--into", str(tmp_path / "a")]) == 1


def test_new_static_passes_check(tmp_path):
    target = tmp_path / "rueckruf"
    assert (
        cli.main(["new", "rueckruf", "--owner", "phil", "--kind", "static", "--into", str(target)])
        == 0
    )
    cfg = appconfig.load(target / "app.toml")
    assert cfg.kind == "static" and cfg.recipient == "mail:phil@nexpatch.ai"
    assert f'data-app="{cfg.id}"' in (target / "index.html").read_text()
    assert cli.main(["check", str(target)]) == 0


def _static(tmp_path, name="rueckruf"):
    target = tmp_path / name
    cli.main(["new", name, "--owner", "phil", "--kind", "static", "--into", str(target)])
    return target


def test_check_static_problems(tmp_path, capsys):
    target = _static(tmp_path)
    page = target / "index.html"
    page.write_text(
        page.read_text()
        .replace("</head>", '<script src="https://cdn.example/x.js"></script></head>')
        .replace('data-app="app_', 'data-app="app_0')
    )
    (target / "fields.json").write_text('{"type": "array"}')
    capsys.readouterr()
    assert cli.main(["check", str(target)]) == 1
    err = capsys.readouterr().err
    assert "loads from elsewhere" in err
    assert "is not this app's id" in err
    assert "fields.json" in err


def test_check_folders_of_static_apps(tmp_path, capsys):
    _static(tmp_path, "one")
    _static(tmp_path, "two")
    capsys.readouterr()
    assert cli.main(["kind", str(tmp_path)]) == 0
    assert capsys.readouterr().out.strip() == "folders"
    assert cli.main(["check", str(tmp_path)]) == 0
    # The same id twice in one repository is refused.
    two = tmp_path / "two" / "app.toml"
    one_id = appconfig.load(tmp_path / "one" / "app.toml").id
    two_id = appconfig.load(two).id
    two.write_text(two.read_text().replace(two_id, one_id))
    (tmp_path / "two" / "index.html").write_text(
        (tmp_path / "two" / "index.html").read_text().replace(two_id, one_id)
    )
    assert cli.main(["check", str(tmp_path)]) == 1


def test_check_a_list_of_folders(tmp_path, capsys):
    """NexPatch/static-apps keeps its apps in apps/<name>/: app.yml's input
    `folders` passes "apps" to check, and an id is unique across all folders."""
    _static(tmp_path / "apps", "one")
    _static(tmp_path / "more", "two")
    capsys.readouterr()
    assert cli.main(["check", str(tmp_path / "apps"), str(tmp_path / "more")]) == 0
    two = tmp_path / "more" / "two" / "app.toml"
    one_id = appconfig.load(tmp_path / "apps" / "one" / "app.toml").id
    two_id = appconfig.load(two).id
    two.write_text(two.read_text().replace(two_id, one_id))
    page = tmp_path / "more" / "two" / "index.html"
    page.write_text(page.read_text().replace(two_id, one_id))
    capsys.readouterr()
    assert cli.main(["check", str(tmp_path / "apps"), str(tmp_path / "more")]) == 1
    assert "is also" in capsys.readouterr().err


def test_app_yml_takes_folders():
    from pathlib import Path

    text = (Path(__file__).parent.parent / ".github/workflows/app.yml").read_text()
    assert "      folders:\n" in text
    assert 'nexpatch-app check "${tops[@]}"' in text


def test_check_nothing_there(tmp_path, capsys):
    assert cli.main(["check", str(tmp_path)]) == 1
    assert "no app.toml" in capsys.readouterr().err


def test_check_a_container_without_the_kit(tmp_path, capsys):
    target = tmp_path / "a"
    cli.main(["new", "offers", "--owner", "fabian", "--into", str(target)])
    (target / "uv.lock").write_text("")
    docker = target / "Dockerfile"
    docker.write_text(docker.read_text().replace("ai.nexpatch.app.owner", "x"))
    pyproject = target / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace('"nexpatch-app[web] @', '"other @'))
    capsys.readouterr()
    assert cli.main(["check", str(target)]) == 1
    err = capsys.readouterr().err
    assert "ai.nexpatch.app.owner" in err
    assert "does not depend on nexpatch-app" in err


def _site(tmp_path, entries):
    lines = []
    for entry in entries:
        lines.append("[[apps.app]]")
        lines += [f'{k} = "{v}"' for k, v in entry.items()]
    path = tmp_path / "site.toml"
    path.write_text("\n".join(lines) + "\n")
    return path


def test_check_against_site_toml(tmp_path, capsys):
    target = tmp_path / "a"
    cli.main(["new", "offers", "--owner", "fabian", "--into", str(target)])
    (target / "uv.lock").write_text("")
    cfg = appconfig.load(target / "app.toml")

    site = _site(tmp_path, [{"name": "offers", "id": cfg.id, "owner": "fabian"}])
    assert cli.main(["check", str(target), "--site", str(site)]) == 0

    site = _site(tmp_path, [{"name": "offers", "image": "x"}])
    capsys.readouterr()
    assert cli.main(["check", str(target), "--site", str(site)]) == 0
    assert "has no id yet" in capsys.readouterr().out

    site = _site(tmp_path, [])
    assert cli.main(["check", str(target), "--site", str(site)]) == 0
    assert "not in [[apps.app]]" in capsys.readouterr().out

    site = _site(tmp_path, [{"name": "offers", "id": "app_0000000000", "owner": "phil"}])
    assert cli.main(["check", str(target), "--site", str(site)]) == 1
    err = capsys.readouterr().err
    assert "with id app_0000000000" in err and "with owner phil" in err

    site = _site(tmp_path, [{"name": "offers"}, {"name": "other", "id": cfg.id}])
    assert cli.main(["check", str(target), "--site", str(site)]) == 1
    assert "belongs to ['other']" in capsys.readouterr().err


def test_labels_and_kind(tmp_path, monkeypatch, capsys):
    target = tmp_path / "a"
    cli.main(["new", "offers", "--owner", "fabian", "--into", str(target)])
    monkeypatch.chdir(target)
    capsys.readouterr()
    assert cli.main(["labels", "--json"]) == 0
    labels = json.loads(capsys.readouterr().out)
    assert labels["ai.nexpatch.app.owner"] == "fabian"
    assert cli.main(["labels", "--build-args"]) == 0
    assert "APP_KIND=container" in capsys.readouterr().out
    assert cli.main(["kind"]) == 0
    assert capsys.readouterr().out.strip() == "container"


def test_id(capsys):
    assert cli.main(["id"]) == 0
    assert appconfig.ID_RE.match(capsys.readouterr().out.strip())


def test_bundle(tmp_path, capsys):
    target = _static(tmp_path)
    out = tmp_path / "page.html"
    assert cli.main(["bundle", str(target), "-o", str(out)]) == 0
    html = out.read_text()
    assert '="/_kit/' not in html and '="/_brand/' not in html
    assert "--np-accent" in html and "NexPatchSend" in html
    assert "neutral look" in capsys.readouterr().err


def test_bundle_with_the_installations_brand(tmp_path, capsys, monkeypatch):
    target = _static(tmp_path)
    kit = tmp_path / "brand"
    kit.mkdir()
    assert cli.main(["bundle", str(target), "--brand", str(kit)]) == 1  # no tokens.css
    (kit / "tokens.css").write_text(":root { --np-accent: teal-of-the-client; }")
    capsys.readouterr()
    assert cli.main(["bundle", str(target), "--brand", str(kit)]) == 0
    first = capsys.readouterr()
    assert "teal-of-the-client" in first.out and first.err == ""
    monkeypatch.setenv("NEXPATCH_BRAND_DIR", str(kit))
    assert cli.main(["bundle", str(target)]) == 0
    assert capsys.readouterr().out == first.out


def test_bundle_is_for_static_apps(tmp_path):
    target = tmp_path / "a"
    cli.main(["new", "offers", "--owner", "fabian", "--into", str(target)])
    assert cli.main(["bundle", str(target)]) == 1


def test_app_toml_round_trips():
    cfg = cli.new_config("x-y", "fabian", title='Say "hi" — ü')
    assert appconfig.parse(tomllib.loads(cli.app_toml(cfg))) == cfg
    for template in ("page", "jobs"):
        other = cli.new_config("x-y", "fabian", template=template)
        assert appconfig.parse(tomllib.loads(cli.app_toml(other))) == other
    v1 = appconfig.parse(CONTAINER)
    assert appconfig.parse(tomllib.loads(cli.app_toml(v1))) == v1


@pytest.mark.parametrize("template", ["page", "web", "jobs"])
def test_template_files_are_deterministic(template, app_templates):
    cfg = cli.new_config("same", "fabian", template=template, app_id="app_7kq2m9x4tc")
    manifest = cli.load_manifest(app_templates)
    assert cli.template_files(cfg, manifest) == cli.template_files(cfg, manifest)
