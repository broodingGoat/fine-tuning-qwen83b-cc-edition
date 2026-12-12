def station_availability(
    rows: list[dict], min_bikes: int = 1, min_docks: int = 1
) -> dict[str, list[str]]:
    if not isinstance(rows, list):
        raise TypeError("rows must be a list")
    for threshold in (min_bikes, min_docks):
        if type(threshold) is not int:
            raise TypeError("thresholds must be integers")
        if threshold < 0:
            raise ValueError("thresholds must be nonnegative")

    result = {"pickup": [], "return": [], "both": []}
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("each row must be a dict")
        if not {"station_id", "bikes", "docks"} <= row.keys():
            raise ValueError("missing required field")

        station_id = row["station_id"]
        bikes = row["bikes"]
        docks = row["docks"]
        if not isinstance(station_id, str):
            raise TypeError("station_id must be a string")
        if type(bikes) is not int or type(docks) is not int:
            raise TypeError("counts must be integers")
        if not station_id.strip():
            raise ValueError("station_id must not be blank")
        if bikes < 0 or docks < 0:
            raise ValueError("counts must be nonnegative")
        if station_id in seen:
            raise ValueError("duplicate station_id")
        seen.add(station_id)

        can_pickup = bikes >= min_bikes
        can_return = docks >= min_docks
        if can_pickup:
            result["pickup"].append(station_id)
        if can_return:
            result["return"].append(station_id)
        if can_pickup and can_return:
            result["both"].append(station_id)

    for ids in result.values():
        ids.sort()
    return result
