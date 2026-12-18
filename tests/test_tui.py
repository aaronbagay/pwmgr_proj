import asyncio
import string
import time

import pytest
from textual.widgets import Button, DataTable, Input, Label, Static

from pwmgr import vault as vault_mod
from pwmgr.clipboard import Clipboard
from pwmgr.tui import (
    ConfirmScreen,
    EntryScreen,
    MainScreen,
    PwmgrApp,
    UnlockScreen,
)
from pwmgr.vault import Vault

FAST = {"t": 1, "m": 1024, "p": 1}
MASTER = "a-long-master-password"
SIZE = (120, 50)


class FakeClip:
    def __init__(self):
        self.value = "untouched"
        self.clip = Clipboard(self._copy, self._paste)

    def _copy(self, text):
        self.value = text

    def _paste(self):
        return self.value


@pytest.fixture
def path(tmp_path):
    return tmp_path / "vault.pwm"


@pytest.fixture
def fake():
    return FakeClip()


def run(coro):
    return asyncio.run(coro)


def make_app(path, fake, seconds=30):
    return PwmgrApp(path, kdf=FAST, clipboard=fake.clip, clipboard_seconds=seconds)


async def wait_until(pilot, cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        await pilot.pause(0.02)
    raise AssertionError("timed out waiting for condition")


async def unlock(app, pilot, password=MASTER, create=False):
    scr = app.screen
    assert isinstance(scr, UnlockScreen)
    scr.query_one("#master", Input).value = password
    if create:
        scr.query_one("#confirm", Input).value = password
    await pilot.click("#go")
    await wait_until(pilot, lambda: isinstance(app.screen, MainScreen))


def seed(path, *entries):
    v = Vault.create(path, MASTER, FAST)
    for site, user, pw, *rest in entries:
        v.add(site, user, pw, rest[0] if rest else "")
    return v


def rows(app):
    return app.screen.query_one("#table", DataTable).row_count


def detail_text(app):
    return str(app.screen.query_one("#detail", Static).content)


def error_text(app):
    return str(app.screen.query_one("#error", Label).content)


async def fill_entry(app, site, user, pw, notes=""):
    scr = app.screen
    assert isinstance(scr, EntryScreen)
    for name, val in (("site", site), ("username", user), ("password", pw), ("notes", notes)):
        scr.query_one(f"#{name}", Input).value = val


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    import itertools
    ticks = itertools.count(1)
    monkeypatch.setattr(vault_mod, "_now", lambda: f"2026-01-01T00:00:{next(ticks):02d}+00:00")


# ---- unlock / create ------------------------------------------------------

def test_creating_a_vault(path, fake):
    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            assert app.screen.creating
            await unlock(app, pilot, create=True)
            assert path.exists()
            assert app.vault is not None
            assert rows(app) == 0
    run(go())
    assert Vault.open(path, MASTER, FAST).entries() == []


def test_create_rejects_short_master_password(path, fake):
    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            app.screen.query_one("#master", Input).value = "short"
            app.screen.query_one("#confirm", Input).value = "short"
            await pilot.click("#go")
            await pilot.pause(0.1)
            assert isinstance(app.screen, UnlockScreen)
            assert "at least 12" in error_text(app)
    run(go())
    assert not path.exists()


def test_create_rejects_mismatched_confirmation(path, fake):
    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            app.screen.query_one("#master", Input).value = MASTER
            app.screen.query_one("#confirm", Input).value = MASTER + "x"
            await pilot.click("#go")
            await pilot.pause(0.1)
            assert isinstance(app.screen, UnlockScreen)
            assert "do not match" in error_text(app)
    run(go())
    assert not path.exists()


def test_unlock_shows_entries(path, fake):
    seed(path, ("example.com", "alice", "pw1"), ("b.org", "bob", "pw2"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            assert not app.screen.creating
            await unlock(app, pilot)
            assert rows(app) == 2
    run(go())


def test_wrong_master_password_stays_locked(path, fake):
    seed(path, ("example.com", "alice", "pw1"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            app.screen.query_one("#master", Input).value = "not-the-password"
            await pilot.click("#go")
            await wait_until(pilot, lambda: "Wrong master" in error_text(app))
            assert isinstance(app.screen, UnlockScreen)
            assert app.vault is None
    run(go())


def test_garbage_file_reports_invalid_vault(path, fake):
    path.write_bytes(b"this is not a vault file at all, just text")

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            app.screen.query_one("#master", Input).value = MASTER
            await pilot.click("#go")
            await wait_until(pilot, lambda: "Not a valid vault" in error_text(app))
            assert isinstance(app.screen, UnlockScreen)
    run(go())


def test_enter_key_submits_unlock(path, fake):
    seed(path, ("example.com", "alice", "pw1"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await pilot.press(*MASTER)  # real keystrokes into the focused field
            await pilot.press("enter")
            await wait_until(pilot, lambda: isinstance(app.screen, MainScreen))
    run(go())


# ---- add ------------------------------------------------------------------

def test_add_entry(path, fake):
    seed(path)

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("a")
            await fill_entry(app, "Example.com", "alice", "pw1", "hello")
            await pilot.click("#save")
            await wait_until(pilot, lambda: isinstance(app.screen, MainScreen))
            assert rows(app) == 1
            assert "alice" in detail_text(app)
    run(go())
    e = Vault.open(path, MASTER, FAST).get("example.com", "alice")
    assert (e.password, e.notes) == ("pw1", "hello")


def test_add_duplicate_shows_error_and_keeps_dialog_open(path, fake):
    seed(path, ("example.com", "alice", "pw1"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("a")
            await fill_entry(app, "example.com", "alice", "other")
            await pilot.click("#save")
            await pilot.pause(0.1)
            assert isinstance(app.screen, EntryScreen)
            assert "already exists" in error_text(app)
    run(go())
    assert Vault.open(path, MASTER, FAST).get("example.com", "alice").password == "pw1"


@pytest.mark.parametrize("site,user,pw", [("", "u", "p"), ("s", "", "p"), ("s", "u", "")])
def test_add_with_empty_field_shows_error(path, fake, site, user, pw):
    seed(path)

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("a")
            await fill_entry(app, site, user, pw)
            await pilot.click("#save")
            await pilot.pause(0.1)
            assert isinstance(app.screen, EntryScreen)
            assert "empty" in error_text(app)
    run(go())
    assert Vault.open(path, MASTER, FAST).entries() == []


def test_cancel_add_changes_nothing(path, fake):
    seed(path)

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("a")
            await fill_entry(app, "example.com", "alice", "pw1")
            await pilot.press("escape")
            await wait_until(pilot, lambda: isinstance(app.screen, MainScreen))
            assert rows(app) == 0
    run(go())
    assert Vault.open(path, MASTER, FAST).entries() == []


# ---- generate -------------------------------------------------------------

def test_generate_fills_valid_password(path, fake):
    seed(path)

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("a")
            scr = app.screen
            scr.query_one("#length", Input).value = "24"
            scr.query_one("#specials", Input).value = "!@"
            await pilot.click("#generate")
            await pilot.pause(0.05)
            field = scr.query_one("#password", Input)
            pw = field.value
            assert len(pw) == 24
            assert any(c in string.ascii_uppercase for c in pw)
            assert any(c in string.ascii_lowercase for c in pw)
            assert any(c in string.digits for c in pw)
            assert any(c in "!@" for c in pw)
            assert field.password is False  # revealed so the user can see it
    run(go())


@pytest.mark.parametrize("length,specials,msg", [("3", "!", "at least"), ("12", "", "specials"),
                                                 ("12", "a", "invalid special")])
def test_generate_with_bad_settings_shows_error(path, fake, length, specials, msg):
    seed(path)

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("a")
            scr = app.screen
            scr.query_one("#length", Input).value = length
            scr.query_one("#specials", Input).value = specials
            await pilot.click("#generate")
            await pilot.pause(0.05)
            assert msg in error_text(app)
            assert scr.query_one("#password", Input).value == ""
    run(go())


def test_show_button_toggles_password_visibility(path, fake):
    seed(path)

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("a")
            field = app.screen.query_one("#password", Input)
            assert field.password is True
            await pilot.click("#show")
            assert field.password is False
            await pilot.pause(0.3)  # Textual buttons ignore clicks during their press animation
            await pilot.click("#show")
            assert field.password is True
    run(go())


# ---- edit -----------------------------------------------------------------

def test_edit_entry(path, fake):
    seed(path, ("example.com", "alice", "old", "n"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("e")
            scr = app.screen
            assert isinstance(scr, EntryScreen)
            assert scr.query_one("#site", Input).disabled
            assert scr.query_one("#username", Input).disabled
            assert scr.query_one("#password", Input).value == "old"
            scr.query_one("#password", Input).value = "new"
            scr.query_one("#notes", Input).value = "changed"
            await pilot.click("#save")
            await wait_until(pilot, lambda: isinstance(app.screen, MainScreen))
    run(go())
    e = Vault.open(path, MASTER, FAST).get("example.com", "alice")
    assert (e.password, e.notes) == ("new", "changed")


def test_edit_with_nothing_selected_does_nothing(path, fake):
    seed(path)

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("e", "d", "c")
            await pilot.pause(0.05)
            assert isinstance(app.screen, MainScreen)
    run(go())


def test_edit_targets_the_highlighted_row(path, fake):
    seed(path, ("a.com", "u", "pa"), ("b.com", "u", "pb"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("down", "e")
            scr = app.screen
            assert scr.query_one("#site", Input).value == "b.com"
    run(go())


# ---- delete ---------------------------------------------------------------

def test_delete_confirmed(path, fake):
    seed(path, ("a.com", "u", "pa"), ("b.com", "u", "pb"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("d")
            assert isinstance(app.screen, ConfirmScreen)
            await pilot.press("y")
            await wait_until(pilot, lambda: isinstance(app.screen, MainScreen))
            assert rows(app) == 1
    run(go())
    assert [e.site for e in Vault.open(path, MASTER, FAST).entries()] == ["b.com"]


@pytest.mark.parametrize("key", ["n", "escape"])
def test_delete_declined(path, fake, key):
    seed(path, ("a.com", "u", "pa"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("d", key)
            await wait_until(pilot, lambda: isinstance(app.screen, MainScreen))
            assert rows(app) == 1
    run(go())
    assert len(Vault.open(path, MASTER, FAST).entries()) == 1


# ---- clipboard ------------------------------------------------------------

def test_copy_password_then_auto_clear(path, fake):
    seed(path, ("a.com", "alice", "the-password"))

    async def go():
        app = make_app(path, fake, seconds=0.3)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("c")
            assert fake.value == "the-password"
            await wait_until(pilot, lambda: fake.value == "", timeout=3)
    run(go())


def test_copy_username(path, fake):
    seed(path, ("a.com", "alice", "the-password"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("u")
            assert fake.value == "alice"
    run(go())


def test_auto_clear_does_not_clobber_newer_clipboard(path, fake):
    seed(path, ("a.com", "alice", "the-password"))

    async def go():
        app = make_app(path, fake, seconds=0.2)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("c")
            fake.value = "user copied this later"
            await pilot.pause(0.6)
            assert fake.value == "user copied this later"
    run(go())


def test_default_clipboard_timeout_is_30_seconds(path, fake):
    assert PwmgrApp(path, clipboard=fake.clip).clipboard_seconds == 30


def test_second_copy_restarts_the_timer(path, fake):
    seed(path, ("a.com", "alice", "the-password"))

    async def go():
        app = make_app(path, fake, seconds=0.5)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("c")
            await pilot.pause(0.3)
            await pilot.press("u")  # restarts the countdown
            await pilot.pause(0.3)
            assert fake.value == "alice"  # 0.6s since first copy, only 0.3s since second
            await wait_until(pilot, lambda: fake.value == "", timeout=3)
    run(go())


def test_quit_clears_clipboard(path, fake):
    seed(path, ("a.com", "alice", "the-password"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("c")
            assert fake.value == "the-password"
            await pilot.press("q")
            await pilot.pause(0.1)
    run(go())
    assert fake.value == ""


# ---- lock -----------------------------------------------------------------

def test_lock_clears_clipboard_and_vault_and_requires_password_again(path, fake):
    seed(path, ("a.com", "alice", "the-password"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("c")
            await pilot.press("l")
            await wait_until(pilot, lambda: isinstance(app.screen, UnlockScreen))
            assert app.vault is None
            assert fake.value == ""
            assert app.screen.query_one("#master", Input).value == ""
            await unlock(app, pilot)
            assert rows(app) == 1
    run(go())


# ---- display, search ------------------------------------------------------

def test_password_hidden_until_revealed(path, fake):
    seed(path, ("a.com", "alice", "the-password"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            assert "the-password" not in detail_text(app)
            await pilot.press("v")
            assert "the-password" in detail_text(app)
            await pilot.press("v")
            assert "the-password" not in detail_text(app)
    run(go())


def test_reveal_resets_when_selection_changes(path, fake):
    seed(path, ("a.com", "u", "pw-a"), ("b.com", "u", "pw-b"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("v")
            assert "pw-a" in detail_text(app)
            await pilot.press("down")
            await pilot.pause(0.05)
            assert "pw-a" not in detail_text(app) and "pw-b" not in detail_text(app)
    run(go())


def test_table_never_shows_passwords(path, fake):
    seed(path, ("a.com", "alice", "the-password"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            table = app.screen.query_one("#table", DataTable)
            cells = [str(c) for r in range(table.row_count) for c in table.get_row_at(r)]
            assert "the-password" not in " ".join(cells)
    run(go())


def test_search_filters_rows(path, fake):
    seed(path, ("github.com", "alice", "1"), ("gitlab.com", "bob", "2"), ("bank.com", "alice", "3"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            assert rows(app) == 3
            search = app.screen.query_one("#search", Input)
            search.value = "git"
            await pilot.pause(0.05)
            assert rows(app) == 2
            search.value = "ALICE"
            await pilot.pause(0.05)
            assert rows(app) == 2
            search.value = "nomatch"
            await pilot.pause(0.05)
            assert rows(app) == 0
            search.value = ""
            await pilot.pause(0.05)
            assert rows(app) == 3
    run(go())


def test_typing_in_search_does_not_trigger_shortcuts(path, fake):
    seed(path, ("dall.com", "dave", "1"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("slash")
            await pilot.press("d", "a", "l")  # 'd' and 'a' are shortcuts elsewhere
            assert isinstance(app.screen, MainScreen)
            assert app.screen.query_one("#search", Input).value == "dal"
            assert rows(app) == 1
            await pilot.press("escape")
            assert app.screen.focused is app.screen.query_one("#table", DataTable)
    run(go())


def test_empty_vault_shows_hint(path, fake):
    seed(path)

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            assert "Press 'a'" in detail_text(app)
    run(go())


def test_user_text_with_markup_characters_is_shown_literally(path, fake):
    seed(path, ("a.com", "[bold]alice[/bold]", "pw", "[red]notes[/red]"))

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            assert "[red]notes[/red]" in detail_text(app)
    run(go())


# ---- sync -----------------------------------------------------------------

import subprocess
import threading

from pwmgr.sync import SyncConflict, SyncError, SyncResult, sync as real_sync


def notes(app):
    return [n.message for n in app._notifications]


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def git_env(monkeypatch, tmp_path):
    empty = tmp_path / "gitconfig"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k, v in (("NAME", "Tester"), ("EMAIL", "t@example.com")):
        monkeypatch.setenv(f"GIT_AUTHOR_{k}", v)
        monkeypatch.setenv(f"GIT_COMMITTER_{k}", v)


def test_sync_key_pushes_and_pulls_with_a_real_repo(tmp_path, fake, git_env):
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    a, b = tmp_path / "A", tmp_path / "B"
    for d in (a, b):
        _git(tmp_path, "clone", "-q", str(remote), str(d))
        _git(d, "checkout", "-q", "-B", "main")
    seed(a / "vault.pwm", ("a.com", "u", "pa"))

    async def go():
        app = PwmgrApp(a / "vault.pwm", kdf=FAST, clipboard=fake.clip)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("s")
            await wait_until(pilot, lambda: any("pushed" in n for n in notes(app)))
            assert not app.syncing

            # another device adds an entry and pushes
            _git(b, "pull", "-q", "origin", "main")
            vb = Vault.open(b / "vault.pwm", MASTER, FAST)
            vb.add("b.com", "u", "pb")
            real_sync(b / "vault.pwm")

            assert rows(app) == 1
            await pilot.press("s")
            await wait_until(pilot, lambda: rows(app) == 2)
            assert any("pulled changes" in n for n in notes(app))
            assert app.vault.get("b.com", "u").password == "pb"
    run(go())


def test_sync_conflict_is_reported_and_vault_untouched(path, fake):
    seed(path, ("a.com", "u", "pa"))

    def conflict(_):
        raise SyncConflict("Both copies changed.")

    async def go():
        app = PwmgrApp(path, kdf=FAST, clipboard=fake.clip, sync_func=conflict)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("s")
            await wait_until(pilot, lambda: any("Both copies changed" in n for n in notes(app)))
            assert rows(app) == 1 and not app.syncing
    run(go())


def test_sync_error_is_reported(path, fake):
    seed(path, ("a.com", "u", "pa"))

    def broken(_):
        raise SyncError("git push failed: no route to host")

    async def go():
        app = PwmgrApp(path, kdf=FAST, clipboard=fake.clip, sync_func=broken)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("s")
            await wait_until(pilot, lambda: any("Sync failed" in n and "no route" in n for n in notes(app)))
            assert not app.syncing
    run(go())


def test_edits_are_blocked_while_syncing(path, fake):
    seed(path, ("a.com", "u", "pa"))
    release = threading.Event()

    def slow(_):
        release.wait(5)
        return SyncResult(False, False, False, "Already up to date.")

    async def go():
        app = PwmgrApp(path, kdf=FAST, clipboard=fake.clip, sync_func=slow)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("s")
            await wait_until(pilot, lambda: app.syncing)
            await pilot.press("a")
            await pilot.press("e")
            await pilot.press("d")
            await pilot.press("l")
            await pilot.pause(0.1)
            assert isinstance(app.screen, MainScreen)  # no dialog opened, not locked
            assert sum("Sync in progress" in n for n in notes(app)) >= 1
            release.set()
            await wait_until(pilot, lambda: not app.syncing)
            await pilot.press("a")
            assert isinstance(app.screen, EntryScreen)  # works again afterwards
    run(go())


def test_pulled_vault_with_different_master_password_is_reported(path, fake):
    seed(path, ("a.com", "u", "pa"))

    def changes_password(p):
        Vault.open(p, MASTER, FAST).change_master_password("some-other-master-password")
        return SyncResult(False, True, False, "Synced: pulled changes.")

    async def go():
        app = PwmgrApp(path, kdf=FAST, clipboard=fake.clip, sync_func=changes_password)
        async with app.run_test(size=SIZE) as pilot:
            await unlock(app, pilot)
            await pilot.press("s")
            await wait_until(pilot, lambda: any("could not be opened" in n for n in notes(app)))
            assert rows(app) == 1  # still showing the old in-memory entries
    run(go())


# ---- small terminals ------------------------------------------------------

@pytest.mark.parametrize("size", [(80, 24), (60, 20)])
def test_add_dialog_fits_on_a_small_terminal(path, fake, size):
    seed(path)

    async def go():
        app = make_app(path, fake)
        async with app.run_test(size=size) as pilot:
            await unlock(app, pilot)
            await pilot.press("a")
            await pilot.pause(0.05)
            screen_region = app.screen.region
            for sel in ("#site", "#password", "#generate", "#save", "#cancel"):
                w = app.screen.query_one(sel)
                assert screen_region.contains_region(w.region), f"{sel} off-screen: {w.region}"
            await fill_entry(app, "a.com", "u", "pw")
            await pilot.click("#save")  # reachable by mouse at this size
            await wait_until(pilot, lambda: isinstance(app.screen, MainScreen))
            assert rows(app) == 1
    run(go())
