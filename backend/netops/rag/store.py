"""Runbook retrieval with BM25.

Runbooks are split into sections at `## ` headings, each section keeps its
runbook title for context, and queries are scored with Okapi BM25. BM25 is a
good fit here: the corpus is small and full of exact technical terms
("EXSTART", "passive-interface", "mismatched area ID") that keyword scoring
matches well, and it needs no embedding model or vector database.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "knowledge" / "runbooks"

_TOKEN = re.compile(r"[a-z0-9][a-z0-9\-\.]*")
_STOP = set(
    "a an and are as at be by for from has in is it of on or that the this to was "
    "with when which your you not no do does".split()
)


def tokenize(text: str) -> list[str]:
    tokens = []
    for tok in _TOKEN.findall(text.lower()):
        tok = tok.strip(".-")
        if tok and tok not in _STOP:
            tokens.append(tok)
            # also index the parts of hyphenated terms: "hello-interval" -> "hello", "interval"
            if "-" in tok:
                tokens.extend(p for p in tok.split("-") if p and p not in _STOP)
    return tokens


@dataclass
class Chunk:
    id: str
    runbook: str
    title: str
    section: str
    text: str

    def render(self) -> str:
        return f"[{self.id}] {self.title} > {self.section}\n{self.text.strip()}"


def load_chunks(directory: Path = DEFAULT_DIR) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(directory.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title_match = re.search(r"^# (.+)$", text, re.MULTILINE)
        title = title_match.group(1).strip() if title_match else path.stem
        parts = re.split(r"^## ", text, flags=re.MULTILINE)
        for n, part in enumerate(parts[1:], start=1):
            section, _, body = part.partition("\n")
            chunks.append(Chunk(f"{path.stem}#{n}", path.stem, title, section.strip(), body))
    return chunks


class RunbookStore:
    def __init__(self, chunks: list[Chunk] | None = None, k1: float = 1.4, b: float = 0.75):
        self.chunks = chunks if chunks is not None else load_chunks()
        self.k1, self.b = k1, b
        self._docs = [Counter(tokenize(f"{c.title} {c.section} {c.text}")) for c in self.chunks]
        self._lens = [sum(d.values()) for d in self._docs]
        self._avg = sum(self._lens) / max(len(self._lens), 1)
        df: Counter[str] = Counter()
        for d in self._docs:
            df.update(d.keys())
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def search(self, query: str, k: int = 3) -> list[tuple[Chunk, float]]:
        terms = tokenize(query)
        scored = []
        for chunk, doc, length in zip(self.chunks, self._docs, self._lens):
            score = 0.0
            for t in terms:
                tf = doc.get(t, 0)
                if not tf:
                    continue
                norm = tf + self.k1 * (1 - self.b + self.b * length / self._avg)
                score += self._idf.get(t, 0.0) * tf * (self.k1 + 1) / norm
            if score > 0:
                scored.append((chunk, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:k]
