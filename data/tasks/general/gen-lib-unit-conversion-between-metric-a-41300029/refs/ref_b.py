import math
from fractions import Fraction


# Exact millimetres per unit.
_SCALES = {
    "mm": Fraction(1),
    "cm": Fraction(10),
    "m": Fraction(1000),
    "km": Fraction(1_000_000),
    "in": Fraction(127, 5),
    "ft": Fraction(1524, 5),
    "yd": Fraction(4572, 5),
    "mi": Fraction(1_609_344),
}


def _scale_for(unit: str) -> Fraction:
    if type(unit) is not str:
        raise TypeError("unit must be a string")
    if unit not in _SCALES:
        raise ValueError("unsupported unit")
    return _SCALES[unit]


def _checked_fraction(value: float) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("value must be an int or float")
    if not math.isfinite(value):
        raise ValueError("value must be finite")
    return Fraction(value)


def _as_finite_float(amount: Fraction) -> float:
    try:
        result = float(amount)
    except OverflowError:
        raise ValueError("conversion result must be finite") from None
    if not math.isfinite(result):
        raise ValueError("conversion result must be finite")
    return result


def convert_length(value: float, from_unit: str, to_unit: str) -> float:
    source = _scale_for(from_unit)
    destination = _scale_for(to_unit)
    amount = _checked_fraction(value) * source / destination
    return _as_finite_float(amount)


def convert_lengths(
    values: list[float], from_unit: str, to_unit: str
) -> list[float]:
    if not isinstance(values, list):
        raise TypeError("values must be a list")
    source = _scale_for(from_unit)
    destination = _scale_for(to_unit)
    ratio = source / destination
    results = []
    for value in values:
        results.append(_as_finite_float(_checked_fraction(value) * ratio))
    return results
