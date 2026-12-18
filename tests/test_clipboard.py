from pwmgr.clipboard import Clipboard, make_clipboard


class Fake:
    def __init__(self):
        self.value = "initial"

    def copy(self, text):
        self.value = text

    def paste(self):
        return self.value


def test_copy_puts_text_on_clipboard():
    f = Fake()
    Clipboard(f.copy, f.paste).copy("secret")
    assert f.value == "secret"


def test_clear_blanks_what_we_copied():
    f = Fake()
    c = Clipboard(f.copy, f.paste)
    c.copy("secret")
    assert c.clear() is True
    assert f.value == ""


def test_clear_leaves_newer_user_content_alone():
    f = Fake()
    c = Clipboard(f.copy, f.paste)
    c.copy("secret")
    f.value = "something the user copied later"
    assert c.clear() is False
    assert f.value == "something the user copied later"


def test_clear_is_noop_when_nothing_was_copied():
    f = Fake()
    c = Clipboard(f.copy, f.paste)
    assert c.clear() is False
    assert f.value == "initial"


def test_clear_only_works_once():
    f = Fake()
    c = Clipboard(f.copy, f.paste)
    c.copy("secret")
    assert c.clear() is True
    f.value = "later"
    assert c.clear() is False
    assert f.value == "later"


def test_clear_without_paste_blanks_unconditionally():
    calls = []
    c = Clipboard(calls.append)
    c.copy("secret")
    assert c.clear() is True
    assert calls == ["secret", ""]


def test_clear_when_paste_raises_still_blanks():
    f = Fake()

    def bad_paste():
        raise RuntimeError("no clipboard")

    c = Clipboard(f.copy, bad_paste)
    c.copy("secret")
    assert c.clear() is True
    assert f.value == ""


def test_second_copy_replaces_first():
    f = Fake()
    c = Clipboard(f.copy, f.paste)
    c.copy("one")
    c.copy("two")
    assert c.clear() is True
    assert f.value == ""


def test_make_clipboard_falls_back_when_pyperclip_unusable(monkeypatch):
    import pyperclip

    def broken():
        raise pyperclip.PyperclipException("no mechanism")

    monkeypatch.setattr(pyperclip, "paste", broken)
    sink = []
    c = make_clipboard(sink.append)
    c.copy("x")
    assert sink == ["x"]
