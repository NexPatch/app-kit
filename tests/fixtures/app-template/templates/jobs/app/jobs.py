"""The jobs template's hooks into the kit (a stand-in for app-template's queue):
its metrics and its readiness check ``jobs`` (the worker's heartbeat)."""

from __future__ import annotations

import time

from nexpatch_app import platform

JOBS = platform.metrics.jobs()
_last_beat: float | None = None


def beat() -> None:
    """The worker loop calls this on every round."""
    global _last_beat
    _last_beat = time.time()


def last_beat() -> float | None:
    return _last_beat


def register() -> None:
    platform.add_check("jobs", platform.heartbeat_check(last_beat, max_age=60))


def finished(kind: str, result: str, seconds: float) -> None:
    JOBS.observe(kind, result, seconds)
