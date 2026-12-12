import re


_PATTERN = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")


class TemplateBank:
    def __init__(self, templates: dict[str, str] | None = None) -> None:
        if templates is not None and not isinstance(templates, dict):
            raise TypeError("templates must be a dict")
        self._templates: dict[str, str] = {}
        if templates is not None:
            for key, template in templates.items():
                self.add(key, template)

    def add(self, key: str, template: str) -> None:
        if not isinstance(key, str) or not isinstance(template, str):
            raise TypeError("key and template must be strings")
        if not key:
            raise ValueError("key must not be empty")
        if key in self._templates:
            raise ValueError("key already exists")
        self._templates[key] = template

    def keys(self) -> list[str]:
        return list(self._templates)

    def placeholders(self, key: str) -> set[str]:
        template = self._templates[key]
        return set(_PATTERN.findall(template))

    def render(self, key: str, values: dict[str, str]) -> str:
        template = self._templates[key]
        if not isinstance(values, dict) or any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in values.items()
        ):
            raise TypeError("values must be a dict of strings")

        def replace(match: re.Match[str]) -> str:
            identifier = match.group(1)
            return values[identifier]

        return _PATTERN.sub(replace, template)
