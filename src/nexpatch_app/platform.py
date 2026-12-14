"""What the platform gives a container app, in one place.

apphost (NexPatch/infra plan 023) starts the app with environment variables
and files; the gate in front of it adds who is signed in as request headers.
Use these helpers instead of reading either directly.

| Helper | Needs (app.toml) | Reads |
|---|---|---|
| ``setup(app)`` | – | adds ``/healthz``, ``/.well-known/nexpatch-app``, ``/_kit/``, ``/_brand/`` and the security headers |
| ``current_user(request)`` | – | ``X-Auth-Request-User``, ``-Email``, ``-Groups`` |
| ``database_url()``, ``connect()`` | ``database`` | the file ``DATABASE_URL_FILE`` names |
| ``data_dir()`` | ``volume`` | ``DATA_DIR`` |
| ``llm_chat(messages)`` | ``model`` | ``LLM_BASE_URL``, ``LLM_API_KEY_FILE``, ``LLM_MODEL`` |
| ``read_form(request)`` | – | a posted HTML form (no python-multipart needed) |

Needs the ``web`` extra: ``nexpatch-app[web]``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from nexpatch_app import config as appconfig
from nexpatch_app.design import BRAND_DIR, BRAND_PATH, KIT_DIR, KIT_PATH

if TYPE_CHECKING:
    import psycopg

# Which variables each need brings (plan 023's contract, section 3).
NEED_VARIABLES = {
    "database": ("DATABASE_URL_FILE",),
    "volume": ("DATA_DIR",),
    "model": ("LLM_BASE_URL", "LLM_API_KEY_FILE", "LLM_MODEL"),
}

FORM_LIMIT = 64 * 1024
WELL_KNOWN = "/.well-known/nexpatch-app"

# Everything a page loads comes from the app itself: no CDN, no outside fonts.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
        "font-src 'self'; form-action 'self'; frame-ancestors 'self'; base-uri 'none'; "
        "object-src 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


class PlatformError(RuntimeError):
    """Something the platform should give the app is missing."""


# --- the app's own routes ------------------------------------------------------


def setup(
    app: FastAPI,
    *,
    config: appconfig.AppConfig | None = None,
    security_headers: bool = True,
) -> None:
    """Give a FastAPI app what every NexPatch app has:

    - the health path from app.toml (``/healthz``), answering ``{"status": "ok"}``;
    - ``/.well-known/nexpatch-app``: contract, id, name, owner, kind, version, revision;
    - the design kit's files under ``/_kit/`` (``design.templates()`` links them);
    - the fallback brand under ``/_brand/`` (tokens.css, logos), generated from
      NexPatch's brand: in production apphost answers ``/_brand/`` with the
      installation's brand kit before a request reaches the app;
    - the security headers above on every answer (unless the app sets its own).

    Call it once, right after ``app = FastAPI(...)``; ``config`` defaults to app.toml.
    """
    config = config or appconfig.load()

    async def healthz() -> dict[str, str]:
        """apphost switches traffic to a new version once this answers 200."""
        return {"status": "ok"}

    async def well_known() -> JSONResponse:
        return JSONResponse(about(config))

    app.add_api_route(config.health, healthz, methods=["GET"], include_in_schema=False)
    app.add_api_route(WELL_KNOWN, well_known, methods=["GET"], include_in_schema=False)
    app.mount(KIT_PATH, StaticFiles(directory=KIT_DIR), name="nexpatch-kit")
    app.mount(BRAND_PATH, StaticFiles(directory=BRAND_DIR), name="nexpatch-brand")

    if security_headers:

        @app.middleware("http")
        async def _security_headers(request: Request, call_next):
            response = await call_next(request)
            for key, value in SECURITY_HEADERS.items():
                response.headers.setdefault(key, value)
            return response


def about(config: appconfig.AppConfig | None = None) -> dict[str, object]:
    """What ``/.well-known/nexpatch-app`` answers. Version and revision come from
    the image (``APP_VERSION``, ``APP_REVISION``, set by the Dockerfile)."""
    config = config or appconfig.load()
    return {
        "contract": config.contract,
        "id": config.id,
        "name": config.name,
        "owner": config.owner,
        "kind": config.kind,
        "design": config.design,
        "version": os.environ.get("APP_VERSION") or "0.0.0",
        "revision": os.environ.get("APP_REVISION") or "unknown",
    }


# --- who is signed in --------------------------------------------------------


@dataclass(frozen=True)
class User:
    """The signed-in person, as the gate tells the app."""

    name: str
    email: str
    groups: tuple[str, ...]

    @property
    def display(self) -> str:
        return self.email or self.name

    @property
    def initials(self) -> str:
        """Up to two letters for the top bar's avatar."""
        base = (self.email.split("@")[0] if self.email else self.name) or "?"
        parts = [p for p in base.replace("_", ".").replace("-", ".").split(".") if p]
        letters = "".join(p[0] for p in parts[:2]) if len(parts) > 1 else base[:2]
        return letters.upper()


def current_user(request: Request) -> User | None:
    """The signed-in person, or None on a public path (and when run locally).

    Traefik removes these headers from what the browser sends, then the gate
    sets them: they can be trusted behind apphost, and only there.
    """
    name = request.headers.get("x-auth-request-user", "").strip()
    email = request.headers.get("x-auth-request-email", "").strip()
    if not name and not email:
        return None
    groups = request.headers.get("x-auth-request-groups", "")
    return User(
        name=name,
        email=email,
        groups=tuple(g.strip() for g in groups.split(",") if g.strip()),
    )


def require_user(request: Request) -> User:
    """``current_user``, or 401 when nobody is signed in (a FastAPI dependency)."""
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Sign-in required")
    return user


# --- environment -------------------------------------------------------------


def app_name() -> str:
    return os.environ.get("APP_NAME") or appconfig.load().name


def _env(name: str, need: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise PlatformError(
            f'{name} is not set: the app has no "{need}". Add "{need}" to needs in app.toml; '
            "a person grants it in the installation's site.toml."
        )
    return value


def _secret_file(name: str, need: str) -> str:
    path = Path(_env(name, need))
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError as e:
        raise PlatformError(f"{name}: cannot read {path}: {e.strerror}") from None
    if not value:
        raise PlatformError(f"{name}: {path} is empty")
    return value


def check_environment(needs: tuple[str, ...] | list[str]) -> None:
    """Fail at start, naming the variable, when a need's variables are missing."""
    missing = [var for need in needs for var in NEED_VARIABLES[need] if not os.environ.get(var)]
    if missing:
        raise PlatformError(
            "missing environment for app.toml needs: " + ", ".join(missing) + " (.env.example)"
        )
    for need in needs:
        for var in NEED_VARIABLES[need]:
            if var.endswith("_FILE"):
                _secret_file(var, need)


# --- database ----------------------------------------------------------------


def has_database() -> bool:
    return bool(os.environ.get("DATABASE_URL_FILE"))


def database_url() -> str:
    """The app's own Postgres database, from the file ``DATABASE_URL_FILE`` names."""
    return _secret_file("DATABASE_URL_FILE", "database")


def connect() -> psycopg.Connection:
    """A new connection to the app's database. Use it as a context manager:

        with platform.connect() as conn:
            rows = conn.execute("SELECT ... WHERE id = %s", (item_id,)).fetchall()

    Leaving the ``with`` block commits (or rolls back on an exception) and closes.
    """
    import psycopg

    return psycopg.connect(database_url())


# --- volume ------------------------------------------------------------------


def data_dir() -> Path:
    """The app's persistent folder (``/data``); everything else but /tmp is read-only."""
    return Path(_env("DATA_DIR", "volume"))


# --- model -------------------------------------------------------------------


class ModelError(RuntimeError):
    """The model did not answer."""


async def llm_chat(
    messages: list[dict[str, str]],
    *,
    max_tokens: int | None = None,
    temperature: float | None = None,
    timeout: float = 120.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """Ask the company model (OpenAI-compatible chat completions) and return its answer.

        answer = await platform.llm_chat([
            {"role": "system", "content": "Answer in one sentence."},
            {"role": "user", "content": question},
        ])

    The model is reached only through the platform's relay (``LLM_BASE_URL``);
    the app has no other way out. ``transport`` is for tests.
    """
    base = _env("LLM_BASE_URL", "model").rstrip("/")
    key = _secret_file("LLM_API_KEY_FILE", "model")
    body: dict = {"model": _env("LLM_MODEL", "model"), "messages": messages}
    if max_tokens is not None:
        body["max_tokens"] = max_tokens
    if temperature is not None:
        body["temperature"] = temperature

    async with httpx.AsyncClient(transport=transport, timeout=timeout, trust_env=False) as client:
        try:
            response = await client.post(
                f"{base}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {key}"},
            )
        except httpx.HTTPError as e:
            raise ModelError(f"the model could not be reached: {type(e).__name__}") from None
    if response.status_code != 200:
        raise ModelError(f"the model answered {response.status_code}")
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ModelError("the model's answer had an unexpected shape") from None
    return (content or "").strip()


# --- forms -------------------------------------------------------------------


async def read_form(request: Request) -> dict[str, str]:
    """A posted HTML form (``application/x-www-form-urlencoded``) as a dict.

    Refuses a post from another site (its ``Origin`` is not this app's), a body
    over 64 KiB and other content types. One value per field: the first.
    """
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host", ""):
        raise HTTPException(status_code=403, detail="Cross-site form post refused")
    content_type = request.headers.get("content-type", "").split(";")[0].strip()
    if content_type != "application/x-www-form-urlencoded":
        raise HTTPException(status_code=415, detail="Send an HTML form")
    body = await request.body()
    if len(body) > FORM_LIMIT:
        raise HTTPException(status_code=413, detail="Form too large")
    fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
    return {key: values[0] for key, values in fields.items()}
