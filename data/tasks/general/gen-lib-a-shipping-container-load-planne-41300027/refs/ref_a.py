def plan_load(weights: list[int], capacity: int) -> list[list[int]]:
    if type(capacity) is not int:
        raise TypeError("capacity must be an integer")
    if capacity <= 0:
        raise ValueError("capacity must be positive")
    if not isinstance(weights, list):
        raise TypeError("weights must be a list")

    for weight in weights:
        if type(weight) is not int:
            raise TypeError("each weight must be an integer")
        if weight <= 0 or weight > capacity:
            raise ValueError("each weight must be positive and within capacity")

    containers: list[list[int]] = []
    remaining: list[int] = []

    for weight in sorted(weights, reverse=True):
        for index, space in enumerate(remaining):
            if weight <= space:
                containers[index].append(weight)
                remaining[index] -= weight
                break
        else:
            containers.append([weight])
            remaining.append(capacity - weight)

    return containers
