"""The briefing app: a department's fixed week and a Today page per person
(NexPatch/infra plan 031). The engine is the kit's ``nexpatch_app.briefing``;
this app holds the week (``week.toml``) and, if wanted, its own pages.

``platform.setup`` gives it what every NexPatch app has; ``briefing.mount``
adds ``/`` (Today), the form posts under ``/me/`` and the briefings stack's
paths under ``/_briefing/``. Start-up checks the needs' environment and, with
a database, applies the app's migrations and the engine's.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from nexpatch_app import briefing, db, design, platform
from nexpatch_app import config as appconfig
from starlette.concurrency import run_in_threadpool

HERE = Path(__file__).resolve().parent
CONFIG = appconfig.load(HERE.parent / "app.toml")
# The department's fixed week (D215): change it by pull request.
WEEK = briefing.load_week(HERE.parent / "week.toml")
log = logging.getLogger("app")

# The app's own templates first; app/templates/briefing/today.html would
# replace the engine's page.
templates = design.templates(HERE / "templates")


def _migrate() -> None:
    with platform.connect() as conn:
        done = db.migrate(conn, HERE.parent / "migrations")
    with platform.connect() as conn:
        done += briefing.migrate(conn)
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
briefing.mount(app, WEEK, templates=templates, app_name=CONFIG.name, app_title=CONFIG.title)
# Each person's page is personal data (app.toml [data] personal = true, D258):
# the platform asks for it, or has it deleted, by the person's e-mail.
platform.data_export(briefing.data_export)
platform.data_delete(briefing.data_delete)
