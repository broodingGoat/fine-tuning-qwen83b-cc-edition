import csv
import io
import math
import statistics


def calculate_column_stats(csv_text: str, column: str) -> dict[str, int | float]:
    if not isinstance(csv_text, str) or not isinstance(column, str):
        raise TypeError("Both arguments must be strings")
    if not column:
        raise ValueError("Column must not be empty")

    try:
        reader = csv.reader(io.StringIO(csv_text, newline=""), strict=True)
        header = next((row for row in reader if row), None)
        if header is None:
            raise ValueError("Missing header")

        occurrences = [i for i, label in enumerate(header) if label == column]
        if not occurrences:
            raise KeyError(column)
        if len(occurrences) > 1:
            raise ValueError("Duplicate requested header")

        index = occurrences[0]
        values = []
        for row in reader:
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError("Incorrect row width")
            cell = row[index].strip()
            if not cell:
                continue
            try:
                value = float(cell)
            except ValueError as exc:
                raise ValueError("Invalid number") from exc
            if not math.isfinite(value):
                raise ValueError("Nonfinite number")
            values.append(value)
    except csv.Error as exc:
        raise ValueError("Malformed CSV") from exc

    if not values:
        raise ValueError("No numeric values")
    return {
        "count": len(values),
        "min": min(values),
        "max": max(values),
        "mean": statistics.mean(values),
        "median": statistics.median(values),
    }
