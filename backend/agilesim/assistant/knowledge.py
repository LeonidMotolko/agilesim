"""Retrieval over the rules of the game (the "R" of RAG).

The knowledge base is a Markdown file; each ``##`` section is one passage. Passages are ranked
with BM25, a classic keyword ranking that needs no embedding model, no vector database and no
network: the rules are short and written with the same words players use ("WIP", "blocked",
"Lead Time"), so keyword retrieval finds the right passage and the result is explainable.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

KNOWLEDGE_FILE = Path(__file__).parent / "knowledge" / "startup_flow.md"

# BM25 parameters: the usual defaults.
_K1 = 1.5
_B = 0.75

# Letters of any alphabet and digits; the rules are in English, so the tool asks for English
# queries, but a query in another language no longer loses its words silently.
_WORD = re.compile(r"[^\W_]+")
_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "so",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
    }
)


@dataclass(frozen=True, slots=True)
class Passage:
    title: str
    text: str


@dataclass(frozen=True, slots=True)
class Hit:
    title: str
    text: str
    score: float


def tokenize(text: str) -> list[str]:
    """Lower-case words without stop words; a plural "s" is dropped (cards -> card)."""
    words = []
    for word in _WORD.findall(text.lower()):
        if word in _STOP_WORDS:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        words.append(word)
    return words


def split_passages(markdown: str) -> list[Passage]:
    passages: list[Passage] = []
    title: str | None = None
    lines: list[str] = []
    for line in markdown.splitlines():
        if line.startswith("## "):
            if title is not None:
                passages.append(Passage(title, " ".join(lines).strip()))
            title, lines = line[3:].strip(), []
        elif title is not None and line.strip():
            lines.append(line.strip())
    if title is not None:
        passages.append(Passage(title, " ".join(lines).strip()))
    return passages


class KnowledgeBase:
    def __init__(self, passages: list[Passage]) -> None:
        self.passages = passages
        self._docs = [Counter(tokenize(f"{p.title} {p.title} {p.text}")) for p in passages]
        self._lengths = [sum(doc.values()) for doc in self._docs]
        self._avg_length = sum(self._lengths) / len(self._lengths) if self._lengths else 0.0
        frequency: Counter[str] = Counter()
        for doc in self._docs:
            frequency.update(doc.keys())
        total = len(self._docs)
        self._idf = {
            term: math.log(1 + (total - count + 0.5) / (count + 0.5))
            for term, count in frequency.items()
        }

    def search(self, query: str, limit: int = 3) -> list[Hit]:
        """The best passages for ``query``, best first; passages sharing no word are left out."""
        terms = tokenize(query)
        scored: list[Hit] = []
        for passage, doc, length in zip(self.passages, self._docs, self._lengths, strict=True):
            score = 0.0
            for term in terms:
                tf = doc.get(term, 0)
                if tf == 0:
                    continue
                norm = tf + _K1 * (1 - _B + _B * length / self._avg_length)
                score += self._idf[term] * tf * (_K1 + 1) / norm
            if score > 0:
                scored.append(Hit(passage.title, passage.text, round(score, 3)))
        scored.sort(key=lambda hit: hit.score, reverse=True)
        return scored[:limit]


@lru_cache
def default_knowledge_base() -> KnowledgeBase:
    return KnowledgeBase(split_passages(KNOWLEDGE_FILE.read_text(encoding="utf-8")))
