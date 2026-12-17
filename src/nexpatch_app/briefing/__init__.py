"""The briefing engine (NexPatch/infra plan 031, D215–D221): a department's
fixed week in ``week.toml``, the agents' answers as cards, and a Today page
per person. A briefing app is ``nexpatch-app new --briefing`` (the web
template with app-template's overlay ``briefing``):

    from nexpatch_app import briefing

    WEEK = briefing.load_week(HERE.parent / "week.toml")
    app = FastAPI(...)
    platform.setup(app, config=CONFIG)
    briefing.mount(app, WEEK, app_title=CONFIG.title)

and, at start, with a database: ``briefing.migrate(conn)`` next to the app's
own ``db.migrate``.

| Name | What | Needs |
|---|---|---|
| ``load_week``, ``parse_week``, ``Week``, ``Slot``, ``WeekError`` | read and check week.toml | standard library |
| ``ANSWER_FORMAT`` | what is appended to every slot's prompt | standard library |
| ``parse_answer``, ``AnswerError`` | an agent's answer as a card | standard library |
| ``to_html`` | a card summary's safe Markdown as HTML | standard library |
| ``MemoryStore``, ``PostgresStore``, ``migrate`` | where cards and each person's page are kept | psycopg for Postgres |
| ``data_export``, ``data_delete`` | a person's records by e-mail (contract 3, ``[data] personal = true``): ``platform.data_export(briefing.data_export)`` and ``platform.data_delete(briefing.data_delete)`` | psycopg for Postgres |
| ``mount`` | the routes: ``/_briefing/…`` for the briefings stack, ``/`` and ``/me/…`` for people | ``[web]`` |
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from nexpatch_app.briefing.answer import AnswerError
from nexpatch_app.briefing.answer import parse as parse_answer
from nexpatch_app.briefing.markdown import to_html
from nexpatch_app.briefing.store import (
    MemoryStore,
    PostgresStore,
    data_delete,
    data_export,
    migrate,
)
from nexpatch_app.briefing.week import ANSWER_FORMAT, DAYS, Slot, Week, WeekError
from nexpatch_app.briefing.week import load as load_week
from nexpatch_app.briefing.week import parse as parse_week

if TYPE_CHECKING:
    from nexpatch_app.briefing.web import mount

__all__ = [
    "ANSWER_FORMAT",
    "DAYS",
    "AnswerError",
    "MemoryStore",
    "PostgresStore",
    "Slot",
    "Week",
    "WeekError",
    "data_delete",
    "data_export",
    "load_week",
    "migrate",
    "mount",
    "parse_answer",
    "parse_week",
    "to_html",
]


def __getattr__(name: str):
    # The routes need FastAPI (the web extra); the rest does not.
    if name == "mount":
        from nexpatch_app.briefing.web import mount

        return mount
    raise AttributeError(name)
