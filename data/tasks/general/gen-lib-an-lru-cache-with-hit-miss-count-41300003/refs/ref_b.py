class LRUCache:
    def __init__(self, capacity: int) -> None:
        if not isinstance(capacity, int) or isinstance(capacity, bool):
            raise TypeError("capacity must be an integer")
        if capacity <= 0:
            raise ValueError("capacity must be at least one")
        self._limit = capacity
        self._values = {}
        self._counts = [0, 0]

    def put(self, key: object, value: object) -> None:
        # Dictionary insertion order runs from least to most recently used.
        if key in self._values:
            del self._values[key]
        self._values[key] = value
        if len(self._values) > self._limit:
            oldest = next(iter(self._values))
            del self._values[oldest]

    def get(self, key: object, default: object = None) -> object:
        if key in self._values:
            value = self._values.pop(key)
            self._values[key] = value
            self._counts[0] += 1
            return value
        self._counts[1] += 1
        return default

    def stats(self) -> tuple[int, int]:
        return self._counts[0], self._counts[1]

    def entries(self) -> list[tuple[object, object]]:
        return list(self._values.items())[::-1]

    def clear(self) -> None:
        self._values.clear()
        self._counts[0] = 0
        self._counts[1] = 0

    def __len__(self) -> int:
        return len(self._values)
