"""The file handoff (infra plan 054, D382): the tools receive_file and
send_file, the slots on the volume, /_app/handoff/<token> as the relay calls
it, the type read from the bytes."""

import hashlib
import json
import shutil
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexpatch_app import config as appconfig
from nexpatch_app import handoff, platform, telemetry
from tests.test_config import CONTAINER_V3

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 400  # ~100 KiB, several pieces
MP4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 64
CFG = CONTAINER_V3 | {
    "needs": ["volume"],
    "provides": [
        {"name": "receive_file", "description": "Upload a file", "effect": "change"},
        {"name": "send_file", "description": "Download a file", "effect": "read"},
    ],
}


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(platform, "metrics", telemetry.Metrics())
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("APP_NAME", "studio")
    monkeypatch.delenv("HANDOFF_URL", raising=False)
    saved = dict(handoff._receiving), dict(handoff._sending)
    handoff._receiving.clear()
    handoff._sending.clear()
    yield
    handoff._receiving.clear()
    handoff._receiving.update(saved[0])
    handoff._sending.clear()
    handoff._sending.update(saved[1])


def _client() -> TestClient:
    app = FastAPI()
    platform.setup(app, config=appconfig.parse(CFG), log_json=False)
    return TestClient(app)


def _tool(client, name, payload, caller="agent:iris"):
    return client.post(
        f"/_app/tools/{name}",
        json=payload,
        headers={"X-NexPatch-Caller": caller, "X-Forwarded-User": "simona"},
    )


def _token(slot):
    app, _, token = slot.partition(".")
    assert app == "studio"
    return token


@pytest.fixture
def taken(tmp_path):
    """The files the app took: (name, bytes, type, purpose, user) each."""
    kept = []
    store = tmp_path / "kept"
    store.mkdir()

    def take(file: handoff.Received) -> dict:
        target = store / file.name
        shutil.move(file.path, target)
        kept.append((file.name, target.read_bytes(), file.type, file.purpose, file.user))
        return {"item": file.name}

    handoff.receive(take, types=("image/*", "video/mp4"), max_bytes=1024 * 1024)
    return kept


# --- the tools -------------------------------------------------------------------------


def test_the_tools_are_listed_with_their_effect(taken):
    handoff.send(lambda ref, call: None)
    tools = {t["name"]: t for t in _client().get("/_app/tools").json()["tools"]}
    assert tools["receive_file"]["effect"] == "change"
    assert tools["send_file"]["effect"] == "read"
    assert "purpose" in tools["receive_file"]["input_schema"]["properties"]


def test_receive_file_answers_a_slot_and_how_to_use_it(taken):
    answer = _tool(_client(), "receive_file", {"purpose": "a chart for the library"}).json()
    assert answer["slot"].startswith("studio.")
    assert answer["url"] == f"http://handoff:8092/{answer['slot']}"
    assert answer["max_bytes"] == 1024 * 1024
    assert answer["types"] == ["image/*", "video/mp4"]
    assert answer["how"] == f'curl -fsS -T <file> "{answer["url"]}?name=<file name>"'


def test_receive_file_narrows_but_never_widens(taken, monkeypatch):
    monkeypatch.setenv("HANDOFF_URL", "http://bridge.test:9/")
    client = _client()
    answer = _tool(
        client, "receive_file", {"purpose": "p", "types": ["image/png"], "max_bytes": 10**9 // 2}
    ).json()
    assert answer["url"].startswith("http://bridge.test:9/studio.")
    assert answer["types"] == ["image/png"]
    assert answer["max_bytes"] == 1024 * 1024  # the app's limit wins
    refused = _tool(client, "receive_file", {"purpose": "p", "types": ["application/pdf"]})
    assert refused.status_code == 400
    assert "does not take application/pdf" in refused.json()["error"]


def test_an_app_without_receive_says_so():
    handoff.send(lambda ref, call: None)
    client = _client()
    assert client.put("/_app/handoff/" + "A" * 43, content=b"x").status_code == 404


# --- in -----------------------------------------------------------------------------


def test_a_file_comes_in_once(taken):
    client = _client()
    token = _token(_tool(client, "receive_file", {"purpose": "a chart"}).json()["slot"])
    about = client.get(f"/_app/handoff/{token}/slot").json()
    assert about["direction"] == "in" and about["max_bytes"] == 1024 * 1024
    answer = client.put(
        f"/_app/handoff/{token}", content=PNG, headers={"X-Handoff-Name": "../chart.png"}
    )
    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "name": "chart.png",
        "bytes": len(PNG),
        "sha256": hashlib.sha256(PNG).hexdigest(),
        "type": "image/png",
        "ref": {"item": "chart.png"},
    }
    assert taken == [("chart.png", PNG, "image/png", "a chart", "simona")]
    again = client.put(f"/_app/handoff/{token}", content=PNG)
    assert again.status_code == 410
    assert "was used" in again.json()["error"]
    assert client.get(f"/_app/handoff/{token}/slot").status_code == 410
    # nothing is left behind on the volume but the used slot's record
    left = sorted(p.suffix for p in (handoff._folder()).iterdir())
    assert left == [".used"]


def test_the_type_comes_from_the_bytes_not_the_name(taken):
    client = _client()
    token = _token(_tool(client, "receive_file", {"purpose": "p"}).json()["slot"])
    answer = client.put(
        f"/_app/handoff/{token}", content=b"%PDF-1.7 hello", headers={"X-Handoff-Name": "a.png"}
    )
    assert answer.status_code == 415
    assert "application/pdf" in answer.json()["error"]
    assert taken == []


def test_a_file_larger_than_the_slot_is_refused(taken):
    client = _client()
    slot = _tool(client, "receive_file", {"purpose": "p", "max_bytes": 100}).json()["slot"]
    answer = client.put(f"/_app/handoff/{_token(slot)}", content=PNG)
    assert answer.status_code == 413
    assert taken == []


def test_an_expired_slot_is_refused(taken, monkeypatch):
    client = _client()
    token = _token(_tool(client, "receive_file", {"purpose": "p"}).json()["slot"])
    later = time.time() + handoff.SLOT_SECONDS + 1
    monkeypatch.setattr(handoff.time, "time", lambda: later)
    answer = client.put(f"/_app/handoff/{token}", content=PNG)
    assert answer.status_code == 410
    assert "expired" in answer.json()["error"]


def test_old_slots_are_swept(taken, monkeypatch):
    client = _client()
    _tool(client, "receive_file", {"purpose": "p"})
    folder = handoff._folder()
    assert len(list(folder.iterdir())) == 1
    later = time.time() + handoff.SLOT_SECONDS + handoff.KEEP_AFTER + 1
    monkeypatch.setattr(handoff.time, "time", lambda: later)
    _tool(client, "receive_file", {"purpose": "p"})
    assert len(list(folder.iterdir())) == 1  # the old one went, the new one is there


def test_unknown_and_bad_tokens(taken):
    client = _client()
    assert client.get("/_app/handoff/" + "Z" * 43 + "/slot").status_code == 404
    assert client.get("/_app/handoff/short/slot").status_code == 404


def test_on_file_may_refuse(tmp_path):
    def refuse(file):
        raise platform.ToolError("not demo data", 422)

    handoff.receive(refuse)
    client = _client()
    token = _token(_tool(client, "receive_file", {"purpose": "p"}).json()["slot"])
    answer = client.put(f"/_app/handoff/{token}", content=PNG)
    assert answer.status_code == 422
    assert answer.json() == {"error": "not demo data"}
    assert not list(handoff._folder().glob("*.part"))


# --- out ----------------------------------------------------------------------------


def test_a_file_goes_out_once(tmp_path):
    cut = tmp_path / "cut.mp4"
    cut.write_bytes(MP4)

    def give(ref, call):
        if ref != "cut":
            raise platform.ToolError("no such cut", 404)
        return handoff.Outgoing(cut, "cut.mp4")

    handoff.send(give)
    client = _client()
    assert _tool(client, "send_file", {"ref": "nope"}).status_code == 404
    answer = _tool(client, "send_file", {"ref": "cut"}).json()
    assert answer["name"] == "cut.mp4"
    assert answer["bytes"] == len(MP4)
    assert answer["sha256"] == hashlib.sha256(MP4).hexdigest()
    assert answer["how"] == f"curl -fsS -o cut.mp4 {answer['url']}"
    token = _token(answer["slot"])
    about = client.get(f"/_app/handoff/{token}/slot").json()
    assert about["direction"] == "out" and about["name"] == "cut.mp4"
    got = client.get(f"/_app/handoff/{token}")
    assert got.status_code == 200
    assert got.content == MP4
    assert got.headers["content-type"] == "video/mp4"
    assert got.headers["x-handoff-sha256"] == answer["sha256"]
    assert got.headers["content-length"] == str(len(MP4))
    assert client.get(f"/_app/handoff/{token}").status_code == 410
    # an upload to a download slot is refused
    token = _token(_tool(client, "send_file", {"ref": "cut"}).json()["slot"])
    assert client.put(f"/_app/handoff/{token}", content=b"x").status_code == 404  # no receive


def test_the_handoff_needs_the_volume(taken, monkeypatch):
    monkeypatch.delenv("DATA_DIR")
    answer = _tool(_client(), "receive_file", {"purpose": "p"})
    assert answer.status_code == 503
    assert "volume" in answer.json()["error"]


# --- sniffing and names ---------------------------------------------------------


@pytest.mark.parametrize(
    ("head", "kind"),
    [
        (PNG, "image/png"),
        (b"\xff\xd8\xff\xe0", "image/jpeg"),
        (b"GIF89a", "image/gif"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"RIFF\x00\x00\x00\x00WAVEfmt ", "audio/wav"),
        (b"%PDF-1.4", "application/pdf"),
        (MP4, "video/mp4"),
        (b"\x00\x00\x00\x14ftypqt  ", "video/quicktime"),
        (b"\x00\x00\x00\x20ftypM4A ", "audio/mp4"),
        (b"\x1a\x45\xdf\xa3\x01", "video/webm"),
        (b"OggS\x00", "audio/ogg"),
        (b"ID3\x04", "audio/mpeg"),
        (b"PK\x03\x04", "application/zip"),
        (b'<?xml version="1.0"?><svg xmlns="x"/>', "image/svg+xml"),
        (b"<svg/>", "image/svg+xml"),
        (json.dumps({"a": 1}).encode(), "application/json"),
        ("Grüße, a,b\n".encode(), "text/plain"),
        (b"\x00\x01\x02", "application/octet-stream"),
        (b"\xc3", "application/octet-stream"),
        (("a" * 10 + "ü").encode()[:-1], "text/plain"),
        (b"abc\xff\xfe more text", "application/octet-stream"),
    ],
)
def test_sniff(head, kind):
    assert handoff.sniff(head) == kind


@pytest.mark.parametrize(
    ("allowed", "kind", "ok"),
    [
        ("*/*", "video/mp4", True),
        ("image/*", "image/png", True),
        ("image/*", "video/mp4", False),
        ("video/mp4", "video/mp4", True),
        ("video/mp4", "video/webm", False),
    ],
)
def test_allows(allowed, kind, ok):
    assert handoff._allows(allowed, kind) is ok


def test_bad_helper_arguments():
    with pytest.raises(ValueError, match="types"):
        handoff.receive(lambda f: None, types=("png",))
    with pytest.raises(ValueError, match="max_bytes"):
        handoff.receive(lambda f: None, max_bytes=0)
    with pytest.raises(TypeError):
        handoff.send("not a function")
