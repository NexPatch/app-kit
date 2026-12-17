"""What every page of a container app needs beyond the shell: words in the
person's language, times in the company's time, and one way to render
(infra plan 042, D285, D286; the rules: ``contract/UX.md``).

``design.templates(dir, app_words=WORDS)`` puts these into every page:

| In a template | What |
|---|---|
| ``{{ say.start }}``, ``{{ say["state_" ~ x] }}`` | a word in the installation's language (``NEXPATCH_LANGUAGE``): the app's own ``WORDS`` first, then the kit's page words (``UI_WORDS``), then the shell's |
| ``{{ say_json("js_") }}`` | the words starting with ``js_`` (without it) as JSON, for ``<script type="application/json">`` |
| ``{{ moment \\| when }}``, ``{{ moment \\| day }}`` | date and time, or the date, in the company's time zone (``NEXPATCH_TIMEZONE``, default Europe/Berlin) and the language's format |

and in Python ``pages.render(templates, request, "page.html", **context)``
adds ``user``, ``app_name`` and ``app_title``.

An app's ``WORDS`` is ``{"de": {...}, "en": {...}}`` with the same keys in
both (``testing.assert_words_complete``). German says "Sie". The kit's page
words below are the ones its parts (``nexpatch/ui.html``), its error pages and
``/_kit/forms.js`` use; an app overrides any of them by using the same key.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from nexpatch_app import design

if TYPE_CHECKING:
    from fastapi import Request
    from fastapi.responses import HTMLResponse
    from fastapi.templating import Jinja2Templates

TIMEZONE_ENV = "NEXPATCH_TIMEZONE"
DEFAULT_TIMEZONE = "Europe/Berlin"

# The words of the kit's own page parts, error pages and scripts. The shell's
# words stay in design.WORDS (they match the platform's words.toml).
UI_WORDS: dict[str, dict[str, str]] = {
    "en": {
        "busy": "Sending …",
        "state_queued": "Queued",
        "state_running": "Working",
        "state_working": "Working",
        "state_needs_review": "Needs you",
        "state_needs": "Needs you",
        "state_done": "Done",
        "state_failed": "Failed",
        "problem": "There is a problem",
        "error_prefix": "Error: ",
        "optional": "optional",
        "check_before": "Check before you approve",
        "check_default": "Read it once more before you approve.",
        "nothing_yet": "Nothing here yet.",
        "copied": "Copied",
        "copy_failed": "Could not copy.",
        "error_title_401": "Please sign in",
        "error_text_401": "Your sign-in has ended. Sign in again to go on.",
        "error_title_403": "No access",
        "error_text_403": "You may not open this. Ask an admin if you need it.",
        "error_title_404": "Not found",
        "error_text_404": "The address is wrong, or what it showed was removed.",
        "error_title_409": "Not possible right now",
        "error_text_409": "It changed in the meantime. Reload the page and look again.",
        "error_title_other": "Something went wrong",
        "error_text_other": "Please try again. If it happens again, tell an admin.",
        "to_start": "To the start page",
        "job": "Job",
        "job_started_by": "Started by {who}, {when}",
        "job_progress": "Step {n} of {total}.",
        "job_running_note": "You can leave this page; it updates every 10 seconds.",
        "job_review_note": "Finished; it waits for you to check it.",
        "job_failed_text": "It stopped before the end. Start it again; if it happens again,"
        " tell an admin.",
        "job_cut_off": "The app restarted while it ran. Start it again.",
        "job_no_render": "The pictures could not be drawn right now. Start it again later;"
        " if it happens again, tell an admin.",
        "job_steps": "Steps",
        "job_files": "Files",
        "job_log": "Log",
        "retry": "Start again",
        "starting": "Starting …",
        "date_time_format": "%d %b %Y, %H:%M",
        "date_format": "%d %b %Y",
    },
    "de": {
        "busy": "Wird gesendet …",
        "state_queued": "In der Warteschlange",
        "state_running": "Läuft",
        "state_working": "Läuft",
        "state_needs_review": "Wartet auf Sie",
        "state_needs": "Wartet auf Sie",
        "state_done": "Fertig",
        "state_failed": "Fehlgeschlagen",
        "problem": "Es gibt ein Problem",
        "error_prefix": "Fehler: ",
        "optional": "optional",
        "check_before": "Vor der Freigabe prüfen",
        "check_default": "Lesen Sie es vor der Freigabe noch einmal.",
        "nothing_yet": "Hier ist noch nichts.",
        "copied": "Kopiert",
        "copy_failed": "Kopieren hat nicht geklappt.",
        "error_title_401": "Bitte melden Sie sich an",
        "error_text_401": "Ihre Anmeldung ist abgelaufen. Melden Sie sich neu an, um"
        " weiterzumachen.",
        "error_title_403": "Kein Zugriff",
        "error_text_403": "Sie dürfen das nicht öffnen. Fragen Sie einen Admin, wenn Sie es"
        " brauchen.",
        "error_title_404": "Nicht gefunden",
        "error_text_404": "Die Adresse stimmt nicht, oder das Gezeigte wurde entfernt.",
        "error_title_409": "Gerade nicht möglich",
        "error_text_409": "Es hat sich inzwischen geändert. Laden Sie die Seite neu und"
        " sehen Sie noch einmal nach.",
        "error_title_other": "Etwas ist schiefgegangen",
        "error_text_other": "Bitte versuchen Sie es noch einmal. Wenn es wieder passiert,"
        " sagen Sie einem Admin Bescheid.",
        "to_start": "Zur Startseite",
        "job": "Auftrag",
        "job_started_by": "Gestartet von {who}, {when}",
        "job_progress": "Schritt {n} von {total}.",
        "job_running_note": "Sie können die Seite verlassen; sie aktualisiert sich alle"
        " 10 Sekunden.",
        "job_review_note": "Fertig; es wartet auf Ihre Prüfung.",
        "job_failed_text": "Es ist vor dem Ende stehen geblieben. Starten Sie es erneut; wenn"
        " es wieder passiert, sagen Sie einem Admin Bescheid.",
        "job_cut_off": "Die App wurde neu gestartet, während es lief. Starten Sie es erneut.",
        "job_no_render": "Die Bilder konnten gerade nicht erstellt werden. Starten Sie es"
        " später erneut; wenn es wieder passiert, sagen Sie einem Admin Bescheid.",
        "job_steps": "Schritte",
        "job_files": "Dateien",
        "job_log": "Protokoll",
        "retry": "Erneut starten",
        "starting": "Wird gestartet …",
        "date_time_format": "%d.%m.%Y, %H:%M",
        "date_format": "%d.%m.%Y",
    },
}


class Words(Mapping):
    """The words of a page, looked up when used (``say.x`` or ``say["x"]``),
    so a test that changes ``NEXPATCH_LANGUAGE`` sees the other language.
    A missing word raises ``KeyError``: in a template it renders empty, and
    ``testing.assert_words_complete`` and ``nexpatch-app check`` find it."""

    def __init__(self, own: Mapping[str, Mapping[str, str]] | None = None):
        self._own = own or {}

    @property
    def own(self) -> Mapping[str, Mapping[str, str]]:
        """The app's own words, by language."""
        return self._own

    def under(self, defaults: Mapping[str, Mapping[str, str]]) -> Words:
        """These words over ``defaults`` (a part's own, like the briefing
        engine's): the app's word wins where both have one."""
        merged = {
            lang: {**defaults.get(lang, {}), **self._own.get(lang, {})}
            for lang in set(defaults) | set(self._own)
        }
        return Words(merged)

    def _tables(self) -> tuple[Mapping[str, str], ...]:
        language = design.language()
        return (
            self._own.get(language) or self._own.get("en") or {},
            UI_WORDS.get(language, UI_WORDS["en"]),
            design.WORDS[language],
        )

    def __getitem__(self, key: str) -> str:
        for table in self._tables():
            if key in table:
                return table[key]
        raise KeyError(key)

    def __getattr__(self, key: str) -> str:
        if key.startswith("_"):
            raise AttributeError(key)
        try:
            return self[key]
        except KeyError:
            raise AttributeError(key) from None

    def __iter__(self):
        seen: set[str] = set()
        for table in self._tables():
            for key in table:
                if key not in seen:
                    seen.add(key)
                    yield key

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def json(self, prefix: str) -> str:
        """The words starting with ``prefix`` (without it) as JSON text."""
        return json.dumps(
            {k[len(prefix) :]: self[k] for k in self if k.startswith(prefix)}, ensure_ascii=False
        )


def timezone() -> ZoneInfo | None:
    """The company's time zone, or None where the system has no zone data."""
    try:
        return ZoneInfo(os.environ.get(TIMEZONE_ENV, "").strip() or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _local(moment: datetime) -> datetime:
    zone = timezone()
    if zone is None or moment.tzinfo is None:
        return moment
    return moment.astimezone(zone)


def when(moment: datetime | None) -> str:
    """Date and time for people: ``17.12.2026, 10:55`` (de) or ``17 Dec 2026, 10:55``."""
    if moment is None:
        return ""
    return _local(moment).strftime(Words()["date_time_format"])


def day(moment: datetime | None) -> str:
    """The date alone, in the same zone and format."""
    if moment is None:
        return ""
    return _local(moment).strftime(Words()["date_format"])


def install(templates: Jinja2Templates, words: Mapping[str, Mapping[str, str]] | None) -> None:
    """Put ``say``, ``say_json``, ``|when`` and ``|day`` into ``templates``."""
    from markupsafe import Markup

    say = Words(words)
    templates.env.globals["say"] = say
    # JSON for a <script type="application/json"> block: "<" escaped, so the
    # text can never close the script element.
    templates.env.globals["say_json"] = lambda prefix: Markup(  # noqa: S704 - JSON of the
        say.json(prefix).replace("<", "\\u003c")  # kit's and app's own words, "<" escaped
    )
    templates.env.filters["when"] = when
    templates.env.filters["day"] = day


def render(
    templates: Jinja2Templates,
    request: Request,
    name: str,
    status_code: int = 200,
    **context: Any,
) -> HTMLResponse:
    """A page from ``templates`` that knows the person, the app's name and title."""
    from nexpatch_app import platform

    if "user" not in context:
        context["user"] = platform.current_user(request)
    if "app_name" not in context or "app_title" not in context:
        name_, title = _identity()
        context.setdefault("app_name", name_)
        context.setdefault("app_title", title)
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def _identity() -> tuple[str, str]:
    """The app's name and title from app.toml (APP_NAME wins for the name);
    empty where there is no app.toml, as in a test of the kit."""
    import os

    from nexpatch_app import config as appconfig

    try:
        cfg = appconfig.load()
    except (OSError, ValueError):
        return os.environ.get("APP_NAME", ""), ""
    return os.environ.get("APP_NAME") or cfg.name, cfg.title
