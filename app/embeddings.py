"""Local, deterministic text embeddings: signed feature hashing of word uni/bigrams, L2-normalized.

This is a lexical embedding, not a neural one. It needs no network, no API key and costs $0, which
the zero-cost rule requires. It is honest about what it is via EMBEDDING_MODEL, which is stored on
every knowledge row. Swapping in a neural model changes only embed(); the pgvector column,
index and queries stay as they are (dimension is the one thing to migrate)."""
import re
import zlib
import numpy as np

DIM = 256
EMBEDDING_MODEL = "praxis-hash-ngram-256-v1"
_STOP = frozenset("a an and are as at be by for from has have in is it its of on or that the this to was were with".split())
_TOKEN = re.compile(r"[a-z0-9]+")


def _stem(w: str) -> str:
    for suf in ("ingly", "ing", "edly", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def tokens(text: str) -> list[str]:
    return [_stem(w) for w in _TOKEN.findall(text.lower()) if w not in _STOP]


def embed(text: str) -> list[float]:
    toks = tokens(text)
    feats = toks + [a + "_" + b for a, b in zip(toks, toks[1:], strict=False)]
    v = np.zeros(DIM, dtype=np.float64)
    for f in feats:
        h = zlib.crc32(f.encode())
        v[h % DIM] += 1.0 if (h >> 16) & 1 else -1.0
    n = np.linalg.norm(v)
    if n == 0:
        raise ValueError("text has no embeddable content")
    return (v / n).tolist()


def to_pg(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
