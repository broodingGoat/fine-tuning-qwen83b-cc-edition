class ConfigHistory:
    def __init__(self) -> None:
        self._events: list[tuple[str, str | None]] = []

    @property
    def version(self) -> int:
        return len(self._events)

    @staticmethod
    def _check_key(key: str) -> None:
        if not isinstance(key, str):
            raise TypeError("key must be a string")
        if not key:
            raise ValueError("key must not be empty")

    def _resolve(self, version: int | None) -> int:
        if version is None:
            return len(self._events)
        if type(version) is not int:
            raise TypeError("version must be an integer")
        if not 0 <= version <= len(self._events):
            raise ValueError("version is out of range")
        return version

    def put(self, key: str, value: str) -> int:
        self._check_key(key)
        if not isinstance(value, str):
            raise TypeError("value must be a string")
        self._events.append((key, value))
        return len(self._events)

    def delete(self, key: str) -> int:
        self._check_key(key)
        if key not in self.snapshot():
            raise KeyError(key)
        self._events.append((key, None))
        return len(self._events)

    def get(self, key: str, version: int | None = None) -> str | None:
        self._check_key(key)
        limit = self._resolve(version)
        for changed_key, value in reversed(self._events[:limit]):
            if changed_key == key:
                return value
        return None

    def snapshot(self, version: int | None = None) -> dict[str, str]:
        limit = self._resolve(version)
        result: dict[str, str] = {}
        for key, value in self._events[:limit]:
            if value is None:
                result.pop(key, None)
            else:
                result[key] = value
        return result

    def history(self, key: str) -> list[tuple[int, str | None]]:
        self._check_key(key)
        return [
            (number, value)
            for number, (changed_key, value) in enumerate(self._events, start=1)
            if changed_key == key
        ]
