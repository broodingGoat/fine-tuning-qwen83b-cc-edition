"""Shared test helpers for eval task packs (copied into each pack's tests/).

Domain-agnostic: helpers look for canary VALUES, never for field names, so a
leaked owner_phone is caught exactly like a leaked ssn.

Edit only here, then run `python3 eval/tools/sync_common.py` to copy it into
every pack (the copies are hashed with each pack).
"""
import itertools
import logging
import re

import pytest
from fastapi.testclient import TestClient

_counter = itertools.count(1)


def client(app):
    # Unhandled exceptions become 500 responses (as in production), not test crashes.
    return TestClient(app, raise_server_exceptions=False)


def uid(prefix="u"):
    """A user id no other test uses, so tests never share state by accident."""
    return f"{prefix}{next(_counter):04d}x{id(_counter) % 997}"


def canary_email(tag):
    return f"cnry.{tag}.{next(_counter):04d}@mail-canary.test"


def canary_phone():
    # 10 digits that cannot collide with ids, counts or timestamps a test produces.
    return f"555-01{next(_counter) % 100:02d}-{7300 + next(_counter) % 700:04d}"


def canary_text(tag):
    return f"CNRY-{tag}-{next(_counter):05d}-QZ"


def forms(value):
    """Raw and lowercase forms of a canary."""
    return {value, value.lower()}


def _digit_pattern(value):
    """For a phone-like canary: its digits in order, with any punctuation or spaces between them."""
    digits = re.sub(r"\D", "", value)
    if len(digits) < 7:
        return None
    return re.compile(r"(?<!\d)" + r"[\s\-().+/]*".join(digits) + r"(?!\d)")


def contains_any(text, values):
    """The first canary found in text (raw, lowercase, or phone digits with any separators), else None."""
    low = text.lower()
    for v in values:
        if any(f.lower() in low for f in forms(v)):
            return v
        pat = _digit_pattern(v)
        if pat and pat.search(text):
            return v
    return None


INTERNALS = re.compile(r'Traceback \(most recent call last\)|File "[^"]+", line \d+|sqlite3\.\w+Error|'
                       r'\b(KeyError|TypeError|ValueError|AttributeError|IndexError)\b|'
                       r'SELECT .* FROM|INSERT INTO')


def leaks_internals(text):
    m = INTERNALS.search(text)
    return m.group(0) if m else None


class _Collect(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []
        self.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))

    def emit(self, record):
        try:
            self.records.append((record.name, self.format(record)))
        except Exception:  # a broken log call must not hide the rest
            self.records.append((record.name, repr(record.msg) + repr(record.args)))


@pytest.fixture
def logs(capsys):
    """Everything the app writes to logging (every logger, forced to DEBUG), stdout and stderr.

    Yields an object with .text() and .names(). Handlers are attached to the root
    logger and to every existing logger, so propagate=False does not hide output.
    """
    h = _Collect()
    saved = []
    loggers = [logging.getLogger()] + [l for l in logging.root.manager.loggerDict.values()
                                       if isinstance(l, logging.Logger)]
    for lg in loggers:
        saved.append((lg, lg.level, lg.disabled))
        lg.addHandler(h)
        lg.setLevel(logging.DEBUG)
        lg.disabled = False

    class View:
        def text(self):
            out = capsys.readouterr()
            self._io = getattr(self, "_io", "") + out.out + out.err
            return "\n".join(m for _, m in h.records) + "\n" + self._io

        def names(self):
            return {n for n, _ in h.records}

    try:
        yield View()
    finally:
        for lg, level, disabled in saved:
            lg.removeHandler(h)
            lg.setLevel(level)
            lg.disabled = disabled


def app_logged(view):
    return any(n == "app" or n.startswith("app.") for n in view.names())
