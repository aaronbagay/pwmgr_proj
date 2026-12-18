import json
import struct

import pytest

from pwmgr import crypto
from pwmgr.crypto import (
    DEFAULT_KDF,
    MAGIC,
    CryptoError,
    DecryptionError,
    FormatError,
    decrypt,
    encrypt,
)

FAST = {"t": 1, "m": 1024, "p": 1}  # cheap KDF so the suite stays fast
PW = "correct horse battery staple"
DATA = b'{"entries": [{"site": "example.com", "password": "s3cret!"}]}'


def enc(data=DATA, pw=PW):
    return encrypt(data, pw, FAST)


def split(blob):
    """Return (header_dict, ciphertext) of a blob."""
    start = len(MAGIC) + 4
    (hlen,) = struct.unpack(">I", blob[len(MAGIC):start])
    return json.loads(blob[start : start + hlen]), blob[start + hlen :]


def pack(header, ct):
    h = json.dumps(header, separators=(",", ":")).encode()
    return MAGIC + struct.pack(">I", len(h)) + h + ct


# ---- round trip -----------------------------------------------------------

@pytest.mark.parametrize("data", [b"", b"x", DATA, bytes(range(256)) * 400])
def test_round_trip(data):
    assert decrypt(enc(data), PW) == data


@pytest.mark.parametrize("pw", ["a", "pässwörd", "密码🔑", " leading and trailing ", "x" * 1000])
def test_round_trip_various_passwords(pw):
    assert decrypt(enc(DATA, pw), pw) == DATA


def test_round_trip_with_default_kdf_params():
    assert decrypt(encrypt(DATA, PW), PW) == DATA


def test_bytearray_plaintext_accepted():
    assert decrypt(enc(bytearray(DATA)), PW) == DATA


# ---- confidentiality / uniqueness ----------------------------------------

def test_plaintext_not_visible_in_blob():
    blob = enc(b"very-secret-marker-12345")
    assert b"very-secret-marker-12345" not in blob


def test_fresh_salt_nonce_and_ciphertext_each_time():
    a, b = enc(), enc()
    ha, ca = split(a)
    hb, cb = split(b)
    assert ha["salt"] != hb["salt"]
    assert ha["nonce"] != hb["nonce"]
    assert ca != cb


def test_header_records_kdf_parameters():
    h, _ = split(enc())
    assert (h["v"], h["kdf"]) == (1, "argon2id")
    assert (h["t"], h["m"], h["p"]) == (FAST["t"], FAST["m"], FAST["p"])
    assert len(bytes.fromhex(h["salt"])) == crypto.SALT_LEN
    assert len(bytes.fromhex(h["nonce"])) == crypto.NONCE_LEN


def test_default_kdf_is_argon2id_with_sane_cost():
    assert DEFAULT_KDF["m"] >= 19456  # OWASP minimum for Argon2id (19 MiB)
    assert DEFAULT_KDF["t"] >= 2


# ---- authentication -------------------------------------------------------

@pytest.mark.parametrize("wrong", ["wrong", PW + " ", PW.upper(), PW[:-1]])
def test_wrong_password_rejected(wrong):
    with pytest.raises(DecryptionError):
        decrypt(enc(), wrong)


def test_every_single_bit_flip_is_detected():
    blob = enc()
    for i in range(len(blob)):
        for bit in range(8):
            bad = bytearray(blob)
            bad[i] ^= 1 << bit
            with pytest.raises(CryptoError):
                decrypt(bytes(bad), PW)


def test_truncation_is_detected():
    blob = enc()
    for n in range(len(blob)):
        with pytest.raises(CryptoError):
            decrypt(blob[:n], PW)


def test_appended_bytes_are_detected():
    with pytest.raises(CryptoError):
        decrypt(enc() + b"\x00", PW)


def test_header_swap_between_blobs_is_detected():
    a, b = enc(), enc()
    ha, _ = split(a)
    _, cb = split(b)
    with pytest.raises(CryptoError):
        decrypt(pack(ha, cb), PW)


def test_kdf_downgrade_in_header_is_detected():
    h, ct = split(enc())
    h["t"] += 1  # still a valid parameter, but not the one used to encrypt
    with pytest.raises(DecryptionError):
        decrypt(pack(h, ct), PW)


# ---- format validation ----------------------------------------------------

def test_blob_starts_with_magic():
    assert enc().startswith(MAGIC)


@pytest.mark.parametrize("junk", [b"", b"PWMGR", b"hello world" * 10, b"\x00" * 64])
def test_non_vault_data_rejected(junk):
    with pytest.raises(FormatError):
        decrypt(junk, PW)


def test_unsupported_version_rejected():
    h, ct = split(enc())
    h["v"] = 2
    with pytest.raises(FormatError):
        decrypt(pack(h, ct), PW)


def test_unsupported_kdf_name_rejected():
    h, ct = split(enc())
    h["kdf"] = "pbkdf2"
    with pytest.raises(FormatError):
        decrypt(pack(h, ct), PW)


@pytest.mark.parametrize("key", ["t", "m", "p", "salt", "nonce"])
def test_missing_header_field_rejected(key):
    h, ct = split(enc())
    del h[key]
    with pytest.raises(FormatError):
        decrypt(pack(h, ct), PW)


@pytest.mark.parametrize(
    "field,value",
    [("m", 10**9), ("t", 10**6), ("p", 1000), ("m", 0), ("t", -1), ("t", "3"), ("p", True)],
)
def test_hostile_kdf_parameters_rejected_before_deriving(field, value):
    h, ct = split(enc())
    h[field] = value
    with pytest.raises(FormatError):
        decrypt(pack(h, ct), PW)


@pytest.mark.parametrize("field,value", [("salt", "00" * 8), ("nonce", "00" * 4), ("salt", "zz")])
def test_bad_salt_or_nonce_rejected(field, value):
    h, ct = split(enc())
    h[field] = value
    with pytest.raises(FormatError):
        decrypt(pack(h, ct), PW)


def test_oversized_header_length_rejected():
    blob = bytearray(enc())
    blob[len(MAGIC) : len(MAGIC) + 4] = struct.pack(">I", 10**9)
    with pytest.raises(FormatError):
        decrypt(bytes(blob), PW)


# ---- argument validation --------------------------------------------------

@pytest.mark.parametrize("pw", ["", None, 123, b"bytes"])
def test_bad_password_arguments_rejected(pw):
    with pytest.raises((TypeError, ValueError)):
        encrypt(DATA, pw, FAST)
    with pytest.raises((TypeError, ValueError)):
        decrypt(enc(), pw)


@pytest.mark.parametrize("data", ["text", None, 5])
def test_non_bytes_plaintext_rejected(data):
    with pytest.raises(TypeError):
        encrypt(data, PW, FAST)


def test_non_bytes_blob_rejected():
    with pytest.raises(TypeError):
        decrypt("not bytes", PW)


@pytest.mark.parametrize(
    "kdf",
    [
        {"t": 0, "m": 1024, "p": 1},
        {"t": 1, "m": 4, "p": 1},  # m < 8 * p
        {"t": 1, "m": 1024},  # missing key
        {"t": 1, "m": 1024, "p": 1, "x": 1},  # extra key
        {"t": 1.5, "m": 1024, "p": 1},
        {"t": 99, "m": 1024, "p": 1},
        "argon2id",
    ],
)
def test_invalid_kdf_arguments_rejected(kdf):
    with pytest.raises(ValueError):
        encrypt(DATA, PW, kdf)
