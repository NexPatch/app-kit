"""A department's fixed week: ``week.toml`` in a briefing app (infra plan 031,
D215). Standard library only.

    department = "dev"                 # the Keycloak group whose members see the cards

    [delivery]
    token_sha256 = ["<64 hex>"]        # the briefings stack's token, as its SHA-256

    [[slot]]
    id = "security-review"             # a-z, 0-9, -: the card's and the run's key
    title = "Weekly security review"
    days = ["mon"]
    time = "07:30"                     # Europe/Berlin; 08:00 if left out
    agent = "Otto"                     # an agent in AgenticOS
    for = ["dev"]                      # groups that see the card (default: department)
    prompt = "..."

The days and the time follow the briefings stack's rule (infra
stacks/briefings, ``briefings.toml``). Unknown keys are refused, so a typo
does not silently drop a slot.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_TIME = "08:00"
SLOT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
GROUP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,62}$")
TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
TITLE_MAX = 120
PROMPT_MAX = 8000
TOP_KEYS = {"department", "delivery", "slot"}
DELIVERY_KEYS = {"token_sha256"}
SLOT_KEYS = {"id", "title", "days", "time", "agent", "for", "prompt"}

# What the engine appends to every slot's prompt, so the briefings stack sends
# it unchanged and the answer fits a card (plan 031, "The answer format").
ANSWER_FORMAT = """

---
Antworte am Ende mit genau einem JSON-Objekt, allein oder in einem ```json-Block,
ohne weiteren Text danach. Es wird als Karte auf der Tagesseite des Teams gezeigt:

{"title": "…", "summary": "…", "items": [{"text": "…", "url": "https://…", "todo": true}], "sources": ["…"]}

- title: eine Zeile, höchstens 120 Zeichen.
- summary: kurzes Markdown (Listen, **fett**, *kursiv*, `Code`, Links), höchstens 4000 Zeichen.
- items: höchstens 30 Punkte, je höchstens 300 Zeichen; url ist ein https-Link oder null;
  todo ist true, wenn jemand etwas tun muss. Aufgaben werden in Nexana verfolgt: verlinke
  die Nexana-Aufgabe in url (lege sie an, wenn du das darfst).
- sources: höchstens 20 Quellen, die du benutzt hast, je höchstens 200 Zeichen.
"""


class WeekError(ValueError):
    """week.toml is not as plan 031 describes."""


@dataclass(frozen=True)
class Slot:
    id: str
    title: str
    days: tuple[str, ...]
    time: str
    agent: str
    groups: tuple[str, ...]
    prompt: str

    @property
    def full_prompt(self) -> str:
        """The prompt the agent gets: the slot's, then the answer format."""
        return self.prompt.rstrip() + ANSWER_FORMAT

    def runs_on(self, day: str) -> bool:
        return day in self.days

    def visible_to(self, groups: tuple[str, ...] | list[str] | set[str]) -> bool:
        """A person sees the slot when one of their groups is in its ``for``.
        Keycloak may send a group as a path (``/dev``): the slash is ignored."""
        mine = {g.strip().lstrip("/") for g in groups}
        return bool(mine & set(self.groups))

    def as_json(self) -> dict[str, object]:
        """The slot in ``GET /_briefing/schedule``."""
        return {
            "id": self.id,
            "title": self.title,
            "days": list(self.days),
            "time": self.time,
            "agent": self.agent,
            "for": list(self.groups),
            "prompt": self.full_prompt,
        }


@dataclass(frozen=True)
class Week:
    department: str
    token_sha256: tuple[str, ...]
    slots: tuple[Slot, ...]

    def slot(self, slot_id: str) -> Slot | None:
        return next((s for s in self.slots if s.id == slot_id), None)

    def on(self, day: str) -> list[Slot]:
        """The slots of ``day`` (mon … sun), by time."""
        return sorted((s for s in self.slots if s.runs_on(day)), key=lambda s: (s.time, s.id))


def _text(value: object, where: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WeekError(f"{where} must be a non-empty string")
    if len(value) > limit:
        raise WeekError(f"{where} is longer than {limit} characters")
    return value.strip()


def _unknown(data: dict, allowed: set[str], where: str) -> None:
    extra = sorted(set(data) - allowed)
    if extra:
        raise WeekError(f"{where}: unknown keys {extra} (allowed: {sorted(allowed)})")


def _group(value: object, where: str) -> str:
    if not isinstance(value, str) or not GROUP_RE.match(value):
        raise WeekError(f"{where} must be a Keycloak group name, not {value!r}")
    return value


def parse(data: dict) -> Week:
    """A Week from week.toml's data; WeekError naming the first problem."""
    if not isinstance(data, dict):
        raise WeekError("week.toml must be a table")
    _unknown(data, TOP_KEYS, "week.toml")
    department = _group(data.get("department"), "department")

    delivery = data.get("delivery", {})
    if not isinstance(delivery, dict):
        raise WeekError("[delivery] must be a table")
    _unknown(delivery, DELIVERY_KEYS, "[delivery]")
    hashes = delivery.get("token_sha256", [])
    if isinstance(hashes, str):
        hashes = [hashes]
    if not isinstance(hashes, list):
        raise WeekError("[delivery] token_sha256 must be a list of SHA-256 hex strings")
    for h in hashes:
        if not isinstance(h, str) or not SHA256_RE.match(h):
            raise WeekError(
                "[delivery] token_sha256: each entry is 64 lowercase hex characters "
                "(the fingerprint `brief check` prints)"
            )

    raw_slots = data.get("slot", [])
    if not isinstance(raw_slots, list):
        raise WeekError("[[slot]] must be an array of tables")
    slots: list[Slot] = []
    seen: set[str] = set()
    for n, raw in enumerate(raw_slots, 1):
        if not isinstance(raw, dict):
            raise WeekError(f"slot {n} must be a table")
        sid = raw.get("id")
        if not isinstance(sid, str) or not SLOT_ID_RE.match(sid):
            raise WeekError(
                f"slot {n}: id must be 1-40 of a-z, 0-9 and -, starting with a letter or digit"
            )
        where = f"slot {sid!r}"
        _unknown(raw, SLOT_KEYS, where)
        if sid in seen:
            raise WeekError(f"{where} twice")
        seen.add(sid)
        days = raw.get("days")
        if not isinstance(days, list) or not days:
            raise WeekError(f"{where}: days must be a non-empty list (mon … sun)")
        bad = [d for d in days if d not in DAYS]
        if bad:
            raise WeekError(f"{where}: unknown days {bad} (mon … sun)")
        time = raw.get("time", DEFAULT_TIME)
        if not isinstance(time, str) or not TIME_RE.match(time):
            raise WeekError(f'{where}: time must be HH:MM, like "07:30"')
        groups = raw.get("for", [department])
        if isinstance(groups, str):
            groups = [groups]
        if not isinstance(groups, list) or not groups:
            raise WeekError(f"{where}: for must be a non-empty list of groups")
        slots.append(
            Slot(
                id=sid,
                title=_text(raw.get("title"), f"{where}: title", TITLE_MAX),
                days=tuple(d for d in DAYS if d in days),
                time=time,
                agent=_text(raw.get("agent"), f"{where}: agent", 100),
                groups=tuple(_group(g, f"{where}: for") for g in groups),
                prompt=_text(raw.get("prompt"), f"{where}: prompt", PROMPT_MAX),
            )
        )
    return Week(department=department, token_sha256=tuple(hashes), slots=tuple(slots))


def load(path: Path | str = "week.toml") -> Week:
    """Read and check week.toml."""
    path = Path(path)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise WeekError(f"{path} not found") from None
    except tomllib.TOMLDecodeError as e:
        raise WeekError(f"{path}: {e}") from None
    try:
        return parse(data)
    except WeekError as e:
        raise WeekError(f"{path}: {e}") from None
