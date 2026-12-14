"""The send button of static apps (infra plan 030, part C; D211).

The button is ``send.js`` in the design kit (``/_kit/send.js``; ``nexpatch-app
bundle`` inlines it). It has two ways to deliver what the page collected:

| Page | How | Who confirms |
|---|---|---|
| AgenticOS page, signed-in members (``audience = "members"``) | ``agenticos.run("Senden", {app: "<id>", data: "<JSON>"})`` starts the shared workflow **App-Ergebnis senden** | the viewer, in AgenticOS' dialog |
| public page (``audience = "public"``, the form has ``data-audience="public"``) | ``agenticos.submit({app, data: "<JSON>"})`` to the page's declared form, **App-Ergebnis senden (öffentlich)** | the visitor, by pressing the button |
| neither can send (or AgenticOS refuses with ``unavailable``), with ``data-form-url`` | opens that Form trigger link with each value as a query parameter of the same name, plus ``app`` | the visitor, on the form page |

The workflow takes the recipient from its registry (the AgenticOS table
**Apps**: id, owner, recipient, fields), never from the page, and checks
``data`` against the app's ``fields`` schema. It is built on the AgenticOS
side, not here.

``form_link`` builds the same link as ``send.js``, for tests and for tools
that prepare a link on the server.
"""

from __future__ import annotations

import json
from urllib.parse import urlencode, urlsplit, urlunsplit

from nexpatch_app.config import ID_RE

ACTION = "Senden"
MAX_URL = 4000


class SendError(ValueError):
    """The values cannot be sent this way."""


def payload(app_id: str, data: dict) -> dict:
    """What ``agenticos.run(ACTION, ...)`` and ``agenticos.submit(...)`` receive:
    ``data`` as JSON text, the send workflows' text field."""
    if not ID_RE.match(app_id or ""):
        raise SendError(f"app id {app_id!r} is not an app id")
    return {"app": app_id, "data": json.dumps(data, ensure_ascii=False)}


def form_link(form_url: str, app_id: str, data: dict) -> str:
    """The Form trigger link with ``app`` and every value as a query parameter.
    Values that are not text are sent as JSON; ``None`` is left out."""
    if not ID_RE.match(app_id or ""):
        raise SendError(f"app id {app_id!r} is not an app id")
    parts = urlsplit(form_url)
    if parts.scheme != "https":
        raise SendError("the form link must be https")
    params = {"app": app_id}
    for key, value in data.items():
        if value is None:
            continue
        params[key] = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    query = "&".join(q for q in (parts.query, urlencode(params)) if q)
    link = urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))
    if len(link) > MAX_URL:
        raise SendError(f"too much to send through a link ({len(link)} characters)")
    return link
