"""The app: routes and start-up.

``platform.setup`` gives it what every NexPatch app has (``/_app/health/...``, ``/_app/metrics``,
``/.well-known/nexpatch-app``, the design kit under ``/_kit/`` and the
security headers). Start-up checks that every need in app.toml came with its
environment (failing with the variable's name) and, when the app has a
database, applies the migrations in ``migrations/``.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from nexpatch_app import config as appconfig
from nexpatch_app import db, design, platform
from starlette.concurrency import run_in_threadpool

HERE = Path(__file__).resolve().parent
CONFIG = appconfig.load(HERE.parent / "app.toml")
log = logging.getLogger("app")

templates = design.templates(HERE / "templates")


def _migrate() -> None:
    with platform.connect() as conn:
        done = db.migrate(conn, HERE.parent / "migrations")
    if done:
        log.info("applied migrations: %s", ", ".join(done))


@asynccontextmanager
async def lifespan(_: FastAPI):
    platform.check_environment(CONFIG.needs)
    if platform.has_database():
        await run_in_threadpool(_migrate)
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
platform.setup(app, config=CONFIG)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


def render(request: Request, template: str, status_code: int = 200, **context) -> HTMLResponse:
    """A page from ``app/templates``; every page knows the app's name, title and the user."""
    context.setdefault("user", platform.current_user(request))
    context.setdefault("app_name", platform.app_name())
    context.setdefault("app_title", CONFIG.title)
    return templates.TemplateResponse(request, template, context, status_code=status_code)


@app.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    return render(request, "index.html")
