"""The briefing app's routes (infra plan 031): ``mount(app, week)``.

Machine paths, for the briefings stack (granted as ``public = ["/_briefing/"]``
in the app's ``[[apps.app]]``; the engine checks the token itself):

| Call | What |
|---|---|
| ``GET /_briefing/schedule`` | the week as JSON, each prompt with the answer format appended |
| ``PUT /_briefing/cards/<slot>/<YYYY-MM-DD>`` | ``{"answer", "run"}`` → the card, or 401 / 404 / 422 |

Errors are ``{"error": {"code", "message"}}``: ``token`` (401), ``slot`` and
``date`` (404), ``body`` and ``shape`` (422).

Person paths, behind the gate: ``GET /`` (Today) and the form posts under
``/me/`` (pin, hide, move, tick, own items). They need no script: every
button is a small form that answers with a redirect back to the page. A new
own item that is not valid shows the page again with the problem and what
was typed (plan 042, F4); the page's words are ``briefing.words.WORDS`` in
the installation's language, under the app's own.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import zoneinfo
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from markupsafe import Markup
from starlette.concurrency import run_in_threadpool

from nexpatch_app import design, pages, platform
from nexpatch_app.briefing import answer as answers
from nexpatch_app.briefing import markdown
from nexpatch_app.briefing.store import OWN_PREFIX, MemoryStore, PostgresStore, Store, use
from nexpatch_app.briefing.week import DAYS, Week
from nexpatch_app.briefing.words import WORDS

if TYPE_CHECKING:
    from fastapi.templating import Jinja2Templates

ZONE = zoneinfo.ZoneInfo("Europe/Berlin")
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
BODY_LIMIT = 128 * 1024
ANSWER_MAX = 64 * 1024
RUN_MAX = 200
OWN_TEXT_MAX = 300
# A new own item's default days: the working week.
WORKING_DAYS = ("mon", "tue", "wed", "thu", "fri")


def now_berlin() -> datetime.datetime:
    """Now, in the company's time zone (NEXPATCH_TIMEZONE, default Europe/Berlin)."""
    return datetime.datetime.now(pages.timezone() or ZONE)


def error(status: int, code: str, message: str) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers=headers)


def token_ok(header: str, fingerprints: tuple[str, ...]) -> bool:
    """``Authorization: Bearer <token>`` whose SHA-256 is one of ``fingerprints``."""
    scheme, _, token = (header or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return False
    digest = hashlib.sha256(token.strip().encode()).hexdigest()
    ok = False
    for fingerprint in fingerprints:
        ok |= hmac.compare_digest(digest, fingerprint)
    return ok


def person_of(user: platform.User) -> str:
    return user.name or user.email


def _sort_key(entry: dict, index: int) -> tuple:
    position = entry["pref"]["position"]
    return (not entry["pref"]["pinned"], position if position is not None else 1000 + index)


def today_view(week: Week, store: Store, user: platform.User, now: datetime.datetime) -> dict:
    """What the Today page shows the person: their cards in their order, the
    hidden ones, yesterday's open to-dos and their own items."""
    person = person_of(user)
    if user.email and person != user.email:
        store.remember(person, user.email)  # who the key is, for data requests by e-mail
    day = now.date()
    day_name = DAYS[now.weekday()]
    clock = now.strftime("%H:%M")
    cards = store.cards(day)
    prefs = store.prefs(person)
    ticks = store.ticks(person, day)

    entries = []
    for slot in week.on(day_name):
        if not slot.visible_to(user.groups):
            continue
        card = cards.get(slot.id)
        state = "delivered" if card else ("waiting" if slot.time > clock else "missing")
        entries.append(
            {
                "slot": slot,
                "card": card,
                "state": state,
                "day": day.isoformat(),
                "summary_html": Markup(markdown.to_html(card["summary"])) if card else "",  # noqa: S704
                "ticked": {i for (s, i) in ticks if s == slot.id},
                "pref": {"pinned": False, "hidden": False, "position": None}
                | prefs.get(slot.id, {}),
            }
        )
    shown = [e for e in entries if not e["pref"]["hidden"]]
    shown = [e for _, e in sorted(enumerate(shown), key=lambda p: _sort_key(p[1], p[0]))]
    hidden = [e for e in entries if e["pref"]["hidden"]]

    # Yesterday's cards with to-dos the person has not ticked, folded away.
    yesterday = day - datetime.timedelta(days=1)
    y_name = DAYS[yesterday.weekday()]
    y_cards = store.cards(yesterday)
    y_ticks = store.ticks(person, yesterday)
    earlier = []
    for slot in week.on(y_name):
        card = y_cards.get(slot.id)
        if not card or not slot.visible_to(user.groups):
            continue
        if prefs.get(slot.id, {}).get("hidden"):
            continue
        open_items = [
            (i, item)
            for i, item in enumerate(card["items"])
            if item.get("todo") and (slot.id, i) not in y_ticks
        ]
        if open_items:
            earlier.append(
                {"slot": slot, "card": card, "day": yesterday.isoformat(), "items": open_items}
            )

    own = [
        {**o, "ticked": (f"{OWN_PREFIX}{o['id']}", 0) in ticks}
        for o in store.own_items(person)
        if day_name in o["days"]
    ]
    return {
        "now": now,
        "weekday": now.weekday(),
        "day": day.isoformat(),
        "entries": shown,
        "hidden": hidden,
        "earlier": earlier,
        "own": own,
        "own_all": store.own_items(person),
    }


def mount(
    app: FastAPI,
    week: Week,
    *,
    store: Store | None = None,
    templates: Jinja2Templates | None = None,
    now: Callable[[], datetime.datetime] = now_berlin,
    app_name: str | None = None,
    app_title: str | None = None,
    path: str = "/",
) -> APIRouter:
    """Add the briefing routes to ``app`` and return their router.

    ``store`` defaults to the app's database when it has one (``needs =
    ["database"]``), otherwise to a ``MemoryStore``, decided at the first
    request. ``templates`` defaults to the engine's own (``briefing/today.html``
    over the kit's base layout); an app may pass its own ``design.templates``
    to override the page. ``now`` gives Europe/Berlin's time (tests set it).
    """
    if templates is None:
        templates = design.templates(TEMPLATES_DIR)
    else:
        from jinja2 import ChoiceLoader, FileSystemLoader

        templates.env.loader = ChoiceLoader(
            [templates.env.loader, FileSystemLoader(str(TEMPLATES_DIR))]
        )
    # The page's words under the app's own (an app's word wins).
    own = templates.env.globals.get("say")
    own_words = own.own if isinstance(own, pages.Words) else {}
    pages.install(templates, pages.Words(own_words).under(WORDS).own)
    templates.env.globals["week_days"] = DAYS
    chosen: list[Store] = [store] if store is not None else []
    if store is not None:
        use(store)  # the same store answers the platform's data requests

    def get_store() -> Store:
        if not chosen:
            chosen.append(PostgresStore() if platform.has_database() else MemoryStore())
        # The store that serves the pages answers the platform's data requests
        # (an app mounts once; a test may mount a second app in the same process).
        use(chosen[0])
        return chosen[0]

    def name() -> str:
        return app_name or platform.app_name()

    router = APIRouter()

    # --- machine paths --------------------------------------------------------

    @router.get("/_briefing/schedule", include_in_schema=False)
    async def schedule(request: Request):
        if not token_ok(request.headers.get("authorization", ""), week.token_sha256):
            return error(401, "token", "a valid bearer token is required")
        return {
            "app": name(),
            "department": week.department,
            "slots": [s.as_json() for s in week.slots],
        }

    @router.put("/_briefing/cards/{slot_id}/{day}", include_in_schema=False)
    async def put_card(slot_id: str, day: str, request: Request):
        if not token_ok(request.headers.get("authorization", ""), week.token_sha256):
            return error(401, "token", "a valid bearer token is required")
        slot = week.slot(slot_id)
        if slot is None:
            return error(404, "slot", f"no slot {slot_id!r} in week.toml")
        try:
            when = datetime.date.fromisoformat(day)
        except ValueError:
            return error(404, "date", "the date must be YYYY-MM-DD")
        raw = await request.body()
        if len(raw) > BODY_LIMIT:
            return error(422, "body", f"the body is larger than {BODY_LIMIT} bytes")
        try:
            body = json.loads(raw or b"null")
        except ValueError:
            return error(422, "body", "the body must be JSON")
        if not isinstance(body, dict) or not isinstance(body.get("answer"), str):
            return error(422, "body", 'the body must be {"answer": "...", "run": "..."}')
        run = body.get("run", "")
        if not isinstance(run, str) or len(run) > RUN_MAX:
            return error(422, "body", f"run must be a string of at most {RUN_MAX} characters")
        if len(body["answer"]) > ANSWER_MAX:
            return error(422, "shape", f"the answer is longer than {ANSWER_MAX} characters")
        try:
            card = answers.parse(body["answer"])
        except answers.AnswerError as e:
            return error(422, "shape", str(e))
        await run_in_threadpool(get_store().put_card, slot.id, when, card, run)
        return {"card": f"{slot.id}/{when.isoformat()}"}

    # --- the person's page ----------------------------------------------------

    def render(request: Request, user, status_code: int = 200, **context) -> HTMLResponse:
        context = {
            "own_form": {"text": "", "days": WORKING_DAYS},
            "errors": [],
            **context,
            "user": user,
            "app_name": name(),
            "app_title": app_title,
            "path": path,
            "week": week,
        }
        return templates.TemplateResponse(
            request, "briefing/today.html", context, status_code=status_code
        )

    @router.get(path, response_class=HTMLResponse, include_in_schema=False)
    async def today(request: Request):
        user = platform.current_user(request)
        if user is None:
            return render(request, None, view=None)
        view = await run_in_threadpool(today_view, week, get_store(), user, now())
        return render(request, user, view=view)

    def back() -> RedirectResponse:
        return RedirectResponse(path, status_code=303)

    def slot_from(form: dict) -> str:
        slot = form.get("slot", "")
        if week.slot(slot) is None:
            raise platform.PageError(404)
        return slot

    def on(form: dict) -> bool:
        return form.get("on") == "1"

    @router.post("/me/pin", include_in_schema=False)
    async def pin(request: Request):
        user = platform.require_user(request)
        form = await platform.read_form(request)
        await run_in_threadpool(
            get_store().set_pref, person_of(user), slot_from(form), pinned=on(form)
        )
        return back()

    @router.post("/me/hide", include_in_schema=False)
    async def hide(request: Request):
        user = platform.require_user(request)
        form = await platform.read_form(request)
        await run_in_threadpool(
            get_store().set_pref, person_of(user), slot_from(form), hidden=on(form)
        )
        return back()

    @router.post("/me/move", include_in_schema=False)
    async def move(request: Request):
        user = platform.require_user(request)
        form = await platform.read_form(request)
        slot = slot_from(form)
        step = {"up": -1, "down": 1}.get(form.get("dir", ""))
        if step is None:
            raise platform.PageError(422)
        store = get_store()
        view = await run_in_threadpool(today_view, week, store, user, now())
        order = [e["slot"].id for e in view["entries"]]
        if slot in order:
            i = order.index(slot)
            j = i + step
            if 0 <= j < len(order):
                order[i], order[j] = order[j], order[i]
                await run_in_threadpool(store.set_positions, person_of(user), order)
        return back()

    @router.post("/me/tick", include_in_schema=False)
    async def tick(request: Request):
        user = platform.require_user(request)
        form = await platform.read_form(request)
        key = form.get("slot", "")
        if not key.startswith(OWN_PREFIX):
            key = slot_from(form)
        try:
            day = datetime.date.fromisoformat(form.get("day", ""))
            item = int(form.get("item", ""))
        except ValueError:
            raise platform.PageError(422) from None
        today_ = now().date()
        if day not in (today_, today_ - datetime.timedelta(days=1)) or not 0 <= item < 100:
            raise platform.PageError(422)
        await run_in_threadpool(get_store().tick, person_of(user), key, day, item, on(form))
        return back()

    @router.post("/me/own", include_in_schema=False)
    async def add_own(request: Request):
        user = platform.require_user(request)
        form = await platform.read_form(request)
        text = form.get("text", "").strip()
        days = [d for d in DAYS if form.get(f"day_{d}") == "1"]
        say = templates.env.globals["say"]
        errors = []
        if not text or len(text) > OWN_TEXT_MAX or "\n" in text:
            errors.append(("text", say["error_text"].format(limit=OWN_TEXT_MAX)))
        if not days:
            errors.append(("days", say["error_days"]))
        if errors:
            # The page again, with the problems on top and what was typed.
            view = await run_in_threadpool(today_view, week, get_store(), user, now())
            return render(
                request,
                user,
                422,
                view=view,
                errors=errors,
                own_form={"text": form.get("text", ""), "days": tuple(days)},
            )
        await run_in_threadpool(get_store().add_own_item, person_of(user), text, days)
        return back()

    @router.post("/me/own/delete", include_in_schema=False)
    async def delete_own(request: Request):
        user = platform.require_user(request)
        form = await platform.read_form(request)
        try:
            item_id = int(form.get("id", ""))
        except ValueError:
            raise platform.PageError(422) from None
        await run_in_threadpool(get_store().delete_own_item, person_of(user), item_id)
        return back()

    app.include_router(router)
    return router
