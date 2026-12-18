"""Clipboard helper that can clear what it copied, without clobbering newer content."""

from typing import Callable, Optional
import pyperclip

class Clipboard:
    """Wraps a copy function and an optional paste function.

    ``clear()`` blanks the clipboard only if it still holds what we put there.
    When ``paste`` is unavailable (e.g. terminal OSC 52), it blanks unconditionally,
    because there is no way to check.
    """

    def __init__(self, copy: Callable[[str], None], paste: Optional[Callable[[], str]] = None):
        self._copy = copy
        self._paste = paste
        self._last: Optional[str] = None

    def copy(self, text: str) -> None:
        self._copy(text)
        self._last = text

    def clear(self) -> bool:
        """Return True if the clipboard was blanked."""
        if self._last is None:
            return False
        last, self._last = self._last, None
        if self._paste is not None:
            try:
                current = self._paste()
            except Exception:
                current = None
            if current is not None and current != last:
                return False  # the user copied something else since; leave it alone
        self._copy("")
        return True


def make_clipboard(fallback_copy: Callable[[str], None]) -> Clipboard:
    """Use the system clipboard via pyperclip if it works, else ``fallback_copy``."""
    try:
        import pyperclip

        pyperclip.paste()  # raises if no clipboard mechanism is available
        return Clipboard(pyperclip.copy, pyperclip.paste)
    except Exception:
        return Clipboard(fallback_copy)
