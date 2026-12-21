"""Health, metrics and logs of a container app (contract v2, NexPatch/infra plan 036, D249).

``platform.setup()`` wires all of this in; apps use it through ``platform``:

| Name | What |
|---|---|
| ``platform.add_check(name, fn, critical=True)`` | one more readiness check in ``/_app/health/ready`` |
| ``platform.remove_check(name)`` | takes one away again |
| ``platform.heartbeat_check(last_beat, max_age=60)`` | a check from a worker's last heartbeat |
| ``platform.metrics.counter / .gauge / .histogram`` | the app's own ``app_*`` metrics in ``/_app/metrics`` |
| ``platform.metrics.jobs()`` | ``app_jobs{state}`` and ``app_job_duration_seconds{kind,result}`` (jobs template) |
| ``platform.request_id()`` | the current request's id (also in every log line) |

The endpoints, all under the reserved prefix ``/_app/`` and never public
(apphost answers 404 for them on the public routers):

- ``GET /_app/health/live``: 200 ``{"status": "ok"}``, calls nothing;
- ``GET /_app/health/ready``: one check per need in the environment plus the
  app's own, run concurrently, cached 5 s; 200 when ``ok`` or ``degraded``,
  503 when a critical check fails (``down``);
- ``GET /_app/metrics``: Prometheus text (version 0.0.4) from the app's own
  registry.
"""

from __future__ import annotations

import asyncio
import contextvars
import datetime
import inspect
import json
import logging
import re
import sys
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import prometheus_client
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from starlette.datastructures import MutableHeaders

from nexpatch_app import config as appconfig

LIVE_PATH = appconfig.LIVE_PATH
READY_PATH = appconfig.READY_PATH
METRICS_PATH = appconfig.METRICS_PATH

# Requests under these are not counted in the request metrics nor logged.
EXCLUDED_PREFIXES = ("/_app/", "/_kit/", "/_brand/", "/static/")
UNMATCHED = "<unmatched>"
METRICS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
HTTP_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)
JOB_BUCKETS = (1, 5, 15, 30, 60, 120, 300, 600, 1800, 3600)
JOB_STATES = ("queued", "running", "needs_review", "done", "failed", "cancelled")
METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})

# The contract's own metrics: an app's metric must not take one of these names.
REQUIRED_METRICS = frozenset(
    {
        "app_info",
        "app_http_requests_total",
        "app_http_request_duration_seconds",
        "app_ready",
        "app_jobs",
        "app_job_duration_seconds",
    }
)
METRIC_NAME_RE = re.compile(r"^app_[a-z0-9_]*[a-z0-9]$")
LABEL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
CHECK_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")

READY_CACHE_SECONDS = 5.0
# One check's limit; they run concurrently, so the answer stays under 3 s.
CHECK_TIMEOUT = 2.5
DETAIL_MAX = 200

REQUEST_ID_HEADER = "X-Request-Id"
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "nexpatch_request_id", default=None
)

# No *_created series: they double the lines and nobody reads them.
prometheus_client.disable_created_metrics()


def request_id() -> str | None:
    """The id of the request being answered (``X-Request-Id``), else None."""
    return _request_id.get()


# --- metrics -----------------------------------------------------------------


@dataclass(frozen=True)
class JobMetrics:
    """The jobs template's metrics: ``state`` is ``app_jobs{state}``,
    ``duration`` is ``app_job_duration_seconds{kind,result}``."""

    state: Gauge
    duration: Histogram

    def set_counts(self, counts: Mapping[str, int]) -> None:
        """How many jobs are in each state now; states not given are 0."""
        for state in (*JOB_STATES, *(s for s in counts if s not in JOB_STATES)):
            self.state.labels(state=state).set(counts.get(state, 0))

    def observe(self, kind: str, result: str, seconds: float) -> None:
        """A finished job: its kind, its result (``done``, ``failed``, ...) and how long it ran."""
        self.duration.labels(kind=kind, result=result).observe(seconds)


class Metrics:
    """The app's metrics registry, exposed at ``/_app/metrics``.

    The contract's metrics are made here; an app adds its own with
    ``counter``, ``gauge`` and ``histogram`` (names start with ``app_``).
    Asking twice for the same name and type returns the same metric.
    """

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self._lock = threading.Lock()
        self._own: dict[str, tuple[type, tuple[str, ...], Any]] = {}
        self._jobs: JobMetrics | None = None
        self.info = Gauge(
            "app_info",
            "The app: always 1, its identity in the labels.",
            ("version", "revision", "contract", "template"),
            registry=self.registry,
        )
        self.requests = Counter(
            "app_http_requests_total",
            "HTTP requests answered, by method, route pattern and status class.",
            ("method", "route", "status"),
            registry=self.registry,
        )
        self.request_duration = Histogram(
            "app_http_request_duration_seconds",
            "How long requests took, by method and route pattern.",
            ("method", "route"),
            buckets=HTTP_BUCKETS,
            registry=self.registry,
        )
        self.ready = Gauge(
            "app_ready",
            "1 when the last readiness answer was ok or degraded, 0 when down.",
            registry=self.registry,
        )

    def set_info(self, version: str, revision: str, contract: int, template: str) -> None:
        self.info.clear()
        self.info.labels(
            version=version, revision=revision, contract=str(contract), template=template
        ).set(1)

    def _metric(self, cls: type, name: str, doc: str, labels, **kwargs) -> Any:
        labels = tuple(labels)
        if not METRIC_NAME_RE.match(name):
            raise ValueError(f"metric {name!r}: lowercase, starting with 'app_'")
        base = name.removesuffix("_total")
        if (
            name in REQUIRED_METRICS
            or base in REQUIRED_METRICS
            or f"{base}_total" in (REQUIRED_METRICS)
        ):
            raise ValueError(f"metric {name!r} is one of the contract's own")
        bad = [label for label in labels if not LABEL_NAME_RE.match(label)]
        if bad:
            raise ValueError(f"metric {name!r}: label names {bad} must be lowercase snake case")
        with self._lock:
            found = self._own.get(name)
            if found is not None:
                if found[0] is not cls or found[1] != labels:
                    raise ValueError(f"metric {name!r} exists with another type or labels")
                return found[2]
            metric = cls(name, doc, labels, registry=self.registry, **kwargs)
            self._own[name] = (cls, labels, metric)
            return metric

    def counter(self, name: str, doc: str, labels: tuple[str, ...] | list[str] = ()) -> Counter:
        """An app counter, such as ``app_offers_sent_total``."""
        return self._metric(Counter, name, doc, labels)

    def gauge(self, name: str, doc: str, labels: tuple[str, ...] | list[str] = ()) -> Gauge:
        """An app gauge, such as ``app_open_offers``."""
        return self._metric(Gauge, name, doc, labels)

    def histogram(
        self,
        name: str,
        doc: str,
        labels: tuple[str, ...] | list[str] = (),
        buckets: tuple[float, ...] | None = None,
    ) -> Histogram:
        """An app histogram, such as ``app_render_seconds`` (default buckets: the HTTP ones)."""
        return self._metric(Histogram, name, doc, labels, buckets=buckets or HTTP_BUCKETS)

    def jobs(self) -> JobMetrics:
        """The jobs template's ``app_jobs`` and ``app_job_duration_seconds``
        (made on the first call; every state starts at 0)."""
        with self._lock:
            if self._jobs is None:
                self._jobs = JobMetrics(
                    state=Gauge(
                        "app_jobs",
                        "Jobs by state.",
                        ("state",),
                        registry=self.registry,
                    ),
                    duration=Histogram(
                        "app_job_duration_seconds",
                        "How long finished jobs ran, by kind and result.",
                        ("kind", "result"),
                        buckets=JOB_BUCKETS,
                        registry=self.registry,
                    ),
                )
                self._jobs.set_counts({})
            return self._jobs

    def exposition(self) -> bytes:
        """The Prometheus text of every metric."""
        return prometheus_client.generate_latest(self.registry)


metrics = Metrics()


# --- readiness ---------------------------------------------------------------


@dataclass(frozen=True)
class _Check:
    fn: Callable[[], Any]
    critical: bool


_checks: dict[str, _Check] = {}
_checks_version = 0


def add_check(name: str, fn: Callable[[], Any], critical: bool = True) -> None:
    """Add a readiness check to ``/_app/health/ready`` (or replace one of that name).

    ``fn`` is sync or async and takes no arguments. It passes by returning
    None or True; it fails by raising or by returning a string (the detail,
    shown up to 200 characters: no secrets). A failing ``critical`` check makes
    the app ``down`` (503), any other ``degraded`` (still 200). Each check has
    2.5 s. A check named like a need (``database``) replaces the kit's own.
    """
    global _checks_version
    if not CHECK_NAME_RE.match(name):
        raise ValueError(f"check {name!r}: lowercase letters, digits and '_', up to 40")
    if not callable(fn):
        raise TypeError("fn must be callable")
    _checks[name] = _Check(fn, critical)
    _checks_version += 1


def remove_check(name: str) -> None:
    """Take away a check added with ``add_check`` (nothing if there is none)."""
    global _checks_version
    if _checks.pop(name, None) is not None:
        _checks_version += 1


def heartbeat_check(
    last_beat: Callable[[], float | None], max_age: float = 60.0
) -> Callable[[], str | None]:
    """A check that fails when a worker's last heartbeat is older than ``max_age`` s.

    ``last_beat`` returns the heartbeat's time (``time.time()``), or None
    before the first one. The jobs template registers it as ``jobs``:

        platform.add_check("jobs", platform.heartbeat_check(worker.last_beat))
    """

    def check() -> str | None:
        beat = last_beat()
        if beat is None:
            return "no worker heartbeat yet"
        age = time.time() - beat
        if age > max_age:
            return f"the worker's last heartbeat is {age:.0f} s old"
        return None

    return check


def _one_line(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= DETAIL_MAX else text[: DETAIL_MAX - 1] + "…"


# Exceptions whose message may hold addresses: only their type is shown.
_TYPE_ONLY = ("httpx.", "httpcore.", "psycopg.", "socket.", "ssl.")


def _detail(error: BaseException) -> str:
    cls = type(error)
    if cls.__module__.startswith(_TYPE_ONLY) or isinstance(error, OSError):
        return cls.__name__
    return _one_line(str(error) or cls.__name__)


async def _run_check(fn: Callable[[], Any], timeout: float) -> tuple[str | None, int]:
    """(failure detail or None, milliseconds)."""
    started = time.perf_counter()
    try:
        if inspect.iscoroutinefunction(fn):
            result = await asyncio.wait_for(fn(), timeout)
        else:
            result = await asyncio.wait_for(asyncio.to_thread(fn), timeout)
            if inspect.isawaitable(result):
                result = await asyncio.wait_for(result, timeout)
        if result is None or result is True:
            detail = None
        elif result is False:
            detail = "failed"
        else:
            detail = _one_line(str(result)) or "failed"
    except TimeoutError:
        detail = f"no answer within {timeout:g} s"
    except Exception as e:  # a check that raises has failed
        detail = _detail(e)
    return detail, round((time.perf_counter() - started) * 1000)


class Readiness:
    """What ``/_app/health/ready`` answers, for one app: ``builtin`` gives the
    need checks by name (``{name: (fn, critical)}``) from the environment."""

    def __init__(
        self,
        about: Callable[[], dict[str, Any]],
        builtin: Callable[[], dict[str, tuple[Callable[[], Any], bool]]],
        registry: Metrics,
    ) -> None:
        self._about = about
        self._builtin = builtin
        self._metrics = registry
        self._cached: tuple[float, int, dict[str, Any]] | None = None
        self._task: asyncio.Task | None = None

    async def answer(self) -> dict[str, Any]:
        cached = self._cached
        if (
            cached is not None
            and cached[1] == _checks_version
            and time.monotonic() - cached[0] < READY_CACHE_SECONDS
        ):
            return cached[2]
        loop = asyncio.get_running_loop()
        task = self._task
        if task is None or task.done() or task.get_loop() is not loop:
            task = self._task = loop.create_task(self._compute())
        # Requests that arrive while the checks run wait for the same answer.
        return await asyncio.shield(task)

    async def _compute(self) -> dict[str, Any]:
        version = _checks_version
        checks = {name: _Check(fn, critical) for name, (fn, critical) in self._builtin().items()}
        checks |= _checks
        names = sorted(checks)
        results = await asyncio.gather(
            *(_run_check(checks[name].fn, CHECK_TIMEOUT) for name in names)
        )
        status = "ok"
        answers: dict[str, dict[str, Any]] = {}
        for name, (detail, ms) in zip(names, results, strict=True):
            entry: dict[str, Any] = {"status": "ok", "ms": ms}
            if detail is not None:
                if checks[name].critical:
                    entry["status"] = "down"
                    status = "down"
                else:
                    entry["status"] = "degraded"
                    if status == "ok":
                        status = "degraded"
                entry["detail"] = detail
            answers[name] = entry
        about = self._about()
        body = {
            "status": status,
            "checks": answers,
            "version": about["version"],
            "revision": about["revision"],
            "contract": about["contract"],
            "template": about["template"],
        }
        self._metrics.ready.set(0 if status == "down" else 1)
        self._cached = (time.monotonic(), version, body)
        return body


# --- request metrics, request id and the access log --------------------------

access_log = logging.getLogger("app")


def route_of(scope: dict) -> str:
    """The matched route's path pattern (``/items/{id}``), else ``<unmatched>``."""
    route = scope.get("route")
    pattern = getattr(route, "path_format", None) or getattr(route, "path", None)
    if isinstance(pattern, str) and pattern:
        return pattern
    return UNMATCHED


class TelemetryMiddleware:
    """Pure ASGI: the request id (``X-Request-Id`` in and out), the request
    metrics and one JSON access log line per counted request (method, route
    pattern, status, duration: no path values, no query string, no body)."""

    def __init__(self, app, registry: Metrics | None = None) -> None:
        self.app = app
        self.metrics = registry or metrics

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = ""
        for key, value in scope.get("headers") or ():
            if key == b"x-request-id":
                given = value.decode("latin-1").strip()
                break
        rid = given if REQUEST_ID_RE.match(given) else uuid.uuid4().hex
        token = _request_id.set(rid)
        status = 500
        started = time.perf_counter()

        async def send_with_id(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", [])
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = rid
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            path = scope.get("path", "")
            if not path.startswith(EXCLUDED_PREFIXES):
                elapsed = time.perf_counter() - started
                method = scope.get("method", "GET").upper()
                method = method if method in METHODS else "other"
                route = route_of(scope)
                self.metrics.requests.labels(
                    method=method, route=route, status=f"{status // 100}xx"
                ).inc()
                self.metrics.request_duration.labels(method=method, route=route).observe(elapsed)
                access_log.info("%s %s %d %.0fms", method, route, status, elapsed * 1000)
            _request_id.reset(token)


# --- JSON logs ---------------------------------------------------------------


class JsonFormatter(logging.Formatter):
    """One JSON object per line: ts (RFC 3339, UTC), level, logger, msg,
    request_id (inside a request), the record's ``fields`` (a dict given as
    ``extra={"fields": ...}``: the access decisions of plan 059), exc (with an
    exception)."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.datetime.fromtimestamp(record.created, datetime.UTC)
        line: dict[str, Any] = {
            "ts": ts.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        rid = _request_id.get()
        if rid:
            line["request_id"] = rid
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            line |= {k: v for k, v in fields.items() if k not in line}
        if record.exc_info:
            line["exc"] = self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False)


_HANDLER_MARK = "_nexpatch_json"


def configure_logging(level: int = logging.INFO) -> None:
    """JSON lines on stdout for every logger, uvicorn's included; uvicorn's
    own access log is off and httpx's request lines are kept to warnings (both
    hold query strings: the middleware logs instead). Start uvicorn with
    ``log_config=None`` so it keeps this."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARK, False) or isinstance(handler.formatter, JsonFormatter):
            root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    setattr(handler, _HANDLER_MARK, True)
    root.addHandler(handler)
    if root.level == logging.NOTSET or root.level > level:
        root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    # httpx logs every request's full URL (query strings included) at info.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(max(logging.WARNING, logging.getLogger(name).level))
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
    access.disabled = True
