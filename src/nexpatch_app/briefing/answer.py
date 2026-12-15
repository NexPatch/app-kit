"""An agent's answer as a card (infra plan 031, D218). Standard library only.

The answer is one JSON object, alone or in a ```` ```json ```` fence (the
last such fence wins: an agent may think aloud first):

    {"title": str <= 120, "summary": Markdown <= 4000,
     "items": [{"text": <= 300, "url": https URL or null, "todo": bool}] <= 30,
     "sources": [str <= 200] <= 20}

``items`` and ``sources`` may be left out (empty). Keys the format does not
name are ignored: they are not stored, and refusing them would only cost the
model a retry. Anything else that does not fit raises AnswerError, which the
card endpoint answers with 422 ``shape``.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

TITLE_MAX = 120
SUMMARY_MAX = 4000
ITEMS_MAX = 30
ITEM_TEXT_MAX = 300
URL_MAX = 2000
SOURCES_MAX = 20
SOURCE_MAX = 200
FENCE_RE = re.compile(r"```json[ \t]*\n(.*?)\n[ \t]*```", re.S | re.I)


class AnswerError(ValueError):
    """The answer does not fit the card format."""


def extract(text: str) -> dict:
    """The JSON object in ``text``: the whole text, or the last ```json fence."""
    if not isinstance(text, str) or not text.strip():
        raise AnswerError("the answer is empty")
    candidates = [text.strip()]
    fences = FENCE_RE.findall(text)
    if fences:
        candidates = [fences[-1].strip()]
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
        raise AnswerError("the answer's JSON is not an object")
    raise AnswerError("no JSON object found: send it alone or in a ```json fence")


def https_url(value: object, where: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > URL_MAX or re.search(r"\s", value):
        raise AnswerError(f"{where}: url must be an https URL or null")
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.netloc:
        raise AnswerError(f"{where}: url must start with https://")
    return value


def _str(value: object, where: str, limit: int, *, required: bool = True) -> str:
    if not isinstance(value, str):
        raise AnswerError(f"{where} must be a string")
    value = value.strip()
    if required and not value:
        raise AnswerError(f"{where} is empty")
    if len(value) > limit:
        raise AnswerError(f"{where} is longer than {limit} characters")
    return value


def validate(data: dict) -> dict:
    """The card from the answer's object: title, summary, items, sources."""
    title = _str(data.get("title"), "title", TITLE_MAX)
    if "\n" in title:
        raise AnswerError("title must be one line")
    summary = _str(data.get("summary", ""), "summary", SUMMARY_MAX, required=False)

    items_in = data.get("items", [])
    if items_in is None:
        items_in = []
    if not isinstance(items_in, list):
        raise AnswerError("items must be a list")
    if len(items_in) > ITEMS_MAX:
        raise AnswerError(f"more than {ITEMS_MAX} items")
    items = []
    for n, item in enumerate(items_in, 1):
        where = f"item {n}"
        if not isinstance(item, dict):
            raise AnswerError(f"{where} must be an object")
        todo = item.get("todo", False)
        if not isinstance(todo, bool):
            raise AnswerError(f"{where}: todo must be true or false")
        items.append(
            {
                "text": _str(item.get("text"), f"{where}: text", ITEM_TEXT_MAX),
                "url": https_url(item.get("url"), where),
                "todo": todo,
            }
        )

    sources_in = data.get("sources", [])
    if sources_in is None:
        sources_in = []
    if not isinstance(sources_in, list):
        raise AnswerError("sources must be a list")
    if len(sources_in) > SOURCES_MAX:
        raise AnswerError(f"more than {SOURCES_MAX} sources")
    sources = [_str(s, f"source {n}", SOURCE_MAX) for n, s in enumerate(sources_in, 1)]

    return {"title": title, "summary": summary, "items": items, "sources": sources}


def parse(text: str) -> dict:
    """``validate(extract(text))``: the card in an agent's answer, or AnswerError."""
    return validate(extract(text))
