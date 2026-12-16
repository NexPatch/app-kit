import base64
import os

import pytest

pytest.importorskip("cryptography")

from nexpatch_app import crypto, platform  # noqa: E402


def _key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


@pytest.fixture
def key_file(tmp_path, monkeypatch):
    crypto._fernet.cache_clear()
    path = tmp_path / "data_key"
    path.write_text(_key() + "\n")
    monkeypatch.setenv("DATA_KEY_FILE", str(path))
    yield path
    crypto._fernet.cache_clear()


def test_round_trip(key_file):
    token = platform.encrypt(b"Rechnung von Frau Beispiel")
    assert b"Beispiel" not in token
    assert platform.is_encrypted(token)
    assert platform.decrypt(token) == b"Rechnung von Frau Beispiel"
    assert platform.check_data_key() is None
    assert platform.has_data_key()


def test_changed_token_is_refused(key_file):
    token = bytearray(platform.encrypt(b"x" * 100))
    token[40] ^= 1
    with pytest.raises(platform.DecryptError):
        platform.decrypt(bytes(token))


def test_token_of_another_key_is_refused(key_file, tmp_path, monkeypatch):
    token = platform.encrypt(b"secret")
    other = tmp_path / "other_key"
    other.write_text(_key())
    crypto._fernet.cache_clear()
    monkeypatch.setenv("DATA_KEY_FILE", str(other))
    with pytest.raises(platform.DecryptError):
        platform.decrypt(token)


def test_several_keys_first_encrypts_all_decrypt(key_file):
    old_token = platform.encrypt(b"old")
    new = _key()
    key_file.write_text(new + "\n" + key_file.read_text())
    crypto._fernet.cache_clear()
    assert platform.decrypt(old_token) == b"old"
    from cryptography.fernet import Fernet

    assert Fernet(new.encode()).decrypt(platform.encrypt(b"new")) == b"new"


def test_missing_variable(monkeypatch):
    monkeypatch.delenv("DATA_KEY_FILE", raising=False)
    assert not platform.has_data_key()
    with pytest.raises(platform.CryptoError, match="DATA_KEY_FILE is not set"):
        platform.encrypt(b"x")
    assert "DATA_KEY_FILE is not set" in platform.check_data_key()


@pytest.mark.parametrize(
    ("content", "message"),
    [("", "is empty"), ("not-a-key\n", "key 1"), ("\n\n", "is empty")],
)
def test_bad_key_file(tmp_path, monkeypatch, content, message):
    crypto._fernet.cache_clear()
    path = tmp_path / "data_key"
    path.write_text(content)
    monkeypatch.setenv("DATA_KEY_FILE", str(path))
    with pytest.raises(platform.CryptoError, match=message):
        platform.encrypt(b"x")
    crypto._fernet.cache_clear()


def test_unreadable_key_file(tmp_path, monkeypatch):
    crypto._fernet.cache_clear()
    monkeypatch.setenv("DATA_KEY_FILE", str(tmp_path / "missing"))
    with pytest.raises(platform.CryptoError, match="cannot read"):
        platform.encrypt(b"x")


def test_write_and_read_files(key_file, tmp_path):
    target = tmp_path / "interview.json"
    platform.write_encrypted(target, b'{"antwort": "Wir pruefen jede Rechnung"}')
    raw = target.read_bytes()
    assert b"Rechnung" not in raw
    assert platform.read_encrypted(target) == b'{"antwort": "Wir pruefen jede Rechnung"}'
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []


def test_plain_file_is_read_until_switched_off(key_file, tmp_path):
    old = tmp_path / "old.json"
    old.write_bytes(b'{"plain": true}')
    assert platform.read_encrypted(old) == b'{"plain": true}'
    with pytest.raises(platform.DecryptError):
        platform.read_encrypted(old, allow_plain=False)


def test_changed_file_is_refused(key_file, tmp_path):
    target = tmp_path / "run.json"
    platform.write_encrypted(target, b"content")
    data = bytearray(target.read_bytes())
    data[-5] = ord("A") if data[-5] != ord("A") else ord("B")
    target.write_bytes(bytes(data))
    with pytest.raises(platform.DecryptError):
        platform.read_encrypted(target)


def test_failed_write_leaves_no_temporary_file(key_file, tmp_path, monkeypatch):
    target = tmp_path / "x.json"

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(crypto.os, "replace", boom)
    with pytest.raises(OSError, match="disk full"):
        platform.write_encrypted(target, b"data")
    assert list(tmp_path.iterdir()) == [key_file]
