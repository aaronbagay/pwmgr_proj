import itertools
import json
import os
import stat

import pytest

from pwmgr import crypto, vault as vault_mod
from pwmgr.crypto import CryptoError, DecryptionError
from pwmgr.vault import (
    DuplicateEntryError,
    EntryNotFoundError,
    Vault,
    VaultFormatError,
)

FAST = {"t": 1, "m": 1024, "p": 1}
MASTER = "master-pass-phrase"


@pytest.fixture
def path(tmp_path):
    return tmp_path / "vault.pwm"


@pytest.fixture
def v(path):
    return Vault.create(path, MASTER, FAST)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Deterministic, strictly increasing timestamps."""
    ticks = itertools.count(1)
    monkeypatch.setattr(vault_mod, "_now", lambda: f"2026-01-01T00:00:{next(ticks):02d}+00:00")


def reopen(path):
    return Vault.open(path, MASTER, FAST)


def write_plain(path, doc):
    """Write a validly encrypted vault file with arbitrary JSON contents."""
    data = doc if isinstance(doc, bytes) else json.dumps(doc).encode()
    path.write_bytes(crypto.encrypt(data, MASTER, FAST))


def raw(site="a.com", username="u", password="pw", notes="", created="c", updated="u"):
    return dict(site=site, username=username, password=password, notes=notes,
                created=created, updated=updated)


# ---- create / open --------------------------------------------------------

def test_create_makes_empty_encrypted_file(path):
    Vault.create(path, MASTER, FAST)
    assert path.exists()
    assert path.read_bytes().startswith(crypto.MAGIC)
    assert reopen(path).entries() == []


def test_create_refuses_to_overwrite(path, v):
    with pytest.raises(FileExistsError):
        Vault.create(path, MASTER, FAST)


def test_open_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        Vault.open(tmp_path / "nope.pwm", MASTER, FAST)


def test_open_wrong_master_password(path, v):
    with pytest.raises(DecryptionError):
        Vault.open(path, "wrong", FAST)


def test_open_tampered_file(path, v):
    data = bytearray(path.read_bytes())
    data[-1] ^= 1
    path.write_bytes(bytes(data))
    with pytest.raises(CryptoError):
        reopen(path)


@pytest.mark.parametrize("pw", ["", None, 5])
def test_create_rejects_bad_master_password(tmp_path, pw):
    with pytest.raises((TypeError, ValueError)):
        Vault.create(tmp_path / "x.pwm", pw, FAST)
    assert not (tmp_path / "x.pwm").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_file_permissions_are_owner_only(path, v):
    v.add("a.com", "u", "pw")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_secrets_not_visible_in_file(path, v):
    v.add("visible-site.example", "visible-user", "s3cret-marker", "note-marker")
    data = path.read_bytes()
    for marker in (b"visible-site", b"visible-user", b"s3cret-marker", b"note-marker"):
        assert marker not in data


# ---- add / get ------------------------------------------------------------

def test_add_then_get(v):
    e = v.add("example.com", "alice", "pw1", "my notes")
    got = v.get("example.com", "alice")
    assert got == e
    assert (got.site, got.username, got.password, got.notes) == ("example.com", "alice", "pw1", "my notes")
    assert got.created == got.updated


def test_entries_persist_after_reopen(path, v):
    v.add("example.com", "alice", "pw1", "n")
    assert reopen(path).get("example.com", "alice") == v.get("example.com", "alice")


def test_unicode_round_trip(path, v):
    v.add("例え.jp", "ユーザー", "pässwörd🔑", "ノート")
    e = reopen(path).get("例え.jp", "ユーザー")
    assert (e.password, e.notes) == ("pässwörd🔑", "ノート")


def test_duplicate_site_username_rejected(path, v):
    v.add("example.com", "alice", "pw1")
    before = path.read_bytes()
    with pytest.raises(DuplicateEntryError):
        v.add("example.com", "alice", "other")
    assert path.read_bytes() == before
    assert v.get("example.com", "alice").password == "pw1"


def test_same_site_different_username_allowed(v):
    v.add("example.com", "alice", "pw1")
    v.add("example.com", "bob", "pw2")
    assert len(v.entries()) == 2


def test_same_username_different_site_allowed(v):
    v.add("a.com", "alice", "pw1")
    v.add("b.com", "alice", "pw2")
    assert len(v.entries()) == 2


def test_site_is_case_and_whitespace_insensitive(v):
    v.add("  Example.COM ", "alice", "pw1")
    assert v.get("example.com", "alice").site == "example.com"
    with pytest.raises(DuplicateEntryError):
        v.add("EXAMPLE.com", "alice", "pw2")


def test_username_is_case_sensitive_but_trimmed(v):
    v.add("example.com", "Alice", "pw1")
    v.add("example.com", "alice", "pw2")  # different entry
    assert v.get("example.com", " Alice ").password == "pw1"
    assert v.get("example.com", "alice").password == "pw2"


def test_get_missing_entry(v):
    with pytest.raises(EntryNotFoundError):
        v.get("nope.com", "nobody")


@pytest.mark.parametrize("site,user,pw", [("", "u", "p"), ("  ", "u", "p"), ("s", "", "p"),
                                          ("s", "  ", "p"), ("s", "u", "")])
def test_empty_fields_rejected(path, v, site, user, pw):
    before = path.read_bytes()
    with pytest.raises(ValueError):
        v.add(site, user, pw)
    assert path.read_bytes() == before


@pytest.mark.parametrize("args", [(None, "u", "p"), ("s", None, "p"), ("s", "u", None),
                                  (1, "u", "p"), ("s", "u", b"p")])
def test_non_str_fields_rejected(v, args):
    with pytest.raises(TypeError):
        v.add(*args)


def test_non_str_notes_rejected(v):
    with pytest.raises(TypeError):
        v.add("s", "u", "p", notes=5)


def test_repr_does_not_leak_password(v):
    e = v.add("example.com", "alice", "super-secret-pw")
    assert "super-secret-pw" not in repr(e)
    assert "super-secret-pw" not in str(e)


def test_entries_are_immutable(v):
    e = v.add("example.com", "alice", "pw")
    with pytest.raises(Exception):
        e.password = "changed"


# ---- list -----------------------------------------------------------------

def test_entries_empty(v):
    assert v.entries() == []


def test_entries_sorted_by_site_then_username(v):
    v.add("b.com", "zed", "1")
    v.add("a.com", "bob", "2")
    v.add("b.com", "amy", "3")
    v.add("a.com", "al", "4")
    assert [(e.site, e.username) for e in v.entries()] == [
        ("a.com", "al"), ("a.com", "bob"), ("b.com", "amy"), ("b.com", "zed")]


# ---- update ---------------------------------------------------------------

def test_update_password_only(path, v):
    old = v.add("example.com", "alice", "old", "keep me")
    new = v.update("example.com", "alice", password="new")
    assert (new.password, new.notes) == ("new", "keep me")
    assert new.created == old.created
    assert new.updated > old.updated
    assert reopen(path).get("example.com", "alice") == new


def test_update_notes_only(v):
    old = v.add("example.com", "alice", "pw", "old notes")
    new = v.update("example.com", "alice", notes="")
    assert (new.password, new.notes) == ("pw", "")
    assert new.updated > old.updated


def test_update_nothing_rejected(v):
    v.add("example.com", "alice", "pw")
    with pytest.raises(ValueError):
        v.update("example.com", "alice")


def test_update_missing_entry(v):
    with pytest.raises(EntryNotFoundError):
        v.update("nope.com", "nobody", password="x")


def test_update_empty_password_rejected(v):
    v.add("example.com", "alice", "pw")
    with pytest.raises(ValueError):
        v.update("example.com", "alice", password="")
    assert v.get("example.com", "alice").password == "pw"


def test_update_matches_normalized_key(v):
    v.add("Example.com", "alice", "old")
    v.update(" EXAMPLE.com ", "alice", password="new")
    assert v.get("example.com", "alice").password == "new"
    assert len(v.entries()) == 1


# ---- delete ---------------------------------------------------------------

def test_delete_removes_entry_and_persists(path, v):
    v.add("a.com", "u", "1")
    v.add("b.com", "u", "2")
    v.delete("a.com", "u")
    assert [e.site for e in v.entries()] == ["b.com"]
    assert [e.site for e in reopen(path).entries()] == ["b.com"]
    with pytest.raises(EntryNotFoundError):
        v.get("a.com", "u")


def test_delete_missing_entry(v):
    with pytest.raises(EntryNotFoundError):
        v.delete("nope.com", "nobody")


def test_deleted_entry_can_be_re_added(v):
    v.add("a.com", "u", "1")
    v.delete("a.com", "u")
    v.add("a.com", "u", "2")
    assert v.get("a.com", "u").password == "2"


# ---- master password ------------------------------------------------------

def test_change_master_password(path, v):
    v.add("a.com", "u", "pw", "n")
    v.change_master_password("new-master")
    with pytest.raises(DecryptionError):
        Vault.open(path, MASTER, FAST)
    assert Vault.open(path, "new-master", FAST).get("a.com", "u").password == "pw"
    v.add("b.com", "u", "pw2")  # later saves use the new password
    assert len(Vault.open(path, "new-master", FAST).entries()) == 2


@pytest.mark.parametrize("pw", ["", None])
def test_change_master_password_rejects_bad_value(path, v, pw):
    v.add("a.com", "u", "pw")
    with pytest.raises((TypeError, ValueError)):
        v.change_master_password(pw)
    assert reopen(path).get("a.com", "u").password == "pw"  # still the old password


# ---- atomicity / failure handling ----------------------------------------

def test_failed_save_changes_nothing(path, v, monkeypatch):
    v.add("a.com", "u", "pw")
    before = path.read_bytes()

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        v.add("b.com", "u", "pw2")
    with pytest.raises(OSError):
        v.update("a.com", "u", password="changed")
    with pytest.raises(OSError):
        v.delete("a.com", "u")
    with pytest.raises(OSError):
        v.change_master_password("new-master")
    monkeypatch.undo()

    assert path.read_bytes() == before
    assert [e.site for e in v.entries()] == ["a.com"]
    assert v.get("a.com", "u").password == "pw"
    assert reopen(path).get("a.com", "u").password == "pw"  # old master password still works


def test_no_temp_file_left_behind(path, v, monkeypatch):
    v.add("a.com", "u", "pw")
    assert not path.with_name(path.name + ".tmp").exists()
    monkeypatch.setattr(os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(OSError):
        v.add("b.com", "u", "pw")
    assert not path.with_name(path.name + ".tmp").exists()


def test_stale_temp_file_is_replaced(path, v):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(b"junk from a crashed save")
    v.add("a.com", "u", "pw")
    assert not tmp.exists()
    assert reopen(path).get("a.com", "u").password == "pw"


def test_each_save_uses_fresh_salt_and_nonce(path, v):
    v.add("a.com", "u", "pw")
    first = path.read_bytes()
    v.update("a.com", "u", notes="x")
    second = path.read_bytes()
    assert first[:len(crypto.MAGIC) + 4] == second[:len(crypto.MAGIC) + 4]
    assert first != second


# ---- corrupt contents (valid encryption, invalid vault) -------------------

@pytest.mark.parametrize(
    "doc",
    [
        b"not json at all",
        b"\xff\xfe",
        [],
        {"entries": []},  # missing version
        {"version": 2, "entries": []},
        {"version": 1},
        {"version": 1, "entries": {}},
        {"version": 1, "entries": ["x"]},
        {"version": 1, "entries": [{"site": "a.com"}]},  # missing fields
        {"version": 1, "entries": [{**raw(), "extra": "x"}]},
        {"version": 1, "entries": [raw(site="")]},
        {"version": 1, "entries": [raw(username=" ")]},
        {"version": 1, "entries": [raw(password="")]},
        {"version": 1, "entries": [{**raw(), "notes": 5}]},
        {"version": 1, "entries": [raw(), raw()]},  # duplicate key
        {"version": 1, "entries": [raw(site="A.com"), raw(site="a.com ")]},  # duplicate after normalizing
    ],
)
def test_invalid_contents_rejected(path, doc):
    write_plain(path, doc)
    with pytest.raises(VaultFormatError):
        reopen(path)


def test_valid_hand_built_file_opens(path):
    write_plain(path, {"version": 1, "entries": [raw(site="Example.com", username="u")]})
    assert reopen(path).get("example.com", "u").password == "pw"
