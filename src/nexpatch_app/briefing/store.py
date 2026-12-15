"""Where a briefing app keeps cards and each person's page (infra plan 031).

``PostgresStore`` is the app's database (``needs = ["database"]``), its tables
made by ``migrate(conn)``; ``MemoryStore`` keeps everything in the process,
for tests and for running the app on a laptop without a database.

A person is their gate username (``X-Auth-Request-User``), or their e-mail
when the gate sends no username.
"""

from __future__ import annotations

import datetime
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    import psycopg

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
OWN_PREFIX = "own:"


def migrate(conn: psycopg.Connection) -> list[str]:
    """Apply the engine's migrations (names ``NNNN_briefing_*.sql``) through
    the kit's ``db.migrate``: recorded in the app's ``schema_migrations`` next
    to the app's own, under the same advisory lock."""
    from nexpatch_app import db

    return db.migrate(conn, MIGRATIONS_DIR)


class Store(Protocol):
    def put_card(self, slot: str, day: datetime.date, card: dict, run: str) -> None: ...

    def cards(self, day: datetime.date) -> dict[str, dict]: ...

    def prefs(self, person: str) -> dict[str, dict]: ...

    def set_pref(self, person: str, slot: str, **changes: object) -> None: ...

    def set_positions(self, person: str, order: list[str]) -> None: ...

    def ticks(self, person: str, day: datetime.date) -> set[tuple[str, int]]: ...

    def tick(self, person: str, slot: str, day: datetime.date, item: int, on: bool) -> None: ...

    def own_items(self, person: str) -> list[dict]: ...

    def add_own_item(self, person: str, text: str, days: list[str]) -> int: ...

    def delete_own_item(self, person: str, item_id: int) -> None: ...


PREF_DEFAULT = {"pinned": False, "hidden": False, "position": None}


class MemoryStore:
    """Everything in this process: gone at restart."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cards: dict[tuple[str, datetime.date], dict] = {}
        self._prefs: dict[tuple[str, str], dict] = {}
        self._ticks: set[tuple[str, str, datetime.date, int]] = set()
        self._own: dict[int, dict] = {}
        self._next = 1

    def put_card(self, slot, day, card, run):
        with self._lock:
            self._cards[(slot, day)] = {
                **card,
                "run": run,
                "delivered_at": datetime.datetime.now(datetime.UTC),
            }

    def cards(self, day):
        with self._lock:
            return {s: dict(c) for (s, d), c in self._cards.items() if d == day}

    def prefs(self, person):
        with self._lock:
            return {s: dict(p) for (who, s), p in self._prefs.items() if who == person}

    def set_pref(self, person, slot, **changes):
        with self._lock:
            pref = self._prefs.setdefault((person, slot), dict(PREF_DEFAULT))
            pref.update({k: v for k, v in changes.items() if k in PREF_DEFAULT})

    def set_positions(self, person, order):
        for n, slot in enumerate(order):
            self.set_pref(person, slot, position=n)

    def ticks(self, person, day):
        with self._lock:
            return {(s, i) for (who, s, d, i) in self._ticks if who == person and d == day}

    def tick(self, person, slot, day, item, on):
        with self._lock:
            key = (person, slot, day, item)
            if on:
                self._ticks.add(key)
            else:
                self._ticks.discard(key)

    def own_items(self, person):
        with self._lock:
            return [
                {"id": i, "text": o["text"], "days": list(o["days"])}
                for i, o in sorted(self._own.items())
                if o["person"] == person
            ]

    def add_own_item(self, person, text, days):
        with self._lock:
            item_id = self._next
            self._next += 1
            self._own[item_id] = {"person": person, "text": text, "days": list(days)}
            return item_id

    def delete_own_item(self, person, item_id):
        with self._lock:
            if self._own.get(item_id, {}).get("person") == person:
                del self._own[item_id]


class PostgresStore:
    """The app's own database, through ``platform.connect()`` (or ``connect``)."""

    def __init__(self, connect=None) -> None:
        if connect is None:
            from nexpatch_app import platform

            connect = platform.connect
        self._connect = connect

    def put_card(self, slot, day, card, run):
        from psycopg.types.json import Jsonb

        with self._connect() as conn:
            conn.execute(
                "INSERT INTO briefing_cards (slot, day, title, summary, items, sources, run, delivered_at)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, now())"
                " ON CONFLICT (slot, day) DO UPDATE SET title = EXCLUDED.title,"
                " summary = EXCLUDED.summary, items = EXCLUDED.items,"
                " sources = EXCLUDED.sources, run = EXCLUDED.run, delivered_at = now()",
                (
                    slot,
                    day,
                    card["title"],
                    card["summary"],
                    Jsonb(card["items"]),
                    Jsonb(card["sources"]),
                    run,
                ),
            )

    def cards(self, day):
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT slot, title, summary, items, sources, run, delivered_at"
                " FROM briefing_cards WHERE day = %s",
                (day,),
            ).fetchall()
        return {
            r[0]: {
                "title": r[1],
                "summary": r[2],
                "items": r[3],
                "sources": r[4],
                "run": r[5],
                "delivered_at": r[6],
            }
            for r in rows
        }

    def prefs(self, person):
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT slot, pinned, hidden, position FROM briefing_prefs WHERE person = %s",
                (person,),
            ).fetchall()
        return {r[0]: {"pinned": r[1], "hidden": r[2], "position": r[3]} for r in rows}

    def set_pref(self, person, slot, **changes):
        changes = {k: v for k, v in changes.items() if k in PREF_DEFAULT}
        if not changes:
            return
        columns = list(changes)
        # Column names come from PREF_DEFAULT's fixed keys, never from input.
        sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns)
        with self._connect() as conn:
            conn.execute(
                f"INSERT INTO briefing_prefs (person, slot, {', '.join(columns)})"  # noqa: S608
                f" VALUES (%s, %s, {', '.join(['%s'] * len(columns))})"
                f" ON CONFLICT (person, slot) DO UPDATE SET {sets}",
                (person, slot, *changes.values()),
            )

    def set_positions(self, person, order):
        with self._connect() as conn:
            for n, slot in enumerate(order):
                conn.execute(
                    "INSERT INTO briefing_prefs (person, slot, position) VALUES (%s, %s, %s)"
                    " ON CONFLICT (person, slot) DO UPDATE SET position = EXCLUDED.position",
                    (person, slot, n),
                )

    def ticks(self, person, day):
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT slot, item FROM briefing_ticks WHERE person = %s AND day = %s",
                (person, day),
            ).fetchall()
        return {(r[0], r[1]) for r in rows}

    def tick(self, person, slot, day, item, on):
        with self._connect() as conn:
            if on:
                conn.execute(
                    "INSERT INTO briefing_ticks (person, slot, day, item) VALUES (%s, %s, %s, %s)"
                    " ON CONFLICT DO NOTHING",
                    (person, slot, day, item),
                )
            else:
                conn.execute(
                    "DELETE FROM briefing_ticks WHERE person = %s AND slot = %s AND day = %s AND item = %s",
                    (person, slot, day, item),
                )

    def own_items(self, person):
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, text, days FROM briefing_own_items WHERE person = %s ORDER BY id",
                (person,),
            ).fetchall()
        return [{"id": r[0], "text": r[1], "days": list(r[2])} for r in rows]

    def add_own_item(self, person, text, days):
        with self._connect() as conn:
            row = conn.execute(
                "INSERT INTO briefing_own_items (person, text, days) VALUES (%s, %s, %s) RETURNING id",
                (person, text, list(days)),
            ).fetchone()
        return row[0]

    def delete_own_item(self, person, item_id):
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM briefing_own_items WHERE id = %s AND person = %s", (item_id, person)
            )
