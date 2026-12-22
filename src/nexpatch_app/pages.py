"""What every page of a container app needs beyond the shell: words in the
person's language, times in the company's time, and one way to render
(infra plan 042, D285, D286; the rules: ``contract/UX.md``).

``design.templates(dir, app_words=WORDS)`` puts these into every page:

| In a template | What |
|---|---|
| ``{{ say.start }}``, ``{{ say["state_" ~ x] }}`` | a word in the installation's language (``NEXPATCH_LANGUAGE``): the app's own ``WORDS`` first, then the kit's page words (``UI_WORDS``), then the shell's |
| ``{{ say_json("js_") }}`` | the words starting with ``js_`` (without it) as JSON, for ``<script type="application/json">`` |
| ``{{ moment \\| when }}``, ``{{ moment \\| day }}`` | date and time, or the date, in the company's time zone (``NEXPATCH_TIMEZONE``, default Europe/Berlin) and the language's format |
| ``{{ seconds \\| span }}`` | a time range in words ("2–4 minutes"), for ``jobs.typical`` |
| ``{{ job.created_by \\| who }}`` | a person as people read them: "Anna Berg" for ``anna.berg@…``, "Iris" for ``agent:iris`` (for showing; store and compare the value itself) |

and in Python ``pages.render(templates, request, "page.html", **context)``
adds ``user``, ``app_name`` and ``app_title``.

An app's ``WORDS`` is ``{"de": {...}, "en": {...}}`` with the same keys in
both (``testing.assert_words_complete``). German says "Sie". The kit's page
words below are the ones its parts (``nexpatch/ui.html``), its error pages and
``/_kit/forms.js`` use; an app overrides any of them by using the same key.
"""

from __future__ import annotations

import json
import math
import os
import re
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
        "state_cancelled": "Cancelled",
        "state_replaced": "Replaced",
        "job_replaced_text": "A newer version replaced this one; it no longer waits for you.",
        "job_replaced_open": "Open the newer version",
        "job_dismiss": "Dismiss",
        "job_dismissing": "Dismissing …",
        "job_dismiss_hint": "Dismiss it if nobody needs it again: it stays failed here but no longer waits for anyone.",
        "job_dismissed_text": "Dismissed by {who}, {when}: it no longer waits for anyone.",
        "step_state_queued": "Next",
        "step_state_running": "Working",
        "step_state_waiting": "Waiting for a result",
        "step_state_done": "Done",
        "step_state_failed": "Failed",
        "problem": "There is a problem",
        "error_prefix": "Error: ",
        "optional": "optional",
        "check_before": "Check before you approve",
        "check_default": "Read it once more before you approve.",
        "nothing_yet": "Nothing here yet.",
        # The filter bar (nexpatch/ui.html filter_bar, 2026-12-20).
        "search": "Search",
        "all": "All",
        "filter": "Filter list",
        "clear_filters": "Clear",
        "copied": "Copied",
        "copy_failed": "Could not copy.",
        "look_video": "Video",
        "up_back": "Back to {page}",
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
        "save": "Save",
        "cancel": "Cancel",
        "workspace_panel": "Agent",
        "workspace_panel_close": "Close",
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
        "cancel_job": "Cancel job",
        "cancelling": "Cancelling …",
        "job_now": "Now: {step}.",
        "job_typical": "This usually takes {span}.",
        "job_stopping_note": "Cancelled: it stops after the step that runs now.",
        "job_cancelled_text": "It was cancelled; what it made is not used.",
        "span_seconds": "{a}–{b} seconds",
        "span_minutes": "{a}–{b} minutes",
        "span_about_seconds": "about {a} seconds",
        "span_about_minutes": "about {a} minutes",
        "date_time_format": "%d %b %Y, %H:%M",
        "date_format": "%d %b %Y",
        "agent_state_waiting": "Waiting for you: {n}",
        "agent_state_running": "Running: {n}",
        "agent_state_queued": "Queued: {n}",
        "agent_state_failed": "Failed in the last 24 hours: {n}",
        "agent_state_nothing": "Nothing waits and nothing runs.",
        "agent_why_review": "waits for review",
        "agent_why_failed": "failed",
        # The agent panel (nexpatch/agent.html, plan 051): {agent} is the
        # lead agent's name, which only the installation knows (D367).
        "agent_panel_label": "{agent} in this app",
        "agent_open": "Open panel",
        "agent_close": "Close panel",
        "agent_with": "Works with",
        "agent_waits": "Waits for you",
        "agent_activity": "What {agent} is doing in this app",
        "agent_in_progress": "{n} in progress",
        "agent_in_progress_head": "In progress",
        "agent_for_min": "{n} min",
        "agent_for_hours": "{h} h {m} min",
        "agent_for_now": "just now",
        "agent_note": "Note from {agent}",
        "agent_waits_more": "{n} more",
        "agent_now": "Now",
        "agent_idle": "Nothing runs right now.",
        "agent_now_for": "{step} for {title}",
        "agent_now_works": "{agent} works on {title}",
        "agent_ask_label": "Ask {agent}",
        "agent_ask_placeholder": "Ask {agent} …",
        "agent_ask_button": "Send question",
        "agent_asking": "Sending question …",
        "agent_ask_shared": "Everyone in this app sees the questions and answers.",
        "agent_ask_error_empty": "Write your question first.",
        "agent_ask_error_long": "Shorten your question to 2,000 characters.",
        "agent_ask_error_busy": "{agent} still works on your last questions. Wait for an answer,"
        " then ask again.",
        "agent_ask_error_gone": "What you asked about is gone. Reload the page and look again.",
        "agent_ask_error_none": "No agent works in this app yet. An admin names one in the"
        " installation.",
        "agent_thread": "Questions and answers",
        "agent_thread_empty": "No questions yet.",
        "agent_about": "about {title}",
        "agent_answering": "{agent} answers …",
        "agent_answer_failed": "{agent} could not answer. Ask again; if it happens again,"
        " tell an admin.",
        "agent_answer_busy": "Too many questions at once right now. Ask again in a minute.",
        "agent_answer_gone": "What the question was about is gone.",
        "agent_answer_cancelled": "Cancelled; no answer is kept.",
        "agent_asks_back": "{agent} asks back:",
        "agent_cancel_question": "Cancel question",
        "agent_cancel_not_yours": "Only the person who asked can cancel a question.",
        "step_agent_answer": "The agent answers",
        # The agent window (nexpatch/agent.html, plan 057, D405-D409).
        "agent_window_label": "Chat with {agent}",
        "agent_launch": "Chat with {agent}",
        "agent_launch_waits": "{n} waiting for you",
        "agent_greeting": "Hello, I'm {agent}.",
        "agent_greeting_named": "Hello {person}, I'm {agent}.",
        "agent_where": "Where do we start?",
        "agent_lead_line": "I work with you in this app; what I change waits for your yes.",
        "agent_tile_page": "What am I looking at?",
        "agent_tile_page_ask": 'I am on the page "{page}" ({path}). Explain in plain words'
        " what I see here and what I can do here.",
        "agent_new": "New conversation",
        "agent_history": "Conversations",
        "agent_history_back": "Back to the conversation",
        "agent_history_empty": "No conversations yet. Your first question starts one.",
        "agent_untitled": "Conversation without a title",
        "agent_close_window": "Close",
        "agent_open_page": "Open as a page",
        "agent_message_label": "Message to {agent}",
        "agent_send": "Send message",
        "agent_write_to": "Write to {agent}",
        "agent_sending": "Sending …",
        "agent_private": "Only you and {agent} see this conversation.",
        "agent_about_chip": "About",
        "agent_about_clear": "Not about this",
        "agent_add": "Add to {agent}",
        "agent_added": "Added to {agent}",
        "agent_attach": "Give {agent} files",
        "agent_attaching": "Adding {name} …",
        "agent_attach_failed": "The file could not be added.",
        "agent_already": "already there",
        "agent_drop": "Drop to give {agent} the files",
        "agent_try_again": "Retry",
        "agent_failed_title": "The answer did not come through",
        "agent_steps_count": "{n} steps",
        "agent_asks": "{agent} asks",
        "agent_stop": "Stop",
        "agent_more": "More",
        "agent_typing": "Thinking…",
        "agent_working": "Working…",
        "agent_stream_lost": "The connection dropped. The answer appears here once {agent}"
        " is done.",
        "agent_step_running": "running",
        "agent_step_done": "done",
        "agent_step_failed": "failed",
        "agent_you": "You",
        "agent_on": "on {title}",
        "agent_question_send": "Send answer",
        "agent_question_own": "Your own answer",
        "agent_question_answered": "Answered",
        "agent_back_to_app": "Back to the app",
        "agent_page_title": "{agent}",
        "view_used": "Used: {list}",
        "view_result": "Result",
        "view_rows": "{n} rows",
        "view_more": "{n} more in the app",
        "view_open": "Open in {app}",
        "view_open_item": "Open",
        "view_item_failed": "Failed",
        "view_job_follows": "This updates here while it runs.",
        "view_follow_in_app": "Follow it in the app.",
        "view_failed": "The app could not answer: {text}",
        "view_failed_plain": "The app could not answer.",
        "view_loading": "Loading …",
        "view_no_host": "This view shows in the chat only.",
        "yes": "yes",
        "no": "no",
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
        "state_cancelled": "Abgebrochen",
        "state_replaced": "Ersetzt",
        "job_replaced_text": "Eine neuere Fassung ersetzt diese; sie wartet nicht mehr auf Sie.",
        "job_replaced_open": "Neuere Fassung öffnen",
        "job_dismiss": "Ausblenden",
        "job_dismissing": "Wird ausgeblendet …",
        "job_dismiss_hint": "Blenden Sie es aus, wenn es niemand mehr braucht: Es bleibt hier als fehlgeschlagen stehen, wartet aber auf niemanden mehr.",
        "job_dismissed_text": "Ausgeblendet von {who}, {when}: Es wartet auf niemanden mehr.",
        "step_state_queued": "Als Nächstes",
        "step_state_running": "Läuft",
        "step_state_waiting": "Wartet auf ein Ergebnis",
        "step_state_done": "Erledigt",
        "step_state_failed": "Fehlgeschlagen",
        "problem": "Es gibt ein Problem",
        "error_prefix": "Fehler: ",
        "optional": "optional",
        "check_before": "Vor der Freigabe prüfen",
        "check_default": "Lesen Sie es vor der Freigabe noch einmal.",
        "nothing_yet": "Hier ist noch nichts.",
        "search": "Suchen",
        "all": "Alle",
        "filter": "Liste filtern",
        "clear_filters": "Zurücksetzen",
        "copied": "Kopiert",
        "copy_failed": "Kopieren hat nicht geklappt.",
        "look_video": "Video",
        "up_back": "Zurück zu {page}",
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
        "save": "Speichern",
        "cancel": "Abbrechen",
        "workspace_panel": "Agent",
        "workspace_panel_close": "Schließen",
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
        "cancel_job": "Auftrag abbrechen",
        "cancelling": "Wird abgebrochen …",
        "job_now": "Gerade: {step}.",
        "job_typical": "Das dauert meist {span}.",
        "job_stopping_note": "Abgebrochen: es stoppt nach dem Schritt, der gerade läuft.",
        "job_cancelled_text": "Es wurde abgebrochen; was es erstellt hat, wird nicht verwendet.",
        "span_seconds": "{a}–{b} Sekunden",
        "span_minutes": "{a}–{b} Minuten",
        "span_about_seconds": "etwa {a} Sekunden",
        "span_about_minutes": "etwa {a} Minuten",
        "date_time_format": "%d.%m.%Y, %H:%M",
        "date_format": "%d.%m.%Y",
        "agent_state_waiting": "Wartet auf Sie: {n}",
        "agent_state_running": "Läuft: {n}",
        "agent_state_queued": "In der Warteschlange: {n}",
        "agent_state_failed": "Fehlgeschlagen in den letzten 24 Stunden: {n}",
        "agent_state_nothing": "Nichts wartet und nichts läuft.",
        "agent_why_review": "wartet auf Prüfung",
        "agent_why_failed": "fehlgeschlagen",
        "agent_panel_label": "{agent} in dieser App",
        "agent_open": "Panel öffnen",
        "agent_close": "Panel schließen",
        "agent_with": "Arbeitet mit",
        "agent_waits": "Wartet auf Sie",
        "agent_activity": "Was {agent} in dieser App tut",
        "agent_in_progress": "{n} in Arbeit",
        "agent_in_progress_head": "In Arbeit",
        "agent_for_min": "{n} Min.",
        "agent_for_hours": "{h} Std. {m} Min.",
        "agent_for_now": "gerade eben",
        "agent_note": "Notiz von {agent}",
        "agent_waits_more": "{n} weitere",
        "agent_now": "Gerade",
        "agent_idle": "Gerade läuft nichts.",
        "agent_now_for": "{step} für {title}",
        "agent_now_works": "{agent} arbeitet an {title}",
        "agent_ask_label": "{agent} fragen",
        "agent_ask_placeholder": "{agent} etwas fragen …",
        "agent_ask_button": "Frage senden",
        "agent_asking": "Frage wird gesendet …",
        "agent_ask_shared": "Alle in dieser App sehen Fragen und Antworten.",
        "agent_ask_error_empty": "Schreiben Sie zuerst Ihre Frage.",
        "agent_ask_error_long": "Kürzen Sie Ihre Frage auf 2.000 Zeichen.",
        "agent_ask_error_busy": "{agent} arbeitet noch an Ihren letzten Fragen. Warten Sie eine"
        " Antwort ab und fragen Sie dann erneut.",
        "agent_ask_error_gone": "Worauf sich Ihre Frage bezog, gibt es nicht mehr. Laden Sie die"
        " Seite neu und sehen Sie noch einmal nach.",
        "agent_ask_error_none": "In dieser App arbeitet noch kein Agent. Ein Admin legt ihn in"
        " der Installation fest.",
        "agent_thread": "Fragen und Antworten",
        "agent_thread_empty": "Noch keine Fragen.",
        "agent_about": "zu {title}",
        "agent_answering": "{agent} antwortet …",
        "agent_answer_failed": "{agent} konnte nicht antworten. Fragen Sie erneut; wenn es wieder"
        " passiert, sagen Sie einem Admin Bescheid.",
        "agent_answer_busy": "Gerade kommen zu viele Fragen auf einmal. Fragen Sie in einer"
        " Minute erneut.",
        "agent_answer_gone": "Worauf sich die Frage bezog, gibt es nicht mehr.",
        "agent_answer_cancelled": "Abgebrochen; es wird keine Antwort behalten.",
        "agent_asks_back": "{agent} fragt zurück:",
        "agent_cancel_question": "Frage abbrechen",
        "agent_cancel_not_yours": "Nur wer gefragt hat, kann eine Frage abbrechen.",
        "step_agent_answer": "Der Agent antwortet",
        "agent_window_label": "Mit {agent} schreiben",
        "agent_launch": "Mit {agent} schreiben",
        "agent_launch_waits": "{n} warten auf Sie",
        "agent_greeting": "Hallo, ich bin {agent}.",
        "agent_greeting_named": "Hallo {person}, ich bin {agent}.",
        "agent_where": "Womit fangen wir an?",
        "agent_lead_line": "Ich arbeite in dieser App mit Ihnen; was ich ändere, wartet auf"
        " Ihre Freigabe.",
        "agent_tile_page": "Was sehe ich hier?",
        "agent_tile_page_ask": "Ich bin auf der Seite „{page}“ ({path}). Erklären Sie mir in"
        " einfachen Worten, was ich hier sehe und was ich hier tun kann.",
        "agent_new": "Neue Unterhaltung",
        "agent_history": "Unterhaltungen",
        "agent_history_back": "Zurück zur Unterhaltung",
        "agent_history_empty": "Noch keine Unterhaltungen. Ihre erste Frage beginnt eine.",
        "agent_untitled": "Unterhaltung ohne Titel",
        "agent_close_window": "Schließen",
        "agent_open_page": "Als Seite öffnen",
        "agent_message_label": "Nachricht an {agent}",
        "agent_send": "Nachricht senden",
        "agent_write_to": "An {agent} schreiben",
        "agent_sending": "Wird gesendet …",
        "agent_private": "Nur Sie und {agent} sehen diese Unterhaltung.",
        "agent_about_chip": "Zu",
        "agent_about_clear": "Nicht dazu",
        "agent_add": "Zu {agent} hinzufügen",
        "agent_added": "Bei {agent} hinzugefügt",
        "agent_attach": "{agent} Dateien geben",
        "agent_attaching": "{name} wird hinzugefügt …",
        "agent_attach_failed": "Die Datei konnte nicht hinzugefügt werden.",
        "agent_already": "schon vorhanden",
        "agent_drop": "Ablegen, um sie {agent} zu geben",
        "agent_try_again": "Erneut versuchen",
        "agent_failed_title": "Die Antwort ist nicht angekommen",
        "agent_steps_count": "{n} Schritte",
        "agent_asks": "{agent} fragt",
        "agent_stop": "Stoppen",
        "agent_more": "Mehr",
        "agent_typing": "Denkt nach…",
        "agent_working": "Arbeitet…",
        "agent_stream_lost": "Die Verbindung ist abgebrochen. Die Antwort erscheint hier,"
        " sobald {agent} fertig ist.",
        "agent_step_running": "läuft",
        "agent_step_done": "erledigt",
        "agent_step_failed": "fehlgeschlagen",
        "agent_you": "Sie",
        "agent_on": "zu {title}",
        "agent_question_send": "Antwort senden",
        "agent_question_own": "Eigene Antwort",
        "agent_question_answered": "Beantwortet",
        "agent_back_to_app": "Zurück zur App",
        "agent_page_title": "{agent}",
        "view_used": "Verwendet: {list}",
        "view_result": "Ergebnis",
        "view_rows": "{n} Zeilen",
        "view_more": "{n} weitere in der App",
        "view_open": "In {app} öffnen",
        "view_open_item": "Öffnen",
        "view_item_failed": "Fehlgeschlagen",
        "view_job_follows": "Das aktualisiert sich hier, solange es läuft.",
        "view_follow_in_app": "Verfolgen Sie es in der App.",
        "view_failed": "Die App konnte nicht antworten: {text}",
        "view_failed_plain": "Die App konnte nicht antworten.",
        "view_loading": "Wird geladen …",
        "view_no_host": "Diese Ansicht erscheint nur im Chat.",
        "yes": "ja",
        "no": "nein",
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


def span(seconds: tuple[float, float] | None, words: Mapping[str, str] | None = None) -> str:
    """A time range in words, for ``jobs.typical``: "2–4 minutes", "about 40
    seconds", "etwa 3 Minuten"; "" without one. Seconds in tens below 90 s,
    else whole minutes (the upper end rounded up: an honest range, UX F2)."""
    if not seconds:
        return ""
    say = words or Words()
    low, high = sorted(seconds)
    if high < 90:
        a = max(10, round(low / 10) * 10)
        b = max(a, math.ceil(high / 10) * 10)
        return (
            say["span_about_seconds"].format(a=a)
            if a == b
            else say["span_seconds"].format(a=a, b=b)
        )
    a = max(1, round(low / 60))
    b = max(a, math.ceil(high / 60))
    if a == b:  # 2 or more: a range from 90 s up never rounds to one minute
        return say["span_about_minutes"].format(a=a)
    return say["span_minutes"].format(a=a, b=b)


def who(person: object) -> str:
    """A person or agent as people read them, from what the app stored
    (``platform.User.display``, an agent's ``agent:<name>``): the name part
    of an e-mail address ("anna.berg@…" → "Anna Berg"), the agent's name
    ("agent:iris" → "Iris"); anything else as it is. For showing only: keep
    comparing and storing the value itself."""
    text = " ".join(str(person or "").split())
    if text.startswith("agent:"):
        text = text.removeprefix("agent:")
    elif "@" in text and " " not in text:
        local = text.split("@", 1)[0].split("+", 1)[0]
        parts = [p for p in re.split(r"[._-]+", local) if p]
        text = " ".join(parts) if parts else text
    else:
        return text
    return " ".join(w[:1].upper() + w[1:] if w.islower() else w for w in text.split(" "))


def install(templates: Jinja2Templates, words: Mapping[str, Mapping[str, str]] | None) -> None:
    """Put ``say``, ``say_json``, ``|when``, ``|day``, ``|span`` and ``|who`` into ``templates``."""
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
    templates.env.filters["span"] = lambda seconds: span(seconds, say)
    templates.env.filters["who"] = who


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
