import string

import pytest

from pwmgr.generator import MIN_LENGTH, generate

SPECIALS = "!@#$%"
RUNS = 200


@pytest.mark.parametrize("length", [MIN_LENGTH, 5, 12, 32, 128])
def test_exact_length(length):
    for _ in range(RUNS):
        assert len(generate(length, SPECIALS)) == length


@pytest.mark.parametrize("length", [MIN_LENGTH, 8, 16, 64])
def test_contains_every_required_class(length):
    for _ in range(RUNS):
        pw = generate(length, SPECIALS)
        assert any(c in string.ascii_uppercase for c in pw)
        assert any(c in string.ascii_lowercase for c in pw)
        assert any(c in string.digits for c in pw)
        assert any(c in SPECIALS for c in pw)


def test_only_allowed_characters():
    allowed = set(string.ascii_letters + string.digits + SPECIALS)
    for _ in range(RUNS):
        assert set(generate(24, SPECIALS)) <= allowed


def test_min_length_uses_each_class_exactly_once():
    for _ in range(RUNS):
        pw = generate(MIN_LENGTH, SPECIALS)
        assert sorted(
            [
                sum(c in string.ascii_uppercase for c in pw),
                sum(c in string.ascii_lowercase for c in pw),
                sum(c in string.digits for c in pw),
                sum(c in SPECIALS for c in pw),
            ]
        ) == [1, 1, 1, 1]


def test_single_special_character_allowed():
    for _ in range(RUNS):
        pw = generate(10, "-")
        assert "-" in pw
        assert set(pw) <= set(string.ascii_letters + string.digits + "-")


def test_duplicate_specials_are_accepted():
    pw = generate(12, "!!!@@@")
    assert any(c in "!@" for c in pw)


def test_outputs_differ():
    assert len({generate(20, SPECIALS) for _ in range(RUNS)}) == RUNS


def test_required_chars_are_not_positionally_fixed():
    # If the guaranteed characters were never shuffled, position 0 would
    # always be uppercase. Over many runs it must vary across classes.
    first_is_upper = {generate(12, SPECIALS)[0] in string.ascii_uppercase for _ in range(RUNS)}
    assert first_is_upper == {True, False}


@pytest.mark.parametrize("length", [-1, 0, 1, MIN_LENGTH - 1])
def test_length_below_minimum_rejected(length):
    with pytest.raises(ValueError):
        generate(length, SPECIALS)


@pytest.mark.parametrize("length", [8.0, "8", None, True])
def test_non_int_length_rejected(length):
    with pytest.raises(TypeError):
        generate(length, SPECIALS)


@pytest.mark.parametrize("specials", ["", None, 123])
def test_empty_or_non_string_specials_rejected(specials):
    with pytest.raises(ValueError):
        generate(12, specials)


@pytest.mark.parametrize("specials", ["a", "!1", "! ", "!\t", "é", "!\n"])
def test_invalid_special_characters_rejected(specials):
    with pytest.raises(ValueError):
        generate(12, specials)
