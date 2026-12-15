"""``nexpatch-app``: start, check and label NexPatch apps. Standard library only.

    nexpatch-app new <name> --owner <user> [--kind container|static] [--briefing]
                     [--title T] [--description D] [--into DIR]
    nexpatch-app id                       a fresh app id
    nexpatch-app check [DIR ...] [--site site.toml]
    nexpatch-app labels [--build-args | --docker-args | --check | --json]
    nexpatch-app kind [DIR]               container, static or folders (for CI)
    nexpatch-app bundle DIR [-o FILE]     a static app's page as one HTML file

``check`` takes app folders (default: the current one). A folder without
app.toml but with ``*/app.toml`` inside (NexPatch/static-apps) is checked app
by app. A folder with ``week.toml`` (a briefing app, infra plan 031) also has
that file checked.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from html.parser import HTMLParser
from pathlib import Path

from nexpatch_app import __version__, design
from nexpatch_app import config as appconfig

SKELETON = Path(__file__).resolve().parent / "skeleton"
BINARY_SUFFIXES = {".woff2", ".png", ".ico"}

CONTAINER_FILES = ("Dockerfile", "pyproject.toml", "uv.lock")
DOCKERFILE_MUST = ("nexpatch_app.config --check",)


# --- new -----------------------------------------------------------------------


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def app_toml(cfg: appconfig.AppConfig) -> str:
    """app.toml for a new app, with a short comment on each key."""
    lines = [
        "# What this app is (NexPatch app contract v1, NexPatch/app-kit). Checked by",
        "# `nexpatch-app check`; a container image's labels come from this file.",
        "# What a person grants (who may open it, public paths, needs, limits) is in",
        "# the installation's site.toml [[apps.app]], not here.",
        "contract = 1",
        "# Set once, never changed (also when the app is renamed).",
        f"id = {_toml_string(cfg.id)}",
        "# The address <name>.apps.nexpatch.ai and the repository NexPatch/app-<name>.",
        f"name = {_toml_string(cfg.name)}",
        f"kind = {_toml_string(cfg.kind)}",
        "# The accountable person's Keycloak username (a person, not a group).",
        f"owner = {_toml_string(cfg.owner)}",
        f"title = {_toml_string(cfg.title)}",
        f"description = {_toml_string(cfg.description)}",
        f"design = {_toml_string(cfg.design)}",
    ]
    if cfg.kind == "container":
        lines += [
            "# Inside the container: the port (1024 or higher) and a path that answers 200.",
            f"port = {cfg.port}",
            f"health = {_toml_string(cfg.health)}",
            '# Any of "database", "volume", "model", "agents"; a person grants each in site.toml.',
            "needs = [" + ", ".join(_toml_string(n) for n in cfg.needs) + "]",
        ]
    else:
        lines += [
            '# "members" (an AgenticOS page for signed-in people) or "public" (a link).',
            f"audience = {_toml_string(cfg.audience)}",
            '# Where the send button delivers: "mail:<address>", "matrix:#<room>" or',
            '# "nexana:<project>". The send workflow takes it from its registry.',
            f"recipient = {_toml_string(cfg.recipient)}",
            "# The JSON Schema of what the send button delivers.",
            f"fields = {_toml_string(cfg.fields)}",
        ]
    return "\n".join(lines) + "\n"


def _target(rel: Path) -> str:
    """skeleton path -> app path: a part ``dot-x`` becomes ``.x``."""
    return "/".join("." + p[4:] if p.startswith("dot-") else p for p in rel.parts)


# A briefing app (infra plan 031) is the container skeleton with the files of
# skeleton/briefing over it, these left out, and week.toml in its image: in
# the build context (.dockerignore lets in only what it names) and copied.
BRIEFING_DROP = ("app/templates/index.html",)
BRIEFING_REWRITES = {
    ".dockerignore": (
        ("app.toml, app/", "app.toml, week.toml, app/"),
        ("!app.toml\n", "!app.toml\n!week.toml\n"),
    ),
    "Dockerfile": (
        ("COPY app.toml ./\n", "COPY app.toml week.toml ./\n"),
        (
            "COPY --from=build /src/app.toml ./app.toml\n",
            "COPY --from=build /src/app.toml ./app.toml\nCOPY --from=build /src/week.toml ./week.toml\n",
        ),
    ),
}


def _skeleton_dir(base: Path, values: dict[str, str]) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    for path in sorted(base.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        data = path.read_bytes()
        if path.suffix not in BINARY_SUFFIXES:
            text = data.decode("utf-8")
            for key, value in values.items():
                text = text.replace(key, value)
            data = text.encode("utf-8")
        files[_target(path.relative_to(base))] = data
    return files


def skeleton_files(cfg: appconfig.AppConfig, briefing: bool = False) -> dict[str, bytes]:
    """Every file ``new`` writes for this app, by path (app.toml included).
    ``briefing``: a briefing app (container only)."""
    values = {
        "@@NAME@@": cfg.name,
        "@@ID@@": cfg.id,
        "@@OWNER@@": cfg.owner,
        "@@TITLE@@": cfg.title,
        "@@DESCRIPTION@@": cfg.description,
        "@@KIT_VERSION@@": __version__,
    }
    files = _skeleton_dir(SKELETON / cfg.kind, values)
    if briefing:
        if cfg.kind != "container":
            raise appconfig.AppTomlError("a briefing app is a container app")
        for rel in BRIEFING_DROP:
            files.pop(rel, None)
        files |= _skeleton_dir(SKELETON / "briefing", values)
        for rel, rewrites in BRIEFING_REWRITES.items():
            text = files[rel].decode("utf-8")
            for old, new in rewrites:
                if text.count(old) != 1:
                    raise RuntimeError(f"the container {rel} changed: {old.strip()!r}")
                text = text.replace(old, new)
            files[rel] = text.encode("utf-8")
    files["app.toml"] = app_toml(cfg).encode("utf-8")
    return files


def new_config(
    name: str,
    owner: str,
    kind: str = "container",
    title: str | None = None,
    description: str | None = None,
    app_id: str | None = None,
    needs: list[str] | None = None,
) -> appconfig.AppConfig:
    title = title or name.replace("-", " ").capitalize()
    data: dict = {
        "contract": appconfig.CONTRACT,
        "id": app_id or appconfig.new_id(),
        "name": name,
        "kind": kind,
        "owner": owner,
        "title": title,
        "description": description or f"{title}, a NexPatch app",
        "design": appconfig.DESIGNS[0],
    }
    if kind == "container":
        data |= {
            "port": appconfig.DEFAULT_PORT,
            "health": appconfig.DEFAULT_HEALTH,
            "needs": needs or [],
        }
    else:
        data |= {
            "audience": "members",
            "recipient": f"mail:{owner}@nexpatch.ai",
            "fields": "fields.json",
        }
    return appconfig.parse(data)


def cmd_new(args: argparse.Namespace) -> int:
    if args.briefing and args.kind != "container":
        raise appconfig.AppTomlError("--briefing makes a container app")
    needs = ["database"] if args.briefing else None
    cfg = new_config(args.name, args.owner, args.kind, args.title, args.description, needs=needs)
    into = Path(args.into or (f"app-{cfg.name}" if cfg.kind == "container" else cfg.name))
    if into.exists() and any(into.iterdir()):
        raise appconfig.AppTomlError(f"{into} exists and is not empty")
    for rel, data in skeleton_files(cfg, briefing=args.briefing).items():
        path = into / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if rel.startswith(".githooks/"):
            path.chmod(0o755)
    kind = "briefing app" if args.briefing else f"{cfg.kind} app"
    print(f"{into}: {kind} {cfg.name} ({cfg.id}), owner {cfg.owner}")
    if args.briefing:
        print("Next: cd into it, `uv lock`, `git init`, write week.toml, then see its README.md.")
    elif cfg.kind == "container":
        print("Next: cd into it, `uv lock`, `git init`, then see its README.md.")
    else:
        print("Next: edit index.html and fields.json, set recipient in app.toml.")
    return 0


# --- check ---------------------------------------------------------------------


class _Page(HTMLParser):
    """What check looks at in a static page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = False
        self.remote: list[str] = []
        self.app_ids: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self.title = True
        for key in ("src", "href", "action"):
            value = (a.get(key) or "").strip()
            if tag == "a" and key == "href":
                continue  # a link a person follows loads nothing
            if re.match(r"^(https?:)?//", value, re.I) and not (tag == "form" and key == "action"):
                self.remote.append(f"<{tag} {key}={value!r}>")
        if "data-app" in a:
            self.app_ids.append(a["data-app"] or "")


def _check_container(folder: Path, cfg: appconfig.AppConfig) -> list[str]:
    problems = [f"{name} is missing" for name in CONTAINER_FILES if not (folder / name).is_file()]
    dockerfile = folder / "Dockerfile"
    if dockerfile.is_file():
        text = dockerfile.read_text(encoding="utf-8")
        for must in DOCKERFILE_MUST:
            if must not in text:
                problems.append(f"Dockerfile does not run `python -m {must}`")
        for label in cfg.labels():
            if label not in text:
                problems.append(f"Dockerfile does not set the label {label}")
    pyproject = folder / "pyproject.toml"
    if pyproject.is_file():
        deps = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
        if not any(
            re.match(r"^nexpatch-app\b", d.replace("_", "-")) for d in deps.get("dependencies", [])
        ):
            problems.append("pyproject.toml does not depend on nexpatch-app")
    if (folder / "week.toml").is_file():
        from nexpatch_app.briefing import week as briefing_week

        try:
            briefing_week.load(folder / "week.toml")
        except briefing_week.WeekError as e:
            problems.append(str(e))
        if dockerfile.is_file() and "week.toml" not in dockerfile.read_text(encoding="utf-8"):
            problems.append("Dockerfile does not copy week.toml into the image")
        dockerignore = folder / ".dockerignore"
        if dockerignore.is_file():
            lines = [line.strip() for line in dockerignore.read_text(encoding="utf-8").splitlines()]
            if "*" in lines and "!week.toml" not in lines:
                problems.append(
                    ".dockerignore keeps week.toml out of the image build (add !week.toml)"
                )
    return problems


def _check_static(folder: Path, cfg: appconfig.AppConfig) -> list[str]:
    problems = []
    fields = folder / cfg.fields
    if not fields.is_file():
        problems.append(f"fields: {cfg.fields} is missing")
    else:
        try:
            schema = json.loads(fields.read_text(encoding="utf-8"))
        except ValueError as e:
            problems.append(f"{cfg.fields} is not JSON: {e}")
        else:
            if not (
                isinstance(schema, dict)
                and schema.get("type") == "object"
                and isinstance(schema.get("properties"), dict)
                and schema["properties"]
            ):
                problems.append(
                    f'{cfg.fields}: a JSON Schema with "type": "object" and its "properties"'
                )
    page = folder / "index.html"
    if not page.is_file():
        problems.append("index.html is missing")
    else:
        parser = _Page()
        parser.feed(page.read_text(encoding="utf-8"))
        if not parser.title:
            problems.append("index.html has no <title>")
        for remote in parser.remote:
            problems.append(
                f"index.html loads from elsewhere: {remote} (use /_brand/, /_kit/ or inline)"
            )
        for app_id in parser.app_ids:
            if app_id != cfg.id:
                problems.append(f"index.html: data-app={app_id!r} is not this app's id {cfg.id}")
    return problems


def _site_apps(path: Path) -> list[dict]:
    with path.open("rb") as f:
        data = tomllib.load(f)
    return list((data.get("apps") or {}).get("app") or [])


def _check_site(cfg: appconfig.AppConfig, apps: list[dict]) -> tuple[list[str], list[str]]:
    """(problems, notes) of the app against site.toml's [[apps.app]]."""
    problems, notes = [], []
    entry = next((a for a in apps if a.get("name") == cfg.name), None)
    if entry is None:
        notes.append(f"{cfg.name} is not in [[apps.app]] yet (a person adds it to deploy)")
    else:
        if "id" in entry and entry["id"] != cfg.id:
            problems.append(
                f"site.toml lists {cfg.name} with id {entry['id']}, app.toml has {cfg.id}"
            )
        if "owner" in entry and entry["owner"] != cfg.owner:
            problems.append(
                f"site.toml lists {cfg.name} with owner {entry['owner']}, app.toml has {cfg.owner}"
            )
        if "id" not in entry:
            notes.append(f"site.toml's entry for {cfg.name} has no id yet")
    others = [a.get("name") for a in apps if a.get("id") == cfg.id and a.get("name") != cfg.name]
    if others:
        problems.append(f"id {cfg.id} belongs to {others} in site.toml")
    return problems, notes


def app_folders(folder: Path) -> list[Path]:
    """The app folders under ``folder``: itself, or each ``*/`` with app.toml."""
    if (folder / "app.toml").is_file():
        return [folder]
    return sorted(p.parent for p in folder.glob("*/app.toml"))


def check_folder(folder: Path, site_apps: list[dict] | None = None) -> tuple[list[str], list[str]]:
    """(problems, notes) of one app folder."""
    try:
        cfg = appconfig.load(folder / "app.toml")
    except appconfig.AppTomlError as e:
        return [f"app.toml: {e}"], []
    problems = (_check_container if cfg.kind == "container" else _check_static)(folder, cfg)
    notes = [f"{cfg.kind} app {cfg.name} ({cfg.id}), owner {cfg.owner}"]
    if site_apps is not None:
        more, extra = _check_site(cfg, site_apps)
        problems += more
        notes += extra
    return problems, notes


def cmd_check(args: argparse.Namespace) -> int:
    site_apps = _site_apps(Path(args.site)) if args.site else None
    failed = False
    folders = [Path(d) for d in args.dirs or ["."]]
    seen_ids: dict[str, Path] = {}  # one id per app across all the folders given
    for top in folders:
        found = app_folders(top)
        if not found:
            print(f"{top}: no app.toml here nor in a folder below", file=sys.stderr)
            failed = True
        for folder in found:
            problems, notes = check_folder(folder, site_apps)
            try:
                app_id = appconfig.load(folder / "app.toml").id
            except appconfig.AppTomlError:
                app_id = None
            if app_id and app_id in seen_ids:
                problems.append(f"id {app_id} is also {seen_ids[app_id]}'s")
            elif app_id:
                seen_ids[app_id] = folder
            for note in notes:
                print(f"{folder}: {note}")
            for problem in problems:
                print(f"{folder}: {problem}", file=sys.stderr)
            failed = failed or bool(problems)
    if not failed:
        print("ok")
    return 1 if failed else 0


# --- labels, kind, bundle --------------------------------------------------------


def cmd_labels(args: argparse.Namespace) -> int:
    if args.json:
        print(json.dumps(appconfig.load().labels(), indent=2))
        return 0
    return appconfig.main([args.mode] if args.mode else [])


def folder_kind(folder: Path) -> str:
    """container or static (app.toml here), folders (static apps below), else error."""
    if (folder / "app.toml").is_file():
        return appconfig.load(folder / "app.toml").kind
    if app_folders(folder):
        return "folders"
    raise appconfig.AppTomlError(f"{folder}: no app.toml here nor in a folder below")


def cmd_kind(args: argparse.Namespace) -> int:
    print(folder_kind(Path(args.dir)))
    return 0


def cmd_bundle(args: argparse.Namespace) -> int:
    folder = Path(args.dir)
    cfg = appconfig.load(folder / "app.toml")
    if cfg.kind != "static":
        raise appconfig.AppTomlError("bundle is for static apps")
    html = design.bundle((folder / "index.html").read_text(encoding="utf-8"))
    if args.output:
        Path(args.output).write_text(html, encoding="utf-8")
    else:
        sys.stdout.write(html)
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="nexpatch-app", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)

    n = sub.add_parser("new", help="start an app from the kit's files")
    n.add_argument("name")
    n.add_argument("--owner", required=True, help="the accountable person's Keycloak username")
    n.add_argument("--kind", choices=appconfig.KINDS, default="container")
    n.add_argument("--title")
    n.add_argument("--description")
    n.add_argument(
        "--briefing",
        action="store_true",
        help="a briefing app: a department's week and a Today page (infra plan 031)",
    )
    n.add_argument("--into", help="the folder (default app-<name>, or <name> for static)")
    n.set_defaults(func=cmd_new)

    i = sub.add_parser("id", help="print a fresh app id")
    i.set_defaults(func=lambda _: print(appconfig.new_id()) or 0)

    c = sub.add_parser("check", help="check app folders against the contract")
    c.add_argument("dirs", nargs="*")
    c.add_argument("--site", help="site.toml: also check id and owner against [[apps.app]]")
    c.set_defaults(func=cmd_check)

    labels = sub.add_parser("labels", help="the image's labels from app.toml")
    mode = labels.add_mutually_exclusive_group()
    for flag in ("--build-args", "--docker-args", "--check"):
        mode.add_argument(flag, dest="mode", action="store_const", const=flag)
    mode.add_argument("--json", action="store_true")
    labels.set_defaults(func=cmd_labels, mode=None)

    k = sub.add_parser("kind", help="container, static or folders")
    k.add_argument("dir", nargs="?", default=".")
    k.set_defaults(func=cmd_kind)

    b = sub.add_parser("bundle", help="a static app's page as one HTML file")
    b.add_argument("dir")
    b.add_argument("-o", "--output")
    b.set_defaults(func=cmd_bundle)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except appconfig.AppTomlError as e:
        print(f"nexpatch-app: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
