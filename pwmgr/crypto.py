"""Encryption layer: Argon2id key derivation + AES-256-GCM.

Blob layout (all bytes):

    MAGIC (5) | header_len (4, big-endian) | header (JSON) | ciphertext+tag

The header holds the format version, KDF parameters, salt and nonce. The whole
prefix (magic + length + header) is passed to GCM as associated data, so any
change to it makes decryption fail.
"""

import json
import os
import struct

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"PWMGR"
VERSION = 1
SALT_LEN = 16
NONCE_LEN = 12
KEY_LEN = 32
TAG_LEN = 16
MAX_HEADER_LEN = 1024

# t = iterations, m = memory in KiB, p = lanes
DEFAULT_KDF = {"t": 3, "m": 65536, "p": 4}
MAX_KDF = {"t": 10, "m": 1_048_576, "p": 16}  # upper bounds accepted from a file

_LEN = struct.Struct(">I")


class CryptoError(Exception):
    """Base class for all errors raised by this module."""


class FormatError(CryptoError):
    """The blob is not a valid vault blob."""


class DecryptionError(CryptoError):
    """Wrong password, or the blob was modified."""


def _check_password(password) -> None:
    if not isinstance(password, str):
        raise TypeError("password must be a str")
    if not password:
        raise ValueError("password must not be empty")


def _check_kdf(kdf) -> None:
    if not isinstance(kdf, dict) or set(kdf) != set(MAX_KDF):
        raise ValueError("kdf must have exactly the keys 't', 'm', 'p'")
    for k, v in kdf.items():
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= MAX_KDF[k]:
            raise ValueError(f"kdf[{k!r}] must be an int between 1 and {MAX_KDF[k]}")
    if kdf["m"] < 8 * kdf["p"]:
        raise ValueError("kdf['m'] must be at least 8 * kdf['p']")


def _derive_key(password: str, salt: bytes, kdf: dict) -> bytes:
    return hash_secret_raw(
        secret=password.encode("utf-8"),
        salt=salt,
        time_cost=kdf["t"],
        memory_cost=kdf["m"],
        parallelism=kdf["p"],
        hash_len=KEY_LEN,
        type=Type.ID,
    )


def encrypt(plaintext: bytes, password: str, kdf: dict | None = None) -> bytes:
    """Encrypt ``plaintext`` and return a self-describing blob."""
    _check_password(password)
    if not isinstance(plaintext, (bytes, bytearray)):
        raise TypeError("plaintext must be bytes")
    kdf = dict(DEFAULT_KDF if kdf is None else kdf)
    _check_kdf(kdf)

    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    header = json.dumps(
        {"v": VERSION, "kdf": "argon2id", **kdf, "salt": salt.hex(), "nonce": nonce.hex()},
        separators=(",", ":"),
    ).encode()
    prefix = MAGIC + _LEN.pack(len(header)) + header
    ct = AESGCM(_derive_key(password, salt, kdf)).encrypt(nonce, bytes(plaintext), prefix)
    return prefix + ct


def _parse(blob: bytes):
    """Validate the structure of ``blob``; return (prefix, kdf, salt, nonce, ct)."""
    if not isinstance(blob, (bytes, bytearray)):
        raise TypeError("blob must be bytes")
    blob = bytes(blob)
    start = len(MAGIC) + _LEN.size
    if len(blob) < start or not blob.startswith(MAGIC):
        raise FormatError("not a vault blob")
    (hlen,) = _LEN.unpack(blob[len(MAGIC):start])
    if not 0 < hlen <= MAX_HEADER_LEN or len(blob) < start + hlen + TAG_LEN:
        raise FormatError("bad header length")
    prefix, ct = blob[: start + hlen], blob[start + hlen :]

    try:
        header = json.loads(prefix[start:])
        if not isinstance(header, dict):
            raise ValueError
        if header.get("v") != VERSION or header.get("kdf") != "argon2id":
            raise FormatError("unsupported version or KDF")
        kdf = {k: header[k] for k in MAX_KDF}
        _check_kdf(kdf)
        salt, nonce = bytes.fromhex(header["salt"]), bytes.fromhex(header["nonce"])
    except FormatError:
        raise
    except (ValueError, KeyError, TypeError) as exc:
        raise FormatError("corrupt header") from exc
    if len(salt) != SALT_LEN or len(nonce) != NONCE_LEN:
        raise FormatError("corrupt header")
    return prefix, kdf, salt, nonce, ct


def decrypt(blob: bytes, password: str) -> bytes:
    """Return the plaintext, or raise ``FormatError`` / ``DecryptionError``."""
    _check_password(password)
    prefix, kdf, salt, nonce, ct = _parse(blob)
    try:
        return AESGCM(_derive_key(password, salt, kdf)).decrypt(nonce, ct, prefix)
    except InvalidTag:
        raise DecryptionError("wrong password or corrupted data") from None
