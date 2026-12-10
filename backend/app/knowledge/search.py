"""Search the knowledge base with a weighted SQLite FTS5 index."""
import re
import sqlite3

from dataclasses import dataclass
from typing import Iterable

from app.knowledge.loader import KnowledgeDoc

_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
_STOP_WORDS = frozenset("""
a an and are as at be by can do does for from have how i in is it me my of on or
s t that the their this to was we were what when where which who will with you your
""".split())


def build_match_query(text: str) -> str:
    terms = dict.fromkeys(token for token in _TOKEN.findall(text.lower()) if token not in _STOP_WORDS)
    return " OR ".join(f'"{term}"' for term in terms)


@dataclass(frozen=True)
class SearchHit:
    doc: KnowledgeDoc
    score: float


class KnowledgeIndex:
    def __init__(self, documents: Iterable[KnowledgeDoc]) -> None:
        self._docs = tuple(documents)
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        self._db.execute("CREATE VIRTUAL TABLE documents USING fts5(title, aliases, content)")
        self._db.executemany(
            "INSERT INTO documents(title, aliases, content) VALUES (?, ?, ?)",
            ((doc.title, " ".join(doc.aliases), doc.content) for doc in self._docs),
        )
        self._db.commit()

    def search(self, query: str, limit: int = 5) -> list[SearchHit]:
        match = build_match_query(query)
        if not match or limit <= 0:
            return []
        rows = self._db.execute(
            """SELECT rowid, -bm25(documents, 4.0, 8.0, 1.0) AS score
               FROM documents WHERE documents MATCH ?
               ORDER BY score DESC, rowid LIMIT ?""",
            (match, limit),
        )
        return [SearchHit(self._docs[rowid - 1], score) for rowid, score in rows]

    def by_category(self, category: str) -> list[KnowledgeDoc]:
        return [doc for doc in self._docs if doc.category == category]
