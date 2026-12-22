"""The frame around every page of an app (infra plan 045, D309–D313): the
platform's shell, the app's pages from ``app.toml``, the page's title, and a
front end inside it.

The shell is one macro file, ``nexpatch/shell.html`` (``top``, ``side``,
``foot``, ``login``), drawn by ``nexpatch/base.html`` on every request and by
infra for the platform's own pages from the same file of the kit release it
pins. Its **code** comes with the kit an app pins (tested together in the
app's CI and the canary), its **content** from the installation at run time
(``NEXPATCH_*``, ``/_brand/``: D310).

**Pages and navigation are configuration** (D311). An app declares its pages
in ``app.toml``; the kit builds the side bar, marks the current page from the
request's path and writes the ``<title>`` from the page's words:

.. code-block:: toml

    [nav]
    groups = ["make"]            # the side bar's groups, in order: keys of WORDS

    [[pages]]
    path = "/"
    words = "overview"           # the link's label and the page's title
    layout = "page"

    [[pages]]
    path = "/posts"
    words = "posts"
    group = "make"
    layout = "list"

    [[pages]]
    path = "/posts/{id}"
    words = "post"
    layout = "detail"
    nav = false                  # reached from the list

``icon`` (optional, plan 051) names a Lucide icon for the page's link; it is
passed to the side macro with the link (``item.icon``). A page with no ``group`` is at the top, without a heading; an app with one
page shows no side bar; ``groups = ["admins"]`` only hides a link (the app
still checks access). A list known only at run time comes from a function::

    @platform.nav_children("/projects")
    def projects(request):
        return [(p.title, f"/projects/{p.id}") for p in recent_projects()]

It runs while the page is drawn (synchronously: keep it quick) and returns
``(label, href)`` pairs, ``{"label", "href"}`` dicts or ``design.NavItem``.

**Front ends** (D313): ``front_end(app, "/ui", directory)`` serves a built
front end inside ``base.html``: the shell is drawn on the server and the
front end mounts in ``<main>``; an exported page (``*.html``) gets the shell
around its body the same way. No shell in JavaScript.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from nexpatch_app import config as appconfig
from nexpatch_app import design

try:  # the web extra; front_end's routes need the class at run time
    from fastapi import Request
except ImportError:  # pragma: no cover - the kit without the web extra
    Request = None  # type: ignore[assignment,misc]

if TYPE_CHECKING:
    from fastapi import FastAPI
    from fastapi.templating import Jinja2Templates

# --- the app's pages ------------------------------------------------------------

# path of a [[pages]] entry -> the function that lists its children
_CHILDREN: dict[str, Callable[[Any], Iterable[Any]]] = {}
# path -> the id of its children's <ul>, for an app's own script
_LIST_IDS: dict[str, str] = {}
CHILDREN_MAX = 30


def nav_children(path: str, list_id: str = "") -> Callable:
    """Register the function that lists the side bar's children of the page
    at ``path`` (a ``[[pages]]`` path): ``fn(request) -> [(label, href), ...]``.
    ``list_id`` gives the children's ``<ul>`` an id (an app's script may
    follow or replace them)."""

    def register(fn: Callable[[Any], Iterable[Any]]) -> Callable[[Any], Iterable[Any]]:
        _CHILDREN[path] = fn
        if list_id:
            _LIST_IDS[path] = list_id
        return fn

    return register


def registered_children() -> dict[str, Callable[[Any], Iterable[Any]]]:
    """The paths with a children function (for tests and ``check --live``)."""
    return dict(_CHILDREN)


def _app_config() -> appconfig.AppConfig | None:
    """app.toml, or None where there is none (a test of the kit, a tool)."""
    try:
        return appconfig.load()
    except (OSError, ValueError):
        return None


def _segments(path: str) -> list[str]:
    return [s for s in path.strip("/").split("/") if s]


def _is_under(path: str, base: str) -> bool:
    """Whether ``path`` is ``base`` or below it, segment by segment; "/" only itself."""
    if base == "/":
        return path in ("", "/")
    mine, theirs = _segments(base), _segments(path)
    return theirs[: len(mine)] == mine


def _label(say: Any, key: str) -> str:
    try:
        return say[key]
    except (KeyError, TypeError):
        return key.replace("_", " ").capitalize()


def _sees(page: appconfig.Page, user: Any) -> bool:
    if not page.groups:
        return True
    mine = set(getattr(user, "groups", ()) or ()) if user is not None else set()
    return bool(mine & set(page.groups))


def _child(item: Any, path: str) -> dict[str, Any] | None:
    if isinstance(item, design.NavItem):
        return {
            "label": item.label,
            "href": item.href,
            "current": item.href == path,
            "data": item.data,
            "external": item.external,
        }
    if isinstance(item, dict):
        label, href = item.get("label"), item.get("href")
    elif isinstance(item, (tuple, list)) and len(item) == 2:
        label, href = item
    else:
        return None
    if not isinstance(label, str) or not isinstance(href, str):
        return None
    return {"label": label, "href": href, "current": href == path}


def build_nav(
    pages: Iterable[appconfig.Page],
    groups: Iterable[str],
    say: Any,
    path: str,
    user: Any = None,
    request: Any = None,
) -> list[dict[str, Any]]:
    """The side bar of a page at ``path``: [{label, items}], the ungrouped
    pages first, then ``groups`` in order. Empty when the app has fewer than
    two links (one page needs no side bar)."""
    shown = [p for p in pages if p.nav and _sees(p, user)]
    under = [p for p in shown if _is_under(path, p.path)]
    current = max(under, key=lambda p: len(_segments(p.path)), default=None)
    by_group: dict[str, list[dict[str, Any]]] = {}
    links = 0
    for page in shown:
        item: dict[str, Any] = {
            "label": _label(say, page.words),
            "href": page.path,
            "current": page is current,
            "children": [],
            "list_id": _LIST_IDS.get(page.path, ""),
            # A Lucide icon's name from [[pages]] icon (plan 051), "" for none:
            # the side macro may draw it in a tile, the shell ignores it else.
            "icon": page.icon,
        }
        fn = _CHILDREN.get(page.path)
        if fn is not None:
            children = [c for c in (_child(x, path) for x in fn(request)) if c]
            item["children"] = children[:CHILDREN_MAX]
            if any(c["current"] for c in item["children"]):
                item["current"] = False
        links += 1 + len(item["children"])
        by_group.setdefault(page.group, []).append(item)
    if links < 2:
        return []
    out = []
    if "" in by_group:
        out.append({"label": "", "items": by_group[""]})
    for group in groups:
        if group in by_group:
            out.append({"label": _label(say, group), "items": by_group[group]})
    return out


def page_of(pages: Iterable[appconfig.Page], path: str) -> appconfig.Page | None:
    """The ``[[pages]]`` entry that answers ``path``, or None."""
    for page in pages:
        if page.matches(path):
            return page
    return None


def up_of(pages: Iterable[appconfig.Page], path: str, say: Any) -> dict[str, str] | None:
    """Where "back" goes from the page at ``path`` (2026-12-21: from a detail
    page it was not clear how to get back): the nearest ``[[pages]]`` entry
    whose path is a part of this page's, with the parameters filled in from
    ``path`` ("/materials/{item_id}/edit" → "/materials/<id>", "/materials/<id>"
    → "/materials"), labelled with its words. None on a page of the side bar
    itself and on one that is no page of the app."""
    pages = list(pages)
    page = page_of(pages, path)
    if page is None or page.nav:
        return None
    mine = _segments(page.path)
    parents = [
        p for p in pages if p is not page and len(_segments(p.path)) < len(mine)
        and _segments(p.path) == mine[: len(_segments(p.path))]
    ]  # fmt: skip
    if not parents:
        return None
    parent = max(parents, key=lambda p: len(_segments(p.path)))
    actual = _segments(path)[: len(_segments(parent.path))]
    return {"href": "/" + "/".join(actual), "label": _label(say, parent.words)}


def _up(value: Any) -> dict[str, str] | None:
    """A page's own ``up``: (label, href), {"label", "href"}, or a false value
    for none."""
    if isinstance(value, dict):
        label, href = value.get("label"), value.get("href")
    elif isinstance(value, (tuple, list)) and len(value) == 2:
        label, href = value
    else:
        return None
    if not isinstance(label, str) or not isinstance(href, str) or not href.startswith("/"):
        return None
    return {"label": label, "href": href}


def _legacy_nav(app_nav: Iterable[Any], current: str | None) -> list[dict[str, Any]]:
    """An app's own app_nav (design.NavGroup, before plan 045) as the side
    macro's value; ``check`` warns until the app declares [[pages]]."""

    def item(i: design.NavItem) -> dict[str, Any]:
        return {
            "label": i.label,
            "href": i.href,
            "current": bool(i.key) and i.key == current,
            "children": [item(c) for c in i.children],
            "list_id": i.list_id,
            "data": i.data,
            "external": i.external,
        }

    return [{"label": g.label, "items": [item(i) for i in g.items]} for g in app_nav]


# --- what base.html draws -------------------------------------------------------


def _version() -> str:
    """The app's version from the image (APP_VERSION), or "" (not shown)."""
    value = os.environ.get("APP_VERSION", "").strip()
    return value if re.match(r"^[0-9A-Za-z.+-]{1,40}$", value) else ""


def install(templates: Jinja2Templates, menu: tuple[design.MenuEntry, ...]) -> None:
    """Put ``shell_context()``, ``shell_page()``, ``page_title()`` and
    ``page_label()`` into ``templates`` (design.templates calls it)."""
    from jinja2 import pass_context

    cfg = _app_config()
    pages = cfg.pages if cfg else ()
    groups = cfg.nav_groups if cfg else ()

    def _path(ctx: Any) -> str:
        request = ctx.get("request")
        return request.url.path if request is not None else ""

    @pass_context
    def shell_page(ctx: Any) -> dict[str, Any]:
        path = _path(ctx)
        user = ctx.get("user")
        name = ctx.get("app_name") or ""
        title = ctx.get("app_title") or name
        legacy = ctx.get("app_nav")
        if legacy:
            nav = _legacy_nav(legacy, ctx.get("nav_current"))
        elif pages:
            nav = build_nav(pages, groups, ctx.get("say"), path, user, ctx.get("request"))
        else:
            nav = []
        request = ctx.get("request")
        # "Back" over the page: the page's own (context up=(label, href), or
        # up=None for none), else its parent among [[pages]].
        up = _up(ctx.get("up")) if "up" in ctx else up_of(pages, path, ctx.get("say"))
        return {
            "up": up,
            "title": title,
            "name": name,
            "version": _version(),
            "href": "/",
            "path": path,
            "user": user,
            "nav": nav,
            "later": False,
            # Where a pin button returns to: this page, on the app's own address.
            "back": _back(request),
        }

    def _back(request) -> str:
        base = os.environ.get("APP_BASE_URL", "").rstrip("/")
        if request is None or not base.startswith("https://"):
            return ""
        query = f"?{request.url.query}" if request.url.query else ""
        return f"{base}{request.url.path}{query}"

    @pass_context
    def page_title(ctx: Any) -> str:
        """The page's words and the app's title, "Posts · Studio" (rule N2)."""
        app = ctx.get("app_title") or ctx.get("app_name") or ""
        page = page_of(pages, _path(ctx))
        if page is None:
            return app
        label = _label(ctx.get("say"), page.words)
        return label if not app or label == app else f"{label} · {app}"

    @pass_context
    def page_label(ctx: Any) -> str:
        """The page's words from [[pages]] (a layout's <h1>), else the app's title."""
        page = page_of(pages, _path(ctx))
        if page is None:
            return ctx.get("app_title") or ctx.get("app_name") or ""
        return _label(ctx.get("say"), page.words)

    templates.env.globals["shell_context"] = lambda: design.shell_context(menu)
    templates.env.globals["page_label"] = page_label
    templates.env.globals["shell_page"] = shell_page
    templates.env.globals["page_title"] = page_title
    templates.env.globals["kit_pages"] = pages


# --- front ends inside the frame (D313) -------------------------------------------

_HEAD_RE = re.compile(r"<head[^>]*>(.*?)</head>", re.I | re.S)
_BODY_RE = re.compile(r"<body[^>]*>(.*?)</body>", re.I | re.S)
_TITLE_RE = re.compile(r"<title[^>]*>.*?</title>", re.I | re.S)
# What a front end's <head> may bring into base.html's: its scripts, styles,
# preloads and icons; not its own charset, viewport or title (base.html has them).
_HEAD_KEEP_RE = re.compile(
    r"<script\b[^>]*>.*?</script>|<link\b[^>]*>|<style\b[^>]*>.*?</style>|"
    r"<meta\s+name=[\"'](?!viewport)[^>]*>",
    re.I | re.S,
)


# What base.html loads already: a front end's own links to them are dropped.
_BASE_LINKS = re.compile(
    r"<link\b[^>]*href=[\"'](/_brand/(tokens|fonts)\.css|/_kit/(shell|app)\.css"
    r"|/_brand/icon\.svg)[\"'][^>]*>",
    re.I,
)


def split_page(html: str) -> tuple[str, str]:
    """(head, body) of an exported HTML page: the head's scripts, links and
    styles (not the ones base.html loads already), and the body's inside.
    A fragment without <body> is the body."""
    head_match = _HEAD_RE.search(html)
    head = ""
    if head_match:
        kept = _HEAD_KEEP_RE.findall(_TITLE_RE.sub("", head_match.group(1)))
        head = "\n".join(tag for tag in kept if not _BASE_LINKS.fullmatch(tag.strip()))
    body_match = _BODY_RE.search(html)
    body = body_match.group(1) if body_match else html
    return head, body


def front_end(
    app: FastAPI,
    prefix: str,
    directory: Path | str,
    templates: Jinja2Templates | None = None,
    words: Any = None,
) -> None:
    """Serve a built front end at ``prefix`` inside the platform's frame (D313).

    - ``prefix/`` and every path below it that is not a file: the front end's
      ``index.html`` with its body in ``base.html``'s ``<main>`` and its
      scripts and styles in ``<head>``: the shell is drawn on the server, the
      front end mounts inside (a single-page app's own routes work);
    - ``prefix/x.html`` (an exported page, such as Next.js ``out/``): the
      same, for that page;
    - any other file (``assets/…``): served as it is.

    ``templates`` defaults to the kit's own (``design.templates``) with
    ``words`` (the app's WORDS). The page's title is ``page_title()``'s."""
    from fastapi import HTTPException
    from fastapi.responses import FileResponse

    from nexpatch_app import pages as _pages

    root = Path(directory).resolve()
    if not (root / "index.html").is_file():
        raise FileNotFoundError(f"front_end: {root}/index.html is missing (build the front end)")
    prefix = "/" + prefix.strip("/")
    kit_templates = templates or design.templates(root, words)

    def _wrapped(request: Request, page: Path):
        head, body = split_page(page.read_text(encoding="utf-8"))
        return _pages.render(
            kit_templates,
            request,
            "nexpatch/front_end.html",
            front_head=head,
            front_body=body,
        )

    async def serve(request: Request, rest: str = ""):
        target = (root / rest).resolve() if rest else root / "index.html"
        if root != target and root not in target.parents:
            raise HTTPException(status_code=404)
        if target.is_dir():
            target = target / "index.html"
        if target.is_file() and target.suffix.lower() != ".html":
            return FileResponse(target)
        if not target.is_file():
            if "." in Path(rest).name:  # a missing file, not one of the app's routes
                raise HTTPException(status_code=404)
            target = root / "index.html"
        return _wrapped(request, target)

    async def bare(request: Request):
        return await serve(request, "")

    app.add_api_route(prefix, bare, methods=["GET"], include_in_schema=False)
    app.add_api_route(prefix + "/", bare, methods=["GET"], include_in_schema=False)
    app.add_api_route(prefix + "/{rest:path}", serve, methods=["GET"], include_in_schema=False)
