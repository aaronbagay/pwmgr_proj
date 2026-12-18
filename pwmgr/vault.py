"""Vault: entries keyed by a unique (site, username) pair, stored as one encrypted blob.

Every change is saved immediately and atomically (write temp file, fsync, rename).
If a save fails, the in-memory vault and the file on disk are both left unchanged.
"""

import json
import os
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

from . import crypto

VAULT_VERSION = 1


class VaultError(Exception):
    """Base class for vault errors."""


class DuplicateEntryError(VaultError):
    """An entry with this (site, username) already exists."""


class EntryNotFoundError(VaultError):
    """No entry with this (site, username)."""


class VaultFormatError(VaultError):
    """The file decrypted correctly but its contents are not a valid vault."""


@dataclass(frozen=True)
class Entry:
    site: str
    username: str
    password: str = field(repr=False)  # never shown in repr/logs
    notes: str = ""
    created: str = ""
    updated: str = ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _need_str(value, name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a str")
    return value


def _norm_site(site) -> str:
    """Sites are case-insensitive and ignore surrounding whitespace."""
    s = _need_str(site, "site").strip().casefold()
    if not s:
        raise ValueError("site must not be empty")
    return s


def _norm_username(username) -> str:
    """Usernames ignore surrounding whitespace but stay case-sensitive."""
    u = _need_str(username, "username").strip()
    if not u:
        raise ValueError("username must not be empty")
    return u


def _check_password(password) -> str:
    if not _need_str(password, "password"):
        raise ValueError("password must not be empty")
    return password


def _serialize(entries: dict) -> bytes:
    ordered = [asdict(entries[k]) for k in sorted(entries)]
    doc = {"version": VAULT_VERSION, "entries": ordered}
    return json.dumps(doc, ensure_ascii=False).encode("utf-8")


def _deserialize(data: bytes) -> dict:
    try:
        doc = json.loads(data.decode("utf-8"))
        if not isinstance(doc, dict) or doc.get("version") != VAULT_VERSION:
            raise ValueError("unsupported vault version")
        raw = doc["entries"]
        if not isinstance(raw, list):
            raise ValueError("entries must be a list")
        entries = {}
        for item in raw:
            if not isinstance(item, dict) or set(item) != set(Entry.__dataclass_fields__):
                raise ValueError("bad entry")
            for v in item.values():
                _need_str(v, "entry field")
            e = Entry(**item)
            key = (_norm_site(e.site), _norm_username(e.username))
            _check_password(e.password)
            if key in entries:
                raise ValueError("duplicate entry")
            entries[key] = replace(e, site=key[0], username=key[1])
        return entries
    except (ValueError, TypeError, KeyError) as exc:
        raise VaultFormatError(f"invalid vault contents: {exc}") from exc


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.unlink()  # stale file from an earlier crash
    except FileNotFoundError:
        pass
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(tmp, flags, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        raise


class Vault:
    def __init__(self, path, password: str, entries: dict, kdf: dict | None):
        self._path = Path(path)
        self._password = password
        self._entries = entries
        self._kdf = kdf

    # ---- lifecycle --------------------------------------------------------

    @classmethod
    def create(cls, path, password: str, kdf: dict | None = None) -> "Vault":
        """Create a new, empty vault file. Fails if the file already exists."""
        if Path(path).exists():
            raise FileExistsError(path)
        vault = cls(path, password, {}, kdf)
        vault._save({}, password)
        return vault

    @classmethod
    def open(cls, path, password: str, kdf: dict | None = None) -> "Vault":
        """Open an existing vault. ``kdf`` sets the parameters used for later saves."""
        data = Path(path).read_bytes()
        plaintext = crypto.decrypt(data, password)
        return cls(path, password, _deserialize(plaintext), kdf)

    def reload(self) -> None:
        """Re-read the file (e.g. after a git pull). Memory is unchanged if this fails."""
        plaintext = crypto.decrypt(self._path.read_bytes(), self._password)
        self._entries = _deserialize(plaintext)

    def _save(self, entries: dict, password: str) -> None:
        blob = crypto.encrypt(_serialize(entries), password, self._kdf)
        _write_atomic(self._path, blob)

    def _commit(self, entries: dict) -> None:
        self._save(entries, self._password)  # raises before anything in memory changes
        self._entries = entries

    # ---- operations -------------------------------------------------------

    def add(self, site: str, username: str, password: str, notes: str = "") -> Entry:
        key = (_norm_site(site), _norm_username(username))
        _check_password(password)
        _need_str(notes, "notes")
        if key in self._entries:
            raise DuplicateEntryError(f"{key[1]} @ {key[0]} already exists")
        now = _now()
        entry = Entry(key[0], key[1], password, notes, now, now)
        self._commit({**self._entries, key: entry})
        return entry

    def get(self, site: str, username: str) -> Entry:
        key = (_norm_site(site), _norm_username(username))
        try:
            return self._entries[key]
        except KeyError:
            raise EntryNotFoundError(f"{key[1]} @ {key[0]} not found") from None

    def entries(self) -> list[Entry]:
        """All entries, sorted by site then username."""
        return [self._entries[k] for k in sorted(self._entries)]

    def update(self, site: str, username: str, *, password: str | None = None,
               notes: str | None = None) -> Entry:
        """Change an entry's password and/or notes. To rename it, delete and re-add."""
        if password is None and notes is None:
            raise ValueError("nothing to update")
        current = self.get(site, username)
        changes = {}
        if password is not None:
            changes["password"] = _check_password(password)
        if notes is not None:
            changes["notes"] = _need_str(notes, "notes")
        entry = replace(current, updated=_now(), **changes)
        self._commit({**self._entries, (entry.site, entry.username): entry})
        return entry

    def delete(self, site: str, username: str) -> None:
        entry = self.get(site, username)
        remaining = dict(self._entries)
        del remaining[(entry.site, entry.username)]
        self._commit(remaining)

    def change_master_password(self, new_password: str) -> None:
        self._save(self._entries, new_password)
        self._password = new_password
