import math

import pytest

from app import convert_length, convert_lengths


@pytest.mark.functional
def test_metric_to_imperial():
    assert convert_length(25.4, "mm", "in") == pytest.approx(1.0)
    assert convert_length(1, "km", "mi") == pytest.approx(1000 / 1609.344)


@pytest.mark.functional
def test_imperial_to_metric():
    assert convert_length(1, "ft", "cm") == pytest.approx(30.48)
    assert convert_length(1, "yd", "m") == pytest.approx(0.9144)
    assert convert_length(1, "mi", "km") == pytest.approx(1.609344)


@pytest.mark.functional
def test_identity_zero_and_negative():
    assert convert_length(0, "mi", "mm") == 0.0
    assert convert_length(-2.5, "m", "m") == -2.5
    assert convert_length(-12, "in", "ft") == pytest.approx(-1.0)


@pytest.mark.functional
def test_series_preserves_order_and_duplicates():
    assert convert_lengths([1, 2, 1, 0, -1], "ft", "in") == pytest.approx(
        [12, 24, 12, 0, -12]
    )


@pytest.mark.functional
def test_empty_series_still_validates_units():
    assert convert_lengths([], "m", "ft") == []
    with pytest.raises(ValueError) as exc:
        convert_lengths([], "metres", "ft")
    assert type(exc.value) is ValueError


@pytest.mark.functional
def test_all_supported_units_convert_to_millimetres():
    expected = {
        "mm": 1,
        "cm": 10,
        "m": 1000,
        "km": 1_000_000,
        "in": 25.4,
        "ft": 304.8,
        "yd": 914.4,
        "mi": 1_609_344,
    }
    for unit, millimetres in expected.items():
        assert convert_length(1, unit, "mm") == pytest.approx(millimetres)


@pytest.mark.functional
def test_units_are_case_sensitive():
    with pytest.raises(ValueError) as exc:
        convert_length(1, "M", "ft")
    assert type(exc.value) is ValueError
    with pytest.raises(ValueError) as exc:
        convert_length(1, "m", "")
    assert type(exc.value) is ValueError


@pytest.mark.functional
def test_non_string_units_raise_type_error():
    for source, target in [(None, "m"), ("m", 3), (True, "ft")]:
        with pytest.raises(TypeError) as exc:
            convert_length(1, source, target)
        assert type(exc.value) is TypeError


@pytest.mark.functional
def test_bad_numeric_types_raise_type_error():
    for value in (True, None, "12", 1 + 2j):
        with pytest.raises(TypeError) as exc:
            convert_length(value, "m", "ft")
        assert type(exc.value) is TypeError


@pytest.mark.functional
def test_non_finite_values_raise_value_error():
    for value in (math.nan, math.inf, -math.inf):
        with pytest.raises(ValueError) as exc:
            convert_length(value, "m", "m")
        assert type(exc.value) is ValueError


@pytest.mark.functional
def test_series_requires_list_and_validates_each_element():
    with pytest.raises(TypeError) as exc:
        convert_lengths((1, 2), "m", "ft")
    assert type(exc.value) is TypeError

    with pytest.raises(TypeError) as exc:
        convert_lengths([1, False], "m", "ft")
    assert type(exc.value) is TypeError

    with pytest.raises(ValueError) as exc:
        convert_lengths([1, math.inf], "m", "ft")
    assert type(exc.value) is ValueError


@pytest.mark.functional
def test_result_overflow_raises_value_error():
    with pytest.raises(ValueError) as exc:
        convert_length(1e308, "km", "mm")
    assert type(exc.value) is ValueError
