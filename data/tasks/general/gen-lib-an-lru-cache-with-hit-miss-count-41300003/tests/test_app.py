import pytest

from app import LRUCache


@pytest.mark.functional
def test_empty_cache_and_missing_get():
    cache = LRUCache(2)
    assert len(cache) == 0
    assert cache.entries() == []
    assert cache.stats() == (0, 0)
    assert cache.get("absent") is None
    assert cache.get("absent", 42) == 42
    assert cache.stats() == (0, 2)


@pytest.mark.functional
def test_put_and_get_arbitrary_values():
    cache = LRUCache(2)
    marker = object()
    assert cache.put("a", None) is None
    cache.put("b", marker)
    assert cache.get("a", "fallback") is None
    assert cache.get("b") is marker
    assert len(cache) == 2
    assert cache.stats() == (2, 0)


@pytest.mark.functional
def test_get_changes_recency_before_eviction():
    cache = LRUCache(2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1
    cache.put("c", 3)
    assert cache.entries() == [("c", 3), ("a", 1)]
    assert cache.get("b", -1) == -1
    assert cache.stats() == (1, 1)


@pytest.mark.functional
def test_replacing_key_changes_recency_without_incrementing_counters():
    cache = LRUCache(2)
    cache.put("a", 1)
    cache.put("b", 2)
    cache.put("a", 3)
    assert cache.entries() == [("a", 3), ("b", 2)]
    assert cache.stats() == (0, 0)
    cache.put("c", 4)
    assert cache.entries() == [("c", 4), ("a", 3)]


@pytest.mark.functional
def test_capacity_one_and_duplicate_key():
    cache = LRUCache(1)
    cache.put(1, "first")
    cache.put(1, "updated")
    assert cache.entries() == [(1, "updated")]
    cache.put(2, "second")
    assert len(cache) == 1
    assert cache.get(1, "missing") == "missing"
    assert cache.get(2) == "second"
    assert cache.stats() == (1, 1)


@pytest.mark.functional
def test_entries_do_not_change_recency_or_counters():
    cache = LRUCache(3)
    for key in ("a", "b", "c"):
        cache.put(key, key.upper())
    assert cache.entries() == [("c", "C"), ("b", "B"), ("a", "A")]
    cache.get("a")
    expected = [("a", "A"), ("c", "C"), ("b", "B")]
    assert cache.entries() == expected
    assert cache.entries() == expected
    assert cache.stats() == (1, 0)


@pytest.mark.functional
def test_clear_resets_entries_and_counters():
    cache = LRUCache(2)
    cache.put("a", 1)
    cache.get("a")
    cache.get("missing")
    assert cache.clear() is None
    assert len(cache) == 0
    assert cache.entries() == []
    assert cache.stats() == (0, 0)
    cache.put("new", 2)
    assert cache.entries() == [("new", 2)]


@pytest.mark.functional
def test_nonpositive_capacity_raises_value_error():
    for capacity in (0, -1, -100):
        with pytest.raises(ValueError):
            LRUCache(capacity)


@pytest.mark.functional
def test_invalid_capacity_type_raises_type_error():
    for capacity in (True, False, 1.5, "2", None):
        with pytest.raises(TypeError):
            LRUCache(capacity)


@pytest.mark.functional
def test_integer_subclass_is_accepted():
    class Capacity(int):
        pass

    cache = LRUCache(Capacity(1))
    cache.put("a", 1)
    assert cache.entries() == [("a", 1)]


@pytest.mark.functional
def test_unhashable_keys_raise_on_empty_cache_without_counting():
    cache = LRUCache(2)
    with pytest.raises(TypeError):
        cache.get([])
    with pytest.raises(TypeError):
        cache.put([], "value")
    assert cache.stats() == (0, 0)
    assert cache.entries() == []


@pytest.mark.functional
def test_unhashable_keys_do_not_evict_or_change_counters():
    cache = LRUCache(1)
    cache.put("valid", 7)
    with pytest.raises(TypeError):
        cache.get({})
    with pytest.raises(TypeError):
        cache.put({}, 8)
    assert cache.entries() == [("valid", 7)]
    assert cache.stats() == (0, 0)


@pytest.mark.functional
def test_none_key_and_identity_of_default():
    cache = LRUCache(1)
    marker = object()
    assert cache.get(None, marker) is marker
    cache.put(None, marker)
    assert cache.get(None) is marker
    assert cache.entries() == [(None, marker)]
    assert cache.stats() == (1, 1)
