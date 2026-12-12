def plan_load(weights: list[int], capacity: int) -> list[list[int]]:
    if isinstance(capacity, bool) or not isinstance(capacity, int):
        raise TypeError("invalid capacity type")
    if capacity < 1:
        raise ValueError("invalid capacity value")
    if not isinstance(weights, list):
        raise TypeError("invalid weights type")

    ordered = []
    for weight in weights:
        if isinstance(weight, bool) or not isinstance(weight, int):
            raise TypeError("invalid weight type")
        if not 1 <= weight <= capacity:
            raise ValueError("invalid weight value")
        ordered.append(weight)

    ordered.sort(reverse=True)
    result: list[list[int]] = []

    for weight in ordered:
        destination = next(
            (
                container
                for container in result
                if sum(container) + weight <= capacity
            ),
            None,
        )
        if destination is None:
            result.append([weight])
        else:
            destination.append(weight)

    return result
