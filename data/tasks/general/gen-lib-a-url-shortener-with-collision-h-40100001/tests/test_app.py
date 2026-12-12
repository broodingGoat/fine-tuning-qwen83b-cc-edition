import hashlib

import pytest

from app import URLShortener


@pytest.mark.functional
def test_round_trip_and_default_base():
    shortener = URLShortener()
    target = "https://example.org/docs?q=1#part"
    short = shortener.shorten(target)
    digest = hashlib.sha256(target.encode("utf-8")).hexdigest()
    assert short == f"https://sho.rt/{digest[:6]}"
    assert shortener.resolve(short) == target


@pytest.mark.functional
def test_custom_base_and_trailing_slashes():
    shortener = URLShortener("http://s.example/path///", 4)
    short = shortener.shorten("http://example.org/")
    assert short.startswith("http://s.example/path/")
    assert not short.startswith("http://s.example/path//")
    assert shortener.resolve(short) == "http://example.org/"


@pytest.mark.functional
def test_duplicate_target_keeps_its_code():
    shortener = URLShortener(code_length=2)
    target = "https://example.org/a"
    first = shortener.shorten(target)
    assert shortener.shorten(target) == first
    assert shortener.resolve(first) == target


@pytest.mark.functional
def test_collision_extends_digest_and_preserves_both_urls():
    shortener = URLShortener(code_length=1)
    seen = {}
    for number in range(100):
        target = f"https://example.org/item/{number}"
        digest = hashlib.sha256(target.encode("utf-8")).hexdigest()
        if digest[0] in seen:
            first_target = seen[digest[0]]
            break
        seen[digest[0]] = target

    first_short = shortener.shorten(first_target)
    second_short = shortener.shorten(target)
    assert first_short.endswith("/" + digest[0])
    assert second_short.endswith("/" + digest[:2]) or len(second_short.rsplit("/", 1)[1]) > 2
    assert second_short != first_short
    assert shortener.resolve(first_short) == first_target
    assert shortener.resolve(second_short) == target
    assert shortener.shorten(first_target) == first_short


@pytest.mark.functional
def test_code_length_boundaries():
    target = "https://example.org/"
    for length in (1, 64):
        shortener = URLShortener(code_length=length)
        code = shortener.shorten(target).rsplit("/", 1)[1]
        assert len(code) == length
        assert shortener.resolve("https://sho.rt/" + code) == target


@pytest.mark.functional
def test_invalid_code_lengths():
    for value in (0, -1, 65):
        with pytest.raises(ValueError):
            URLShortener(code_length=value)
    for value in (True, 2.5, "6", None):
        with pytest.raises(TypeError):
            URLShortener(code_length=value)


@pytest.mark.functional
def test_invalid_base_urls():
    for value in (
        "",
        "example.org",
        "ftp://example.org",
        "https://",
        "https://u:p@example.org",
        "https://example.org?q=1",
        "https://example.org#part",
        "https://exa mple.org",
    ):
        with pytest.raises(ValueError):
            URLShortener(base_url=value)
    with pytest.raises(TypeError):
        URLShortener(base_url=None)


@pytest.mark.functional
def test_invalid_target_urls():
    shortener = URLShortener()
    for value in ("", "/relative", "ftp://example.org", "https://", "https://example.org/a b"):
        with pytest.raises(ValueError):
            shortener.shorten(value)
    for value in (None, 42):
        with pytest.raises(TypeError):
            shortener.shorten(value)


@pytest.mark.functional
def test_empty_and_malformed_short_urls():
    shortener = URLShortener(code_length=2)
    for value in ("", "ab", "https://other.example/ab", "https://sho.rt/", "https://sho.rt/a",
                  "https://sho.rt/AB", "https://sho.rt/gg", "https://sho.rt/ab/"):
        with pytest.raises(ValueError):
            shortener.resolve(value)
    with pytest.raises(TypeError):
        shortener.resolve(None)


@pytest.mark.functional
def test_unknown_code_and_instance_isolation():
    first = URLShortener(code_length=2)
    second = URLShortener(code_length=2)
    short = first.shorten("https://example.org/a")
    with pytest.raises(KeyError):
        second.resolve(short)
    with pytest.raises(KeyError):
        first.resolve("https://sho.rt/" + "f" * 64)


@pytest.mark.functional
def test_distinct_urls_preserved_without_normalization():
    shortener = URLShortener()
    a = "https://example.org/path"
    b = "https://example.org/path/"
    short_a = shortener.shorten(a)
    short_b = shortener.shorten(b)
    assert short_a != short_b
    assert shortener.resolve(short_a) == a
    assert shortener.resolve(short_b) == b
