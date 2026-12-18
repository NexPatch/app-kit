"""The rules of a view's document (infra plan 049, D349), standard library
only: ``nexpatch-app check`` and ``check --live`` use them as well as the kit."""

from __future__ import annotations

import re
from html.parser import HTMLParser

from nexpatch_app import config as appconfig

BASE_TEMPLATE = "nexpatch/views/base.html"
_CSS_REMOTE = re.compile(r"@import|url\(\s*['\"]?(?!data:)[^)'\"\s]", re.I)
_EXTENDS = re.compile(r"\{%-?\s*extends\s+[\"']" + re.escape(BASE_TEMPLATE) + r"[\"']")


class _Document(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tokens = 0
        self.remote: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "style" and "data-np-tokens" in a:
            self.tokens += 1
        if tag == "link":
            self.remote.append(f"<link href={a.get('href')!r}>")
            return
        for key in ("src", "href", "action", "srcset", "poster", "data"):
            value = (a.get(key) or "").strip()
            if value and not value.startswith(("data:", "#", "{{")):
                self.remote.append(f"<{tag} {key}={value!r}>")


def _remote(text: str) -> list[str]:
    parser = _Document()
    parser.feed(text)
    found = [f"loads from elsewhere: {r}" for r in parser.remote]
    styles = re.findall(r"<style[^>]*>(.*?)</style>", text, flags=re.S | re.I)
    if any(_CSS_REMOTE.search(s) for s in styles):
        found.append("loads from elsewhere: a stylesheet imports or a url() names a file")
    return found


def document_problems(document: str) -> list[str]:
    """What breaks a served view: more than 512 KiB, not exactly one
    ``<style data-np-tokens>``, anything loaded from elsewhere."""
    problems = []
    size = len(document.encode("utf-8"))
    if size > appconfig.VIEW_BYTES_MAX:
        problems.append(f"{size} bytes, at most {appconfig.VIEW_BYTES_MAX}")
    parser = _Document()
    parser.feed(document)
    if parser.tokens != 1:
        problems.append(f"{parser.tokens} <style data-np-tokens> elements, not exactly one")
    return problems + _remote(document)


def template_problems(text: str) -> list[str]:
    """What breaks an app's own view template before it is rendered: it
    extends the kit's base, loads nothing from elsewhere, and is small."""
    problems = []
    if not _EXTENDS.search(text):
        problems.append(f'does not extend "{BASE_TEMPLATE}" (the bridge and the tokens are there)')
    if len(text.encode("utf-8")) > appconfig.VIEW_BYTES_MAX:
        problems.append(f"is larger than {appconfig.VIEW_BYTES_MAX} bytes")
    return problems + _remote(text)
