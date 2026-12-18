"""Files between an AgenticOS sandbox and the app (NexPatch/infra plan 054,
D382): by reference, never through the model.

An app opts in with one or both helpers and lists the tools in app.toml's
``[[provides]]`` (``effect = "change"`` for ``receive_file``, ``"read"`` for
``send_file``):

| Helper | Tool | What the agent gets |
|---|---|---|
| ``receive(on_file, types=..., max_bytes=...)`` | ``receive_file`` | a one-use slot to upload one file to: ``{slot, url, expires, max_bytes, types, how}`` |
| ``send(resolve)`` | ``send_file`` | a one-use slot to download one of the app's files from: ``{slot, url, expires, name, bytes, sha256, how}`` |

The sandbox then runs the command in ``how``: ``curl -fsS -T <file> "<url>?name=<file>"``
or ``curl -fsS -o <file> <url>``. apphost's bridge (``http://handoff:8092``,
``HANDOFF_URL``) and relay stream it to ``/_app/handoff/<token>``, which only
the relay reaches (apphost's router keeps every ``/_app/`` path private).

    def take(file: handoff.Received) -> dict:
        item = library.add(file.path, file.name, file.type, by=file.user or file.caller)
        return {"item": str(item)}          # goes back to the agent as "ref"

    handoff.receive(take, types=("image/*", "video/mp4"), max_bytes=300 * 1024 * 1024)

    def give(ref: str, call: platform.ToolCall) -> handoff.Outgoing:
        item = library.get(ref) or raise platform.ToolError("no such item", 404)
        return handoff.Outgoing(item.path, item.name, item.type)

    handoff.send(give)

A slot lasts SLOT_SECONDS (15 minutes), takes or gives one file and is used
once. An upload is checked against the slot's size while it streams in and
its type is read from its first bytes, never from its name or the header;
a type the slot does not allow is refused (415) and deleted. ``on_file``
must move or copy the file out of ``file.path``: what is left there is
deleted after it returns. Slots live on the app's volume
(``DATA_DIR/handoff/``); expired ones go at the next call. Needs ``volume``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from nexpatch_app import tools as _tools

log = logging.getLogger("nexpatch_app.handoff")

HANDOFF_PATH = "/_app/handoff"
DEFAULT_URL = "http://handoff:8092"
SLOT_SECONDS = 15 * 60
MAX_BYTES = 512 * 1024 * 1024
CHUNK = 64 * 1024
KEEP_AFTER = 3600  # a used or expired slot's record, for "used" instead of "unknown"
TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
TYPE = re.compile(r"^[a-z]+/(\*|[a-z0-9][a-z0-9.+-]{0,63})$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
RECEIVE = "receive_file"
SEND = "send_file"


# --- what the app gets and gives --------------------------------------------------


@dataclass(frozen=True)
class Received:
    """A file that came in. ``path`` is a temporary file on the volume: move
    or copy it in ``on_file``; it is deleted afterwards."""

    path: Path
    name: str
    bytes: int
    sha256: str
    type: str
    purpose: str
    caller: str
    user: str
    email: str


@dataclass(frozen=True)
class Outgoing:
    """A file the app gives: its path (on the volume, there for 15 minutes),
    the name the sandbox sees and, optionally, its type (else read from it)."""

    path: Path
    name: str
    type: str = ""


class ReceiveIn(BaseModel):
    purpose: str = Field(
        min_length=1, max_length=200, description="what the file is for, in a few words"
    )
    types: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="the types you will send, e.g. image/png; empty: any the app takes",
    )
    max_bytes: int | None = Field(
        default=None, ge=1, le=MAX_BYTES, description="the file's size at most; empty: the app's"
    )


class ReceiveOut(BaseModel):
    slot: str
    url: str
    expires: str
    max_bytes: int
    types: list[str]
    how: str


class SendIn(BaseModel):
    ref: str = Field(min_length=1, max_length=200, description="which file, as the app names it")


class SendOut(BaseModel):
    slot: str
    url: str
    expires: str
    name: str
    bytes: int
    sha256: str
    how: str


@dataclass(frozen=True)
class _Receiving:
    on_file: Callable[[Received], Any]
    types: tuple[str, ...]
    max_bytes: int


_receiving: dict[str, _Receiving] = {}
_sending: dict[str, Callable[..., Any]] = {}


# --- the helpers ----------------------------------------------------------------------


def receive(
    on_file: Callable[[Received], Any],
    *,
    types: tuple[str, ...] | list[str] = ("*/*",),
    max_bytes: int = MAX_BYTES,
    description: str = "A one-use slot to upload one file from your sandbox to this app with curl",
) -> None:
    """Offer the tool ``receive_file``: the app takes files of ``types``
    (``image/*``, ``video/mp4``, ``*/*``) up to ``max_bytes``. ``on_file(file)``
    (sync or async) is called with each file; a dict it returns goes back to
    the agent as ``ref``; ``platform.ToolError`` refuses the file."""
    types = tuple(types)
    if not types or any(not (t == "*/*" or TYPE.match(t)) for t in types):
        raise ValueError(f"receive: types are like image/png, image/* or */*, not {types!r}")
    if not 1 <= max_bytes <= MAX_BYTES:
        raise ValueError(f"receive: max_bytes is 1 to {MAX_BYTES}")
    if not callable(on_file):
        raise TypeError("receive: on_file is a function (file) -> dict | None")
    _receiving["on"] = _Receiving(on_file, types, max_bytes)
    _tools._add(
        _tools.Tool(
            RECEIVE, description, _receive_tool, ReceiveIn, ReceiveOut, "call", effect="change"
        )
    )


def send(
    resolve: Callable[..., Any],
    *,
    description: str = "A one-use slot to download one of this app's files into your sandbox with curl",
) -> None:
    """Offer the tool ``send_file``: ``resolve(ref, call)`` (sync or async)
    answers an ``Outgoing`` for the app's file ``ref``, or raises
    ``platform.ToolError`` (404 for an unknown one)."""
    if not callable(resolve):
        raise TypeError("send: resolve is a function (ref, call) -> Outgoing")
    _sending["on"] = resolve
    _tools._add(_tools.Tool(SEND, description, _send_tool, SendIn, SendOut, "call", effect="read"))


# --- slots on the volume -----------------------------------------------------------


def _folder() -> Path:
    base = os.environ.get("DATA_DIR", "").strip()
    if not base:
        raise _tools.ToolError('the file handoff needs the volume (needs = ["volume"])', 503)
    folder = Path(base) / "handoff"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _url(slot: str) -> str:
    return (os.environ.get("HANDOFF_URL", "").strip() or DEFAULT_URL).rstrip("/") + "/" + slot


def _app_name() -> str:
    from nexpatch_app import platform

    return platform.app_name()


def _iso(moment: float) -> str:
    return dt.datetime.fromtimestamp(moment, dt.UTC).isoformat(timespec="seconds")


def _new_slot(record: dict[str, Any]) -> tuple[str, str, float]:
    """Write a slot; (slot, token, expires)."""
    folder = _folder()
    _sweep(folder)
    token = secrets.token_urlsafe(32)
    expires = time.time() + SLOT_SECONDS
    path = folder / f"{token}.json"
    path.write_text(json.dumps(record | {"expires": expires}), encoding="utf-8")
    return f"{_app_name()}.{token}", token, expires


def _sweep(folder: Path) -> None:
    """Delete slots, claims and partial uploads past their time."""
    now = time.time()
    for path in folder.iterdir():
        try:
            if path.suffix == ".part":
                if now - path.stat().st_mtime > SLOT_SECONDS + KEEP_AFTER:
                    path.unlink()
                continue
            if path.suffix not in (".json", ".used"):
                continue
            record = json.loads(path.read_text(encoding="utf-8"))
            if now > float(record.get("expires", 0)) + KEEP_AFTER:
                path.unlink()
        except (OSError, ValueError, TypeError):
            continue


def _read(token: str) -> tuple[int, dict[str, Any] | str]:
    """(200, the slot) or (status, why)."""
    if not TOKEN.match(token):
        return 404, "no such slot"
    folder = _folder()
    path = folder / f"{token}.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if (folder / f"{token}.used").exists():
            return 410, "this slot was used: ask the app for a new one"
        return 404, "no such slot: ask the app for one"
    if time.time() > float(record["expires"]):
        return 410, "this slot has expired (15 minutes): ask the app for a new one"
    return 200, record


def _as_slot(record: dict[str, Any] | str) -> dict[str, Any]:
    """The slot after a 200 from ``_read`` or ``_claim`` (for the type checker)."""
    if isinstance(record, str):
        raise _tools.ToolError(record, 500)
    return record


def _claim(token: str) -> tuple[int, dict[str, Any] | str]:
    """Take the slot for this request, once (an atomic rename on the volume)."""
    status, record = _read(token)
    if status != 200:
        return status, record
    folder = _folder()
    try:
        os.rename(folder / f"{token}.json", folder / f"{token}.used")
    except FileNotFoundError:
        return 410, "this slot was used: ask the app for a new one"
    return 200, record


# --- the tools ------------------------------------------------------------------------


def _how_in(url: str) -> str:
    return f'curl -fsS -T <file> "{url}?name=<file name>"'


async def _receive_tool(data: ReceiveIn, call: _tools.ToolCall) -> ReceiveOut:
    setup = _receiving.get("on")
    if setup is None:
        raise _tools.ToolError("this app takes no files", 404)
    wanted = tuple(data.types) or setup.types
    for wanted_type in wanted:
        if not (wanted_type == "*/*" or TYPE.match(wanted_type)):
            raise _tools.ToolError(f"{wanted_type!r} is not a type like image/png")
        if not any(_allows(allowed, wanted_type) for allowed in setup.types):
            raise _tools.ToolError(
                f"this app does not take {wanted_type}; it takes {', '.join(setup.types)}"
            )
    most = min(data.max_bytes or setup.max_bytes, setup.max_bytes)
    record = {
        "direction": "in",
        "purpose": data.purpose,
        "types": list(wanted),
        "max_bytes": most,
        "caller": call.caller,
        "user": call.user,
        "email": call.email,
    }
    slot, _, expires = _new_slot(record)
    url = _url(slot)
    log.info("handoff slot in for %s", call.caller or "-")
    return ReceiveOut(
        slot=slot,
        url=url,
        expires=_iso(expires),
        max_bytes=most,
        types=list(wanted),
        how=_how_in(url),
    )


async def _send_tool(data: SendIn, call: _tools.ToolCall) -> SendOut:
    resolve = _sending.get("on")
    if resolve is None:
        raise _tools.ToolError("this app gives no files", 404)
    found = await _tools._call(resolve, data.ref, call)
    if not isinstance(found, Outgoing):
        raise _tools.ToolError("the app could not find that file", 500)
    path = Path(found.path)
    if not path.is_file():
        raise _tools.ToolError("the file is not there any more", 404)
    if not NAME.match(found.name):
        raise _tools.ToolError("the file's name is not a plain name", 500)
    digest, size, head = _hash(path)
    kind = found.type or sniff(head)
    record = {
        "direction": "out",
        "path": str(path),
        "name": found.name,
        "type": kind,
        "bytes": size,
        "sha256": digest,
        "caller": call.caller,
    }
    slot, _, expires = _new_slot(record)
    url = _url(slot)
    log.info("handoff slot out for %s", call.caller or "-")
    return SendOut(
        slot=slot,
        url=url,
        expires=_iso(expires),
        name=found.name,
        bytes=size,
        sha256=digest,
        how=f"curl -fsS -o {found.name} {url}",
    )


def _hash(path: Path) -> tuple[str, int, bytes]:
    digest = hashlib.sha256()
    size = 0
    head = b""
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            if not head:
                head = chunk[:4096]
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size, head


# --- the type, from the file's first bytes ------------------------------------------


def sniff(head: bytes) -> str:  # noqa: C901 - one table of signatures
    """A file's type from its first bytes (at least 32 are enough for all but
    text); application/octet-stream when none fits."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand == b"qt  ":
            return "video/quicktime"
        if brand in (b"M4A ", b"M4B "):
            return "audio/mp4"
        return "video/mp4"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head.startswith(b"ID3") or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    if head.startswith(b"PK\x03\x04"):
        return "application/zip"
    try:
        text = head.decode("utf-8")
    except UnicodeDecodeError as e:
        # only a character cut by the end of the head is forgiven
        if e.start == 0 or e.start < len(head) - 3 or e.reason != "unexpected end of data":
            return "application/octet-stream"
        text = head[: e.start].decode("utf-8")
    if "\x00" in text:
        return "application/octet-stream"
    start = text.lstrip("﻿ \t\r\n")[:256].lower()
    if start.startswith("<svg") or start.startswith("<?xml") and "<svg" in text.lower():
        return "image/svg+xml"
    if start.startswith(("{", "[")):
        return "application/json"
    return "text/plain"


def _allows(allowed: str, kind: str) -> bool:
    if allowed in ("*/*", kind):
        return True
    if allowed.endswith("/*"):
        return kind.split("/", 1)[0] == allowed[:-2]
    return False


# --- the routes (only the relay reaches /_app/) ---------------------------------------


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _clean_name(given: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]", "_", (given or "").rsplit("/", 1)[-1]).lstrip(".")
    if name and not name[0].isalnum():
        name = "file" + name
    name = name[:128]
    return name if NAME.match(name) else "file"


def mount(app: FastAPI) -> None:
    """``GET /_app/handoff/<token>/slot``, ``PUT`` and ``GET
    /_app/handoff/<token>``. ``tools.mount`` adds them for contract 3; they
    answer 404 unless the app offers ``receive_file`` or ``send_file``."""

    async def about(token: str) -> JSONResponse:
        try:
            status, record = _read(token)
        except _tools.ToolError as e:
            return _error(e.status, str(e))
        if status != 200:
            return _error(status, str(record))
        record = _as_slot(record)
        answer = {"direction": record["direction"], "expires": _iso(record["expires"])}
        if record["direction"] == "in":
            answer |= {"max_bytes": record["max_bytes"], "types": record["types"]}
        else:
            answer |= {"name": record["name"], "bytes": record["bytes"]}
        return JSONResponse(answer)

    async def upload(token: str, request: Request) -> JSONResponse:
        setup = _receiving.get("on")
        if setup is None:
            return _error(404, "this app takes no files")
        given = request.headers.get("content-length", "")
        if not given.isdigit():
            return _error(411, "Content-Length required")
        length = int(given)
        try:
            status, record = _claim(token)
        except _tools.ToolError as e:
            return _error(e.status, str(e))
        if status != 200:
            return _error(status, str(record))
        record = _as_slot(record)
        if record["direction"] != "in":
            return _error(409, "this slot gives a file: download it")
        if length > record["max_bytes"]:
            return _error(413, f"the slot takes at most {record['max_bytes']} bytes")
        part = _folder() / f"{token}.part"
        digest = hashlib.sha256()
        size = 0
        head = b""
        try:
            with part.open("wb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > record["max_bytes"]:
                        return _error(413, f"the slot takes at most {record['max_bytes']} bytes")
                    if len(head) < 4096:
                        head += chunk[: 4096 - len(head)]
                    digest.update(chunk)
                    f.write(chunk)
            if size != length:
                return _error(400, "the file ended early")
            kind = sniff(head)
            if not any(_allows(allowed, kind) for allowed in record["types"]):
                return _error(
                    415, f"the file is {kind}; this slot takes {', '.join(record['types'])}"
                )
            name = _clean_name(request.headers.get("x-handoff-name", ""))
            received = Received(
                path=part,
                name=name,
                bytes=size,
                sha256=digest.hexdigest(),
                type=kind,
                purpose=record["purpose"],
                caller=record["caller"],
                user=record["user"],
                email=record["email"],
            )
            try:
                ref = await _tools._call(setup.on_file, received)
            except _tools.ToolError as e:
                return _error(e.status if 400 <= e.status < 600 else 400, str(e))
            except Exception:
                log.exception("handoff: on_file failed")
                return _error(500, "the app could not take the file")
            answer: dict[str, Any] = {
                "name": name,
                "bytes": size,
                "sha256": received.sha256,
                "type": kind,
            }
            if isinstance(ref, dict):
                answer["ref"] = ref
            log.info("handoff in: %s, %d bytes", kind, size)
            return JSONResponse(answer)
        finally:
            part.unlink(missing_ok=True)

    async def download(token: str):
        if _sending.get("on") is None:
            return _error(404, "this app gives no files")
        try:
            status, record = _claim(token)
        except _tools.ToolError as e:
            return _error(e.status, str(e))
        if status != 200:
            return _error(status, str(record))
        record = _as_slot(record)
        if record["direction"] != "out":
            return _error(409, "this slot takes a file: upload it with curl -T")
        path = Path(record["path"])
        if not path.is_file():
            return _error(410, "the file is not there any more")
        log.info("handoff out: %s, %d bytes", record["type"], record["bytes"])
        return FileResponse(
            path,
            media_type=record["type"],
            headers={
                "X-Handoff-Name": record["name"],
                "X-Handoff-Sha256": record["sha256"],
                "X-Handoff-Bytes": str(record["bytes"]),
            },
        )

    app.add_api_route(
        HANDOFF_PATH + "/{token}/slot", about, methods=["GET"], include_in_schema=False
    )
    app.add_api_route(HANDOFF_PATH + "/{token}", upload, methods=["PUT"], include_in_schema=False)
    app.add_api_route(HANDOFF_PATH + "/{token}", download, methods=["GET"], include_in_schema=False)
