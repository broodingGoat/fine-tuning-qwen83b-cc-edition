class ConfigHistory:
    def __init__(self) -> None:
        self._snapshots: list[dict[str, str]] = [{}]
        self._changes: dict[str, list[tuple[int, str | None]]] = {}

    @property
    def version(self) -> int:
        return len(self._snapshots) - 1

    def _key(self, key: str) -> None:
        if not isinstance(key, str):
            raise TypeError("key must be a string")
        if key == "":
            raise ValueError("key must not be empty")

    def _version(self, version: int | None) -> int:
        if version is None:
            return self.version
        if isinstance(version, bool) or not isinstance(version, int):
            raise TypeError("version must be an integer")
        if version < 0 or version > self.version:
            raise ValueError("version is out of range")
        return version

    def put(self, key: str, value: str) -> int:
        self._key(key)
        if not isinstance(value, str):
            raise TypeError("value must be a string")
        updated = self._snapshots[-1].copy()
        updated[key] = value
        self._snapshots.append(updated)
        self._changes.setdefault(key, []).append((self.version, value))
        return self.version

    def delete(self, key: str) -> int:
        self._key(key)
        if key not in self._snapshots[-1]:
            raise KeyError(key)
        updated = self._snapshots[-1].copy()
        del updated[key]
        self._snapshots.append(updated)
        self._changes[key].append((self.version, None))
        return self.version

    def get(self, key: str, version: int | None = None) -> str | None:
        self._key(key)
        return self._snapshots[self._version(version)].get(key)

    def snapshot(self, version: int | None = None) -> dict[str, str]:
        return self._snapshots[self._version(version)].copy()

    def history(self, key: str) -> list[tuple[int, str | None]]:
        self._key(key)
        return list(self._changes.get(key, []))
