import pytest

from app import ConfigHistory


@pytest.mark.functional
def test_initial_state():
    config = ConfigHistory()
    assert config.version == 0
    assert config.snapshot() == {}
    assert config.snapshot(0) == {}
    assert config.get("mode") is None
    assert config.history("mode") == []


@pytest.mark.functional
def test_put_and_read_older_versions():
    config = ConfigHistory()
    assert config.put("mode", "quiet") == 1
    assert config.put("mode", "verbose") == 2
    assert config.version == 2
    assert config.get("mode", 0) is None
    assert config.get("mode", 1) == "quiet"
    assert config.get("mode") == "verbose"
    assert config.snapshot(1) == {"mode": "quiet"}


@pytest.mark.functional
def test_multiple_keys_and_snapshots():
    config = ConfigHistory()
    config.put("mode", "quiet")
    config.put("color", "blue")
    config.put("mode", "fast")
    assert config.snapshot(1) == {"mode": "quiet"}
    assert config.snapshot(2) == {"mode": "quiet", "color": "blue"}
    assert config.snapshot() == {"mode": "fast", "color": "blue"}
    assert config.history("color") == [(2, "blue")]


@pytest.mark.functional
def test_repeated_value_still_creates_version():
    config = ConfigHistory()
    assert config.put("mode", "quiet") == 1
    assert config.put("mode", "quiet") == 2
    assert config.history("mode") == [(1, "quiet"), (2, "quiet")]


@pytest.mark.functional
def test_delete_and_reintroduce_key():
    config = ConfigHistory()
    config.put("mode", "quiet")
    assert config.delete("mode") == 2
    assert config.get("mode") is None
    assert config.get("mode", 1) == "quiet"
    assert config.put("mode", "fast") == 3
    assert config.history("mode") == [
        (1, "quiet"),
        (2, None),
        (3, "fast"),
    ]


@pytest.mark.functional
def test_delete_absent_key_does_not_advance_version():
    config = ConfigHistory()
    with pytest.raises(KeyError):
        config.delete("mode")
    config.put("mode", "quiet")
    config.delete("mode")
    with pytest.raises(KeyError):
        config.delete("mode")
    assert config.version == 2
    assert config.snapshot() == {}


@pytest.mark.functional
def test_empty_value_and_keys_used_verbatim():
    config = ConfigHistory()
    config.put(" mode ", "")
    assert config.get(" mode ") == ""
    assert config.get("mode") is None
    assert config.snapshot() == {" mode ": ""}


@pytest.mark.functional
def test_invalid_keys():
    config = ConfigHistory()
    for operation in (
        lambda key: config.put(key, "x"),
        config.delete,
        config.get,
        config.history,
    ):
        with pytest.raises(TypeError):
            operation(None)
        with pytest.raises(TypeError):
            operation(42)
        with pytest.raises(ValueError):
            operation("")
    assert config.version == 0


@pytest.mark.functional
def test_invalid_values_leave_state_unchanged():
    config = ConfigHistory()
    config.put("mode", "quiet")
    for value in (None, 0, False, ["fast"]):
        with pytest.raises(TypeError):
            config.put("mode", value)
    assert config.version == 1
    assert config.get("mode") == "quiet"


@pytest.mark.functional
def test_invalid_version_types():
    config = ConfigHistory()
    config.put("mode", "quiet")
    for version in (True, False, 1.0, "1"):
        with pytest.raises(TypeError):
            config.get("mode", version)
        with pytest.raises(TypeError):
            config.snapshot(version)
    assert config.version == 1


@pytest.mark.functional
def test_out_of_range_versions():
    config = ConfigHistory()
    config.put("mode", "quiet")
    for version in (-1, 2):
        with pytest.raises(ValueError):
            config.get("mode", version)
        with pytest.raises(ValueError):
            config.snapshot(version)
    assert config.version == 1


@pytest.mark.functional
def test_snapshots_are_independent():
    config = ConfigHistory()
    config.put("mode", "quiet")
    earlier = config.snapshot(1)
    earlier["mode"] = "changed"
    earlier["extra"] = "x"
    assert config.snapshot(1) == {"mode": "quiet"}
    config.put("mode", "fast")
    current = config.snapshot()
    current.clear()
    assert config.snapshot() == {"mode": "fast"}
    assert config.snapshot(1) == {"mode": "quiet"}
