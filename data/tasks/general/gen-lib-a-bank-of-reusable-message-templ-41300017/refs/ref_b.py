def _identifier(text: str) -> bool:
    if not text:
        return False
    initial = text[0]
    if not (initial == "_" or "A" <= initial <= "Z" or "a" <= initial <= "z"):
        return False
    return all(
        char == "_"
        or "A" <= char <= "Z"
        or "a" <= char <= "z"
        or "0" <= char <= "9"
        for char in text[1:]
    )


def _pieces(template: str):
    cursor = 0
    literal_start = 0
    while cursor < len(template):
        if template.startswith("{{", cursor):
            close = template.find("}}", cursor + 2)
            if close != -1:
                candidate = template[cursor + 2 : close]
                if _identifier(candidate):
                    if literal_start < cursor:
                        yield False, template[literal_start:cursor]
                    yield True, candidate
                    cursor = close + 2
                    literal_start = cursor
                    continue
        cursor += 1
    if literal_start < len(template):
        yield False, template[literal_start:]


class TemplateBank:
    def __init__(self, templates: dict[str, str] | None = None) -> None:
        if templates is not None and type(templates) is not dict:
            raise TypeError("templates must be a dict")
        self._data: dict[str, str] = {}
        for key, text in (templates or {}).items():
            self.add(key, text)

    def add(self, key: str, template: str) -> None:
        if not isinstance(key, str):
            raise TypeError("key must be a string")
        if not isinstance(template, str):
            raise TypeError("template must be a string")
        if key == "":
            raise ValueError("key must not be empty")
        if key in self._data:
            raise ValueError("duplicate key")
        self._data[key] = template

    def keys(self) -> list[str]:
        return [key for key in self._data]

    def placeholders(self, key: str) -> set[str]:
        return {
            text for is_placeholder, text in _pieces(self._data[key])
            if is_placeholder
        }

    def render(self, key: str, values: dict[str, str]) -> str:
        template = self._data[key]
        if type(values) is not dict:
            raise TypeError("values must be a dict")
        for identifier, replacement in values.items():
            if not isinstance(identifier, str) or not isinstance(replacement, str):
                raise TypeError("values must contain only strings")

        result = []
        for is_placeholder, text in _pieces(template):
            result.append(values[text] if is_placeholder else text)
        return "".join(result)
