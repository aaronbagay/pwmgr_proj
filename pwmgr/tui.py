"""Terminal user interface (Textual)."""

import asyncio
from pathlib import Path

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.coordinate import Coordinate
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, Static

from .clipboard import Clipboard, make_clipboard
from .crypto import CryptoError, DecryptionError
from .generator import generate
from . import sync as sync_mod
from .vault import Entry, Vault, VaultError

MIN_MASTER_LEN = 12
DEFAULT_SPECIALS = "!@#$%^&*()-_=+?"
DEFAULT_GEN_LENGTH = 20
CLIPBOARD_SECONDS = 30


class UnlockScreen(Screen):
    """Unlock an existing vault, or create one if the file does not exist yet."""

    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        self.creating = not path.exists()
        self._busy = False

    def compose(self) -> ComposeResult:
        with Vertical(id="unlock"):
            yield Label("Create new vault" if self.creating else "Unlock vault", id="unlock-title")
            yield Label(str(self.path), id="unlock-path")
            yield Input(password=True, placeholder="Master password", id="master")
            if self.creating:
                yield Input(password=True, placeholder="Confirm master password", id="confirm")
                yield Label(f"At least {MIN_MASTER_LEN} characters. It cannot be recovered if forgotten.",
                            id="unlock-hint")
            yield Label("", id="error", classes="error")
            yield Button("Create" if self.creating else "Unlock", id="go", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#master", Input).focus()

    @on(Input.Submitted)
    async def _submitted(self, event: Input.Submitted) -> None:
        if self.creating and event.input.id == "master":
            self.query_one("#confirm", Input).focus()
        else:
            await self._submit()

    @on(Button.Pressed, "#go")
    async def _pressed(self) -> None:
        await self._submit()

    def _error(self, message: str) -> None:
        self.query_one("#error", Label).update(message)

    async def _submit(self) -> None:
        if self._busy:
            return
        password = self.query_one("#master", Input).value
        if self.creating:
            if len(password) < MIN_MASTER_LEN:
                return self._error(f"Master password must be at least {MIN_MASTER_LEN} characters.")
            if password != self.query_one("#confirm", Input).value:
                return self._error("Passwords do not match.")
        elif not password:
            return self._error("Enter the master password.")

        self._busy = True
        self._error("Working...")
        app: PwmgrApp = self.app  # type: ignore[assignment]
        try:
            factory = Vault.create if self.creating else Vault.open
            vault = await asyncio.to_thread(factory, self.path, password, app.kdf)
        except DecryptionError:
            self._error("Wrong master password, or the file was modified.")
        except (CryptoError, VaultError) as exc:
            self._error(f"Not a valid vault file: {exc}")
        except OSError as exc:
            self._error(f"File error: {exc}")
        else:
            app.unlocked(vault)
        finally:
            self._busy = False


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [Binding("y", "yes", "Yes"), Binding("n,escape", "no", "No")]

    def __init__(self, message: str):
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self.message, markup=False)
            with Horizontal(classes="buttons"):
                yield Button("Yes", id="yes", variant="error")
                yield Button("No", id="no")

    @on(Button.Pressed, "#yes")
    def action_yes(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#no")
    def action_no(self) -> None:
        self.dismiss(False)


class EntryScreen(ModalScreen[bool]):
    """Add or edit form. ``submit(values)`` returns an error message, or None on success."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, submit, entry: Entry | None = None):
        super().__init__()
        self.title_text = title
        self._submit = submit
        self.entry = entry

    def compose(self) -> ComposeResult:
        e = self.entry
        with Vertical(id="dialog"):
            yield Label(self.title_text, markup=False)
            yield Label("Site")
            yield Input(e.site if e else "", id="site", disabled=e is not None)
            yield Label("Username")
            yield Input(e.username if e else "", id="username", disabled=e is not None)
            yield Label("Password")
            yield Input(e.password if e else "", id="password", password=True)
            with Horizontal(classes="gen"):
                yield Input(str(DEFAULT_GEN_LENGTH), id="length", type="integer", classes="small")
                yield Input(DEFAULT_SPECIALS, id="specials")
                yield Button("Generate", id="generate")
                yield Button("Show", id="show")
            yield Label("Notes")
            yield Input(e.notes if e else "", id="notes")
            yield Label("", id="error", classes="error")
            with Horizontal(classes="buttons"):
                yield Button("Save", id="save", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#password" if self.entry else "#site", Input).focus()

    def _error(self, message: str) -> None:
        self.query_one("#error", Label).update(Text(message))

    @on(Button.Pressed, "#generate")
    def _generate(self) -> None:
        try:
            pw = generate(int(self.query_one("#length", Input).value or "0"),
                          self.query_one("#specials", Input).value)
        except (ValueError, TypeError) as exc:
            return self._error(str(exc))
        field = self.query_one("#password", Input)
        field.value = pw
        field.password = False  # show what was generated
        self.query_one("#show", Button).label = "Hide"
        self._error("")

    @on(Button.Pressed, "#show")
    def _toggle_show(self) -> None:
        field = self.query_one("#password", Input)
        field.password = not field.password
        self.query_one("#show", Button).label = "Show" if field.password else "Hide"

    @on(Input.Submitted, "#notes")
    @on(Button.Pressed, "#save")
    def _save(self) -> None:
        values = {name: self.query_one(f"#{name}", Input).value
                  for name in ("site", "username", "password", "notes")}
        error = self._submit(values)
        if error:
            self._error(error)
        else:
            self.dismiss(True)

    @on(Button.Pressed, "#cancel")
    def action_cancel(self) -> None:
        self.dismiss(False)


class MainScreen(Screen):
    BINDINGS = [
        Binding("a", "add", "Add"),
        Binding("e", "edit", "Edit"),
        Binding("d", "delete", "Delete"),
        Binding("c", "copy_password", "Copy password"),
        Binding("u", "copy_username", "Copy username"),
        Binding("v", "reveal", "Reveal"),
        Binding("slash", "search", "Search"),
        Binding("escape", "focus_table", "Back", show=False),
        Binding("s", "sync", "Sync"),
        Binding("l", "lock", "Lock"),
        Binding("q", "app.quit", "Quit"),
    ]

    def __init__(self):
        super().__init__()
        self._shown: list[Entry] = []
        self._reveal = False

    @property
    def vault(self) -> Vault:
        return self.app.vault  # type: ignore[attr-defined]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Input(placeholder="Search site or username  (press / to focus)", id="search")
        yield DataTable(id="table", cursor_type="row", zebra_stripes=True)
        yield Static("", id="detail")
        yield Footer()

    def on_mount(self) -> None:
        self.title = "pwmgr"
        table = self.query_one("#table", DataTable)
        table.add_columns("Site", "Username", "Updated")
        self.refresh_table()
        table.focus()

    # ---- display -----------------------------------------------------------

    def selected(self) -> Entry | None:
        table = self.query_one("#table", DataTable)
        i = table.cursor_row
        return self._shown[i] if table.row_count and 0 <= i < len(self._shown) else None

    def refresh_table(self, keep: tuple[str, str] | None = None) -> None:
        query = self.query_one("#search", Input).value.strip().casefold()
        self._shown = [e for e in self.vault.entries()
                       if query in e.site.casefold() or query in e.username.casefold()]
        table = self.query_one("#table", DataTable)
        table.clear()
        for e in self._shown:
            table.add_row(e.site, e.username, e.updated[:10])
        if keep:
            for i, e in enumerate(self._shown):
                if (e.site, e.username) == keep:
                    table.move_cursor(row=i)
                    break
        self._reveal = False
        self._update_detail()

    def _update_detail(self) -> None:
        e = self.selected()
        detail = self.query_one("#detail", Static)
        if e is None:
            detail.update(Text("No entries. Press 'a' to add one." if not self._shown else ""))
            return
        pw = e.password if self._reveal else "\u2022" * 12
        detail.update(Text(
            f"Site:      {e.site}\nUsername:  {e.username}\nPassword:  {pw}\n"
            f"Notes:     {e.notes}\nCreated:   {e.created}\nUpdated:   {e.updated}"))

    @on(DataTable.RowHighlighted)
    def _highlighted(self) -> None:
        self._reveal = False
        self._update_detail()

    @on(Input.Changed, "#search")
    def _search_changed(self) -> None:
        self.refresh_table()

    @on(Input.Submitted, "#search")
    def _search_submitted(self) -> None:
        self.action_focus_table()

    # ---- actions -----------------------------------------------------------

    def action_search(self) -> None:
        self.query_one("#search", Input).focus()

    def action_focus_table(self) -> None:
        self.query_one("#table", DataTable).focus()

    def action_reveal(self) -> None:
        self._reveal = not self._reveal
        self._update_detail()

    def _busy(self) -> bool:
        if self.app.syncing:  # type: ignore[attr-defined]
            self.app.notify("Sync in progress, try again in a moment.", severity="warning")
        return self.app.syncing  # type: ignore[attr-defined]

    def action_add(self) -> None:
        if self._busy():
            return
        created: list[tuple[str, str]] = []

        def submit(v: dict) -> str | None:
            try:
                e = self.vault.add(v["site"], v["username"], v["password"], v["notes"])
            except (VaultError, ValueError, TypeError, OSError) as exc:
                return str(exc)
            created.append((e.site, e.username))
            return None

        self.app.push_screen(
            EntryScreen("Add entry", submit),
            lambda ok: ok and self.refresh_table(keep=created[-1]))

    def action_edit(self) -> None:
        entry = self.selected()
        if entry is None or self._busy():
            return

        def submit(v: dict) -> str | None:
            try:
                self.vault.update(entry.site, entry.username, password=v["password"], notes=v["notes"])
            except (VaultError, ValueError, TypeError, OSError) as exc:
                return str(exc)
            return None

        self.app.push_screen(
            EntryScreen("Edit entry", submit, entry),
            lambda ok: ok and self.refresh_table(keep=(entry.site, entry.username)))

    def action_delete(self) -> None:
        entry = self.selected()
        if entry is None or self._busy():
            return

        def done(yes: bool | None) -> None:
            if not yes:
                return
            try:
                self.vault.delete(entry.site, entry.username)
            except (VaultError, OSError) as exc:
                self.app.notify(f"Delete failed: {exc}", severity="error")
                return
            self.refresh_table()

        self.app.push_screen(ConfirmScreen(f"Delete {entry.username} @ {entry.site}?"), done)

    def action_copy_password(self) -> None:
        if (e := self.selected()):
            self.app.copy_secret(e.password, "Password")  # type: ignore[attr-defined]

    def action_copy_username(self) -> None:
        if (e := self.selected()):
            self.app.copy_secret(e.username, "Username")  # type: ignore[attr-defined]

    def action_lock(self) -> None:
        if not self._busy():
            self.app.lock()  # type: ignore[attr-defined]

    def action_sync(self) -> None:
        app: PwmgrApp = self.app  # type: ignore[assignment]
        if app.syncing:
            return
        app.syncing = True
        app.notify("Syncing...")
        # A worker, so the UI keeps responding while git talks to the network.
        self.run_worker(self._sync(), group="sync")

    async def _sync(self) -> None:
        app: PwmgrApp = self.app  # type: ignore[assignment]
        try:
            result = await asyncio.to_thread(app.sync_func, app.path)
            if result.pulled:
                keep = (e.site, e.username) if (e := self.selected()) else None
                app.vault.reload()
                self.refresh_table(keep=keep)
            app.notify(result.message)
        except sync_mod.SyncConflict as exc:
            app.notify(str(exc), severity="error", timeout=15)
        except sync_mod.SyncError as exc:
            app.notify(f"Sync failed: {exc}", severity="error", timeout=10)
        except (CryptoError, VaultError) as exc:
            app.notify(f"Pulled vault could not be opened ({exc}). Lock and unlock with the "
                       "master password it was saved with.", severity="error", timeout=15)
        finally:
            app.syncing = False


class PwmgrApp(App):
    TITLE = "pwmgr"
    CSS = """
    #unlock, #dialog { width: 72; max-width: 100%; height: auto; max-height: 100%; overflow-y: auto;
                       border: round $accent; padding: 1 2; background: $surface; }
    #dialog Input { border: none; height: 1; padding: 0 1; }
    #dialog Button { border: none; height: 1; }
    UnlockScreen, EntryScreen, ConfirmScreen { align: center middle; }
    #unlock-title { text-style: bold; margin-bottom: 1; }
    #unlock-path, #unlock-hint { color: $text-muted; }
    .error { color: $error; height: auto; }
    .buttons { height: auto; margin-top: 1; }
    .buttons Button { margin-right: 2; }
    .gen { height: auto; }
    .gen .small { width: 8; }
    .gen #specials { width: 1fr; }
    .gen Button { margin-left: 1; min-width: 0; }
    .gen #generate { width: 14; }
    .gen #show { width: 10; }
    #search { margin: 0 1; }
    #table { height: 1fr; }
    #detail { height: 8; border-top: solid $accent; padding: 0 1; }
    """

    def __init__(self, path, kdf: dict | None = None, clipboard: Clipboard | None = None,
                 clipboard_seconds: float = CLIPBOARD_SECONDS, sync_func=None):
        super().__init__()
        self.sync_func = sync_func or sync_mod.sync
        self.syncing = False
        self.path = Path(path)
        self.kdf = kdf
        self.vault: Vault | None = None
        self.clipboard_seconds = clipboard_seconds
        self.clip = clipboard or make_clipboard(self.copy_to_clipboard)
        self._clear_timer = None

    def on_mount(self) -> None:
        self.push_screen(UnlockScreen(self.path))

    def unlocked(self, vault: Vault) -> None:
        self.vault = vault
        self.switch_screen(MainScreen())

    def lock(self) -> None:
        self._clear_clipboard(announce=False)
        self.vault = None
        self.switch_screen(UnlockScreen(self.path))

    def copy_secret(self, text: str, what: str) -> None:
        """Copy to the clipboard and schedule it to be cleared."""
        self.clip.copy(text)
        if self._clear_timer is not None:
            self._clear_timer.stop()
        self._clear_timer = self.set_timer(self.clipboard_seconds, self._clear_clipboard)
        self.notify(f"{what} copied. Clipboard clears in {int(self.clipboard_seconds)}s.")

    def _clear_clipboard(self, announce: bool = True) -> None:
        if self._clear_timer is not None:
            self._clear_timer.stop()
            self._clear_timer = None
        if self.clip.clear() and announce:
            self.notify("Clipboard cleared.")

    async def action_quit(self) -> None:
        self._clear_clipboard(announce=False)
        self.exit()
