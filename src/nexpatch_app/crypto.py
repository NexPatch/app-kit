"""Encrypt the app's own files with the data key apphost gives an app with a volume.

apphost (0.11.0 or newer) makes one key per app with ``volume`` and names its file
in ``DATA_KEY_FILE``: 32 random bytes as URL-safe Base64, made once, never replaced,
backed up with the volume. It protects the app's files against a copied disk or
snapshot. Backups are protected by restic only, and nothing here protects against
root on the host.

The format is Fernet (AES-128-CBC with HMAC-SHA256, from the ``cryptography``
package): a token carries its own time stamp and checksum, so a changed file is
refused instead of read. ``DATA_KEY_FILE`` may hold more than one key, one per
line: the first one encrypts, every one decrypts (for a later key change).

Needs the ``crypto`` extra: ``nexpatch-app[web,crypto]``.

    from nexpatch_app import platform

    platform.write_encrypted(path, text.encode())
    text = platform.read_encrypted(path).decode()   # also reads an old plain file
"""

from __future__ import annotations

import os
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cryptography.fernet import MultiFernet

KEY_VARIABLE = "DATA_KEY_FILE"
# Every Fernet token starts with the version byte 0x80, which is "gA" in Base64.
TOKEN_PREFIX = b"gAAAAA"


class CryptoError(RuntimeError):
    """No usable data key, or the ``crypto`` extra is not installed."""


class DecryptError(ValueError):
    """The data is not a token of this app's key: changed, cut or from elsewhere."""


def _key_lines(path: Path) -> list[bytes]:
    try:
        text = path.read_text(encoding="ascii")
    except OSError as e:
        raise CryptoError(f"{KEY_VARIABLE}: cannot read {path}: {e.strerror}") from None
    except UnicodeDecodeError:
        raise CryptoError(f"{KEY_VARIABLE}: {path} is not a Base64 key") from None
    keys = [line.strip().encode() for line in text.splitlines() if line.strip()]
    if not keys:
        raise CryptoError(f"{KEY_VARIABLE}: {path} is empty")
    return keys


@lru_cache(maxsize=4)
def _fernet(path: str) -> MultiFernet:
    try:
        from cryptography.fernet import Fernet, MultiFernet
    except ImportError:
        raise CryptoError(
            "encryption needs the crypto extra: depend on nexpatch-app[web,crypto]"
        ) from None
    fernets = []
    for number, key in enumerate(_key_lines(Path(path)), start=1):
        try:
            fernets.append(Fernet(key))
        except ValueError:
            raise CryptoError(
                f"{KEY_VARIABLE}: key {number} in {path} is not 32 bytes of URL-safe Base64"
            ) from None
    return MultiFernet(fernets)


def _keys() -> MultiFernet:
    path = os.environ.get(KEY_VARIABLE, "").strip()
    if not path:
        raise CryptoError(
            f'{KEY_VARIABLE} is not set: apphost gives it to an app with "volume" '
            "(apphost 0.11.0 or newer); locally, point it at a file with a key from "
            "`python -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'`"
        )
    return _fernet(path)


def has_data_key() -> bool:
    """``DATA_KEY_FILE`` is set (it may still be unreadable: ``check_data_key`` says)."""
    return bool(os.environ.get(KEY_VARIABLE, "").strip())


def check_data_key() -> str | None:
    """None when the key can be used, else why not (for a readiness check)."""
    try:
        _keys()
    except CryptoError as e:
        return str(e)
    return None


def encrypt(data: bytes) -> bytes:
    """``data`` as a token of the app's data key (with the first key, if several)."""
    return _keys().encrypt(bytes(data))


def decrypt(token: bytes) -> bytes:
    """The data in ``token``; raises ``DecryptError`` if it was changed or is not ours."""
    keys = _keys()
    from cryptography.fernet import InvalidToken

    try:
        return keys.decrypt(bytes(token))
    except InvalidToken:
        raise DecryptError("not a valid token of this app's data key") from None


def is_encrypted(data: bytes) -> bool:
    """Whether ``data`` looks like a token (for reading files written before encryption)."""
    return bytes(data[: len(TOKEN_PREFIX)]) == TOKEN_PREFIX


def write_encrypted(path: str | os.PathLike[str], data: bytes) -> None:
    """Encrypt ``data`` and write it to ``path`` atomically (a temporary file, then rename)."""
    target = Path(path)
    token = encrypt(data)
    fd, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(token)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def read_encrypted(path: str | os.PathLike[str], *, allow_plain: bool = True) -> bytes:
    """The decrypted content of ``path``.

    With ``allow_plain`` (the default) a file that is not a token is returned as it
    is, so files written before the app encrypted can still be read; write them back
    with ``write_encrypted`` to encrypt them. Pass ``allow_plain=False`` once every
    file is encrypted: then a plain file raises ``DecryptError``.
    """
    data = Path(path).read_bytes()
    if allow_plain and not is_encrypted(data):
        return data
    return decrypt(data)
