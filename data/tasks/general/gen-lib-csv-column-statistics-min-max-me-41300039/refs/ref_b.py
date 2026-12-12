import csv
from io import StringIO
from math import fsum, isfinite


def calculate_column_stats(csv_text: str, column: str) -> dict[str, int | float]:
    if type(csv_text) is not str or type(column) is not str:
        raise TypeError("Expected strings")
    if column == "":
        raise ValueError("Empty column")

    try:
        records = [
            row
            for row in csv.reader(StringIO(csv_text, newline=""), strict=True)
            if row
        ]
    except csv.Error as error:
        raise ValueError("Invalid CSV") from error

    if not records:
        raise ValueError("No header")
    headings = records[0]
    if column not in headings:
        raise KeyError(column)
    if headings.count(column) > 1:
        raise ValueError("Ambiguous column")
    position = headings.index(column)

    numbers = []
    for fields in records[1:]:
        if len(fields) != len(headings):
            raise ValueError("Unexpected field count")
        raw = fields[position].strip()
        if raw:
            try:
                number = float(raw)
            except ValueError as error:
                raise ValueError("Invalid numeric field") from error
            if not isfinite(number):
                raise ValueError("Invalid numeric field")
            numbers.append(number)

    size = len(numbers)
    if size == 0:
        raise ValueError("No numbers")
    numbers.sort()
    middle = size // 2
    median = (
        numbers[middle]
        if size % 2
        else (numbers[middle - 1] + numbers[middle]) / 2
    )
    return {
        "count": size,
        "min": numbers[0],
        "max": numbers[-1],
        "mean": fsum(numbers) / size,
        "median": median,
    }
