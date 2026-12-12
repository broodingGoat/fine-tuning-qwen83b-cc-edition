from collections import OrderedDict


class LRUCache:
    def __init__(self, capacity: int) -> None:
        if isinstance(capacity, bool) or not isinstance(capacity, int):
            raise TypeError("capacity must be an integer")
        if capacity < 1:
            raise ValueError("capacity must be positive")
        self._capacity = capacity
        self._data = OrderedDict()
        self._hits = 0
        self._misses = 0

    def put(self, key: object, value: object) -> None:
        if key in self._data:
            self._data[key] = value
            self._data.move_to_end(key)
            return
        self._data[key] = value
        if len(self._data) > self._capacity:
            self._data.popitem(last=False)

    def get(self, key: object, default: object = None) -> object:
        if key not in self._data:
            self._misses += 1
            return default
        self._hits += 1
        self._data.move_to_end(key)
        return self._data[key]

    def stats(self) -> tuple[int, int]:
        return self._hits, self._misses

    def entries(self) -> list[tuple[object, object]]:
        return list(reversed(self._data.items()))

    def clear(self) -> None:
        self._data.clear()
        self._hits = 0
        self._misses = 0

    def __len__(self) -> int:
        return len(self._data)
