import hashlib
import re
from urllib.parse import urlsplit


def _validate_url(value, *, base=False):
    if not isinstance(value, str):
        raise TypeError("URL must be a string")
    if not value or any(char.isspace() for char in value):
        raise ValueError("invalid URL")
    try:
        parts = urlsplit(value)
        valid = (
            parts.scheme.lower() in ("http", "https")
            and bool(parts.hostname)
            and parts.port is not None or False
        )
    except ValueError:
        raise ValueError("invalid URL") from None

    # A port is optional; check it separately to reject malformed ports.
    try:
        valid = parts.scheme.lower() in ("http", "https") and bool(parts.hostname)
        _ = parts.port
    except ValueError:
        raise ValueError("invalid URL") from None
    if base:
        valid = valid and not (parts.username or parts.password or parts.query or parts.fragment)
        valid = valid and "@" not in parts.netloc
    if not valid:
        raise ValueError("invalid URL")


class URLShortener:
    def __init__(self, base_url: str = "https://sho.rt", code_length: int = 6) -> None:
        _validate_url(base_url, base=True)
        if isinstance(code_length, bool) or not isinstance(code_length, int):
            raise TypeError("code_length must be an integer")
        if not 1 <= code_length <= 64:
            raise ValueError("code_length must be between 1 and 64")
        self.base_url = base_url.rstrip("/")
        self.code_length = code_length
        self._by_url = {}
        self._by_code = {}

    def shorten(self, url: str) -> str:
        _validate_url(url)
        if url in self._by_url:
            return self.base_url + "/" + self._by_url[url]
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        for size in range(self.code_length, 65):
            code = digest[:size]
            if code not in self._by_code:
                self._by_code[code] = url
                self._by_url[url] = code
                return self.base_url + "/" + code
        raise RuntimeError("no free digest prefix")

    def resolve(self, short_url: str) -> str:
        if not isinstance(short_url, str):
            raise TypeError("short_url must be a string")
        start = self.base_url + "/"
        if not short_url.startswith(start):
            raise ValueError("invalid short URL")
        code = short_url[len(start):]
        if not self.code_length <= len(code) <= 64 or re.fullmatch(r"[0-9a-f]+", code) is None:
            raise ValueError("invalid short URL")
        return self._by_code[code]
