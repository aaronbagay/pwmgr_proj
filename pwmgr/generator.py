"""Password generator with four fixed rules plus user-supplied special characters."""

import secrets
import string

MIN_LENGTH = 4  # one character from each of the four required classes


def _clean_specials(specials: str) -> str:
    """Validate the special-character string and drop duplicates (order kept)."""
    if not isinstance(specials, str) or not specials:
        raise ValueError("specials must be a non-empty string")
    for ch in specials:
        if not (ch.isascii() and ch.isprintable()) or ch.isalnum() or ch.isspace():
            raise ValueError(f"invalid special character: {ch!r}")
    return "".join(dict.fromkeys(specials))


def generate(length: int, specials: str) -> str:
    """Return a random password of ``length`` characters.

    Guarantees at least one uppercase letter, one lowercase letter, one digit
    and one character from ``specials``. Uses ``secrets`` (CSPRNG).
    """
    if isinstance(length, bool) or not isinstance(length, int):
        raise TypeError("length must be an int")
    if length < MIN_LENGTH:
        raise ValueError(f"length must be at least {MIN_LENGTH}")

    pools = [
        string.ascii_uppercase,
        string.ascii_lowercase,
        string.digits,
        _clean_specials(specials),
    ]
    allowed = "".join(pools)

    chars = [secrets.choice(p) for p in pools]
    chars += [secrets.choice(allowed) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)
