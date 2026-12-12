def station_availability(
    rows: list[dict], min_bikes: int = 1, min_docks: int = 1
) -> dict[str, list[str]]:
    if type(rows) is not list:
        raise TypeError("rows must be a list")

    def check_nonnegative_integer(value):
        if type(value) is not int:
            raise TypeError("expected an integer")
        if value < 0:
            raise ValueError("expected a nonnegative integer")

    check_nonnegative_integer(min_bikes)
    check_nonnegative_integer(min_docks)

    stations = {}
    for row in rows:
        if type(row) is not dict:
            raise TypeError("expected a station dict")
        for key in ("station_id", "bikes", "docks"):
            if key not in row:
                raise ValueError("missing station field")

        identifier = row["station_id"]
        if type(identifier) is not str:
            raise TypeError("station_id must be a string")
        check_nonnegative_integer(row["bikes"])
        check_nonnegative_integer(row["docks"])
        if identifier.strip() == "":
            raise ValueError("blank station_id")
        if identifier in stations:
            raise ValueError("duplicate station_id")
        stations[identifier] = (row["bikes"], row["docks"])

    ordered = sorted(stations)
    return {
        "pickup": [
            identifier
            for identifier in ordered
            if stations[identifier][0] >= min_bikes
        ],
        "return": [
            identifier
            for identifier in ordered
            if stations[identifier][1] >= min_docks
        ],
        "both": [
            identifier
            for identifier in ordered
            if stations[identifier][0] >= min_bikes
            and stations[identifier][1] >= min_docks
        ],
    }
