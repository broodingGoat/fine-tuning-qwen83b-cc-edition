import math


_MM_PER_UNIT = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "km": 1_000_000.0,
    "in": 25.4,
    "ft": 304.8,
    "yd": 914.4,
    "mi": 1_609_344.0,
}


def _factor(unit: str) -> float:
    if not isinstance(unit, str):
        raise TypeError("unit must be a string")
    try:
        return _MM_PER_UNIT[unit]
    except KeyError:
        raise ValueError("unsupported unit") from None


def _number(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("value must be an int or float")
    try:
        number = float(value)
    except OverflowError:
        raise ValueError("value must be finite") from None
    if not math.isfinite(number):
        raise ValueError("value must be finite")
    return number


def _convert(value: float, ratio: float) -> float:
    result = _number(value) * ratio
    if not math.isfinite(result):
        raise ValueError("conversion result must be finite")
    return result


def convert_length(value: float, from_unit: str, to_unit: str) -> float:
    ratio = _factor(from_unit) / _factor(to_unit)
    return _convert(value, ratio)


def convert_lengths(
    values: list[float], from_unit: str, to_unit: str
) -> list[float]:
    if not isinstance(values, list):
        raise TypeError("values must be a list")
    ratio = _factor(from_unit) / _factor(to_unit)
    return [_convert(value, ratio) for value in values]
