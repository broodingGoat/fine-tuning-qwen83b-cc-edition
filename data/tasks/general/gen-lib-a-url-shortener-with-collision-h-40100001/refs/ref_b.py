import hashlib
from urllib.parse import urlsplit


def check_http_url(text, for_base):
    if not isinstance(text, str):
        raise TypeError("expected str")
    if not text or any(c.isspace() for c in text):
        raise ValueError("invalid URL")
    try:
        parsed = urlsplit(text)
        host = parsed.hostname
        parsed.port
        if for_base:
            parsed.username
            parsed.password
    except ValueError as exc:
        raise ValueError("invalid URL") from exc
    if parsed.scheme.lower() not in {"http", "https"} or not host:
        raise ValueError("invalid URL")
    if for_base and ("@" in parsed.netloc or parsed.query or parsed.fragment):
        raise ValueError("invalid base URL")


class URLShortener:
    def __init__(self, base_url: str = "https://sho.rt", code_length: int = 6) -> None:
        check_http_url(base_url, True)
        if type(code_length) is not int:
            raise TypeError("code_length must be an integer")
        if code_length < 1 or code_length > 64:
            raise ValueError("code_length outside 1..64")
        self._root = base_url.rstrip("/") + "/"
        self._minimum = code_length
        self._codes = {}

    def shorten(self, url: str) -> str:
        check_http_url(url, False)
        for code, original in self._codes.items():
            if original == url:
                return self._root + code

        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        length = self._minimum
        while length <= 64:
            candidate = digest[:length]
            if candidate not in self._codes:
                self._codes[candidate] = url
                return self._root + candidate
            length += 1
        raise RuntimeError("no available code")

    def resolve(self, short_url: str) -> str:
        if not isinstance(short_url, str):
            raise TypeError("expected str")
        if not short_url.startswith(self._root):
            raise ValueError("invalid short URL")
        code = short_url[len(self._root):]
        if not self._minimum <= len(code) <= 64 or any(c not in "0123456789abcdef" for c in code):
            raise ValueError("invalid short URL")
        return self._codes[code]
