"""Views: an app's results drawn in the chat (NexPatch/infra plan 049, D349).

An MCP Apps host (AgenticOS's web chat) draws a view under the agent's answer
with the result of the tool that names it. The relay reads each view from the
app at deploy (``GET /_app/views/<name>``) and offers it as
``ui://<app>/<name>``. A view is **one self-contained document** of at most
512 KiB: the chat runs it in a sandbox with no network, so the kit puts its
CSS (``kit/view.css``), the bridge and the layouts (``kit/view.js``), the
words in the installation's language and the fallback tokens into it. The
relay replaces the one ``<style data-np-tokens>`` with the installation's.

| app.toml | What the view draws (the tool's ``structuredContent``) |
|---|---|
| ``layout = "card"`` | one record: ``title`` or ``name``, a ``state`` badge, the other fields |
| ``layout = "table"`` | ``rows`` (or the first list of objects): sortable columns, at most 200 rows; a row's ``href`` opens it in the app |
| ``layout = "state"`` | the app's state: ``summary``, ``counts``, ``attention`` |
| ``layout = "job"`` | a job tool's answer, then ``job_status`` until the job ends; *Cancel* while it runs |
| ``layout = "media"`` | ``media`` or ``image`` (a ``data:image/...;base64,`` address, or ``{src, alt, caption}``), ``title``, ``text`` |
| ``template = "app/views/x.html"`` | the app's own: extends ``nexpatch/views/base.html`` and sets ``NPView.draw = function (data, kit) {...}`` in its block ``draw`` |

Every layout also shows ``used`` (a list: what the result was made from) and
``check`` (a text: what the person should check), UX rule A2, and ends with
"Open in <app>" when the app knows its address (``APP_BASE_URL``). A field's
label is the app's word ``field_<key>``, else the key in words.

Needs the ``web`` extra.
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response

from nexpatch_app import config as appconfig
from nexpatch_app import design, pages
from nexpatch_app.viewcheck import BASE_TEMPLATE, document_problems

log = logging.getLogger("nexpatch_app.views")

VIEWS_PATH = appconfig.VIEWS_PATH
VIEW_MIME = appconfig.VIEW_MIME
VIEW_BYTES_MAX = appconfig.VIEW_BYTES_MAX
# Mirrors the chat's sandbox, for a view opened another way.
VIEW_CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data:; base-uri 'none'; form-action 'none'"
)
# The kit's words a view uses (pages.UI_WORDS), besides the states and the
# app's own field_<key> words.
VIEW_WORDS = (
    "nothing_yet",
    "check_before",
    "job",
    "job_now",
    "job_typical",
    "job_review_note",
    "cancel_job",
    "cancelling",
    "span_seconds",
    "span_minutes",
    "span_about_seconds",
    "span_about_minutes",
    "view_used",
    "view_result",
    "view_rows",
    "view_more",
    "view_open",
    "view_open_item",
    "view_item_failed",
    "view_job_follows",
    "view_follow_in_app",
    "view_failed",
    "view_failed_plain",
    "view_loading",
    "view_no_host",
    "yes",
    "no",
)
_BASE_URL_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?$")


def base_url() -> str:
    """The app's address (``APP_BASE_URL``, from apphost), or "" when it is
    not one: the view then has no link into the app."""
    value = os.environ.get("APP_BASE_URL", "").strip().rstrip("/")
    return value if _BASE_URL_RE.match(value) else ""


def _words(say: pages.Words) -> dict[str, str]:
    table = {key: say[key] for key in VIEW_WORDS if key in say}
    table |= {key: say[key] for key in say if key.startswith(("state_", "field_"))}
    return table


def _config_json(config: appconfig.AppConfig, view: appconfig.View, say: pages.Words) -> str:
    data = {
        "app": config.name,
        "title": config.title,
        "version": os.environ.get("APP_VERSION") or "0.0.0",
        "layout": view.layout or "template",
        "view": view.name,
        "base_url": base_url(),
        "language": design.language(),
        "words": _words(say),
    }
    # In a <script type="application/json">: "<" escaped, so no text can close it.
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")


def _environment(root: Path):
    import jinja2

    return jinja2.Environment(
        loader=jinja2.ChoiceLoader(
            [
                jinja2.FileSystemLoader(str(root)),
                jinja2.FileSystemLoader(str(design.TEMPLATES_DIR)),
            ]
        ),
        autoescape=True,
    )


def render(
    config: appconfig.AppConfig,
    view: appconfig.View,
    *,
    words=None,
    root: Path | None = None,
) -> str:
    """The view's document, as ``GET /_app/views/<name>`` answers it."""
    from markupsafe import Markup

    from nexpatch_app import agent

    say = pages.Words(words)
    env = _environment(root or agent.app_root())
    name = view.template or BASE_TEMPLATE
    context = {
        "language": design.language(),
        "title": f"{config.title} · {view.name}",
        # The kit's own files: plain CSS and JavaScript, no data of anyone.
        "tokens": Markup((design.BRAND_DIR / "tokens.css").read_text(encoding="utf-8")),  # noqa: S704
        "view_css": Markup((design.KIT_DIR / "view.css").read_text(encoding="utf-8")),  # noqa: S704
        "view_js": Markup((design.KIT_DIR / "view.js").read_text(encoding="utf-8")),  # noqa: S704
        "config_json": Markup(_config_json(config, view, say)),  # noqa: S704 - "<" escaped
        "say": say,
    }
    return env.get_template(name).render(**context)


def listing(config: appconfig.AppConfig) -> dict[str, Any]:
    """What ``GET /_app/views`` answers."""
    return {"views": [{"name": v.name, "layout": v.layout or "template"} for v in config.views]}


def mount(app: FastAPI, config: appconfig.AppConfig, words=None) -> None:
    """Add ``GET /_app/views`` and ``GET /_app/views/<name>`` (with
    ``[[views]]``). ``platform.setup`` calls it; each view is rendered once."""
    from nexpatch_app import agent

    root = agent.app_root()
    rendered: dict[str, bytes] = {}

    async def list_views() -> dict[str, Any]:
        return listing(config)

    async def one_view(name: str) -> Response:
        view = next((v for v in config.views if v.name == name), None)
        if view is None:
            return Response(
                json.dumps({"error": f"no view {name[:40]!r}"}),
                status_code=404,
                media_type="application/json",
            )
        if name not in rendered:
            document = render(config, view, words=words, root=root)
            problems = document_problems(document)
            if problems:
                log.error("view %s breaks the contract: %s", name, "; ".join(problems))
                return Response(
                    json.dumps({"error": f"view {name} breaks the contract"}),
                    status_code=500,
                    media_type="application/json",
                )
            rendered[name] = document.encode("utf-8")
        return Response(
            rendered[name],
            headers={"Content-Type": VIEW_MIME, "Content-Security-Policy": VIEW_CSP},
        )

    app.add_api_route(VIEWS_PATH, list_views, methods=["GET"], include_in_schema=False)
    app.add_api_route(VIEWS_PATH + "/{name}", one_view, methods=["GET"], include_in_schema=False)
