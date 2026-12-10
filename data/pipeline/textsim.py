"""Normalization, hashing and MinHash near-duplicate detection (stdlib only)."""
from __future__ import annotations

import builtins
import hashlib
import io
import keyword
import re
import tokenize
from collections import defaultdict

_KEEP = set(keyword.kwlist) | set(dir(builtins))
NUM_PERM = 64
BANDS = 16  # 16 bands x 4 rows -> ~50% Jaccard gets caught often, >=0.8 almost always


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def normalize_code(src: str) -> str:
    """Strip comments/whitespace, rename local identifiers by first appearance,
    collapse string and number literals. Two solutions that differ only in naming
    or comments normalize to the same string."""
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return re.sub(r"\s+", " ", re.sub(r"#.*", "", src)).strip()
    names: dict[str, str] = {}
    out: list[str] = []
    prev = None
    for t in toks:
        if t.type in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
                      tokenize.DEDENT, tokenize.ENCODING, tokenize.ENDMARKER):
            if t.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
                out.append({tokenize.NEWLINE: ";", tokenize.INDENT: "{", tokenize.DEDENT: "}"}[t.type])
            continue
        if t.type == tokenize.NAME and t.string not in _KEEP and prev != ".":
            out.append(names.setdefault(t.string, f"v{len(names)}"))
        elif t.type == tokenize.STRING:
            out.append("S")
        elif t.type == tokenize.NUMBER:
            out.append("N")
        else:
            out.append(t.string)
        prev = t.string
    return " ".join(out)


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def shingles(tokens: list[str], k: int) -> set[str]:
    if len(tokens) < k:
        return {" ".join(tokens)} if tokens else set()
    return {" ".join(tokens[i:i + k]) for i in range(len(tokens) - k + 1)}


def _h(s: str, seed: int) -> int:
    return int.from_bytes(hashlib.blake2b(s.encode(), digest_size=8, salt=seed.to_bytes(16, "little")).digest(), "little")


def minhash(sh: set[str], num_perm: int = NUM_PERM) -> tuple[int, ...]:
    if not sh:
        return tuple([0] * num_perm)
    return tuple(min(_h(s, i) for s in sh) for i in range(num_perm))


def jaccard_est(a: tuple[int, ...], b: tuple[int, ...]) -> float:
    return sum(x == y for x, y in zip(a, b)) / len(a)


def lsh_candidates(sigs: dict[str, tuple[int, ...]], bands: int = BANDS) -> set[tuple[str, str]]:
    """Candidate near-duplicate pairs via banded LSH."""
    rows = len(next(iter(sigs.values()))) // bands if sigs else 0
    pairs: set[tuple[str, str]] = set()
    for b in range(bands):
        buckets: dict[tuple, list[str]] = defaultdict(list)
        for key, sig in sigs.items():
            buckets[sig[b * rows:(b + 1) * rows]].append(key)
        for ks in buckets.values():
            if 1 < len(ks) <= 500:
                ks = sorted(ks)
                pairs.update((ks[i], ks[j]) for i in range(len(ks)) for j in range(i + 1, len(ks)))
    return pairs


def code_sig(src: str) -> tuple[int, ...]:
    return minhash(shingles(normalize_code(src).split(), 5))


def text_sig(text: str) -> tuple[int, ...]:
    return minhash(shingles(normalize_text(text).split(), 3))
