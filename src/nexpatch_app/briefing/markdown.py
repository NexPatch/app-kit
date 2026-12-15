"""The small, safe Markdown of a card's summary, as HTML. Standard library only.

Everything is escaped first, so an answer can never carry its own HTML; then
a fixed subset is turned into tags: bullet and numbered lists, a heading as a
bold line, paragraphs, ``code``, **bold**, *italics* and links to https
addresses only. Anything else stays as text.
"""

from __future__ import annotations

import html
import re

INLINE = [
    (re.compile(r"`([^`]+)`"), r"<code>\1</code>"),
    (re.compile(r"\*\*(.+?)\*\*"), r"<strong>\1</strong>"),
    (re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])"), r"<em>\1</em>"),
    # Escaped text holds no quote or angle bracket, so the address cannot leave
    # the attribute; only https.
    (
        re.compile(r"\[([^\]]+)\]\((https://[^)\s\"'<>]+)\)"),
        r'<a href="\2" rel="noopener noreferrer">\1</a>',
    ),
]


def inline(text: str) -> str:
    out = html.escape(text, quote=True)
    for pattern, repl in INLINE:
        out = pattern.sub(repl, out)
    return out


def to_html(markdown: str) -> str:
    """The summary as HTML (a string; templates mark it safe)."""
    out: list[str] = []
    lst: str | None = None
    for line in (markdown or "").splitlines():
        bullet = re.match(r"^\s*([-*]|\d+\.)\s+(.*)$", line)
        kind = None if not bullet else ("ol" if bullet.group(1)[0].isdigit() else "ul")
        if lst and kind != lst:
            out.append(f"</{lst}>")
            lst = None
        if bullet:
            if not lst:
                out.append(f"<{kind}>")
                lst = kind
            out.append(f"<li>{inline(bullet.group(2))}</li>")
        elif m := re.match(r"^#{1,6}\s+(.*)$", line):
            out.append(f"<p><strong>{inline(m.group(1).strip('* '))}</strong></p>")
        elif line.strip():
            out.append(f"<p>{inline(line.strip())}</p>")
    if lst:
        out.append(f"</{lst}>")
    return "".join(out)
