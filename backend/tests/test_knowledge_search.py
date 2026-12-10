from functools import lru_cache
from pathlib import Path

import pytest

from app.knowledge.loader import load_knowledge
from app.knowledge.search import KnowledgeIndex, build_match_query

KB_DIR = Path(__file__).resolve().parents[1] / "data" / "knowledge"


@lru_cache(maxsize=1)
def index() -> KnowledgeIndex:
    return KnowledgeIndex(load_knowledge(KB_DIR))


def ranked_ids(query: str) -> list[str]:
    return [h.doc.id for h in index().search(query)]


# (visitor question, expected document, must appear within the top N results)
RETRIEVAL_CASES = [
    ("I need a website for my business", "web-software-development", 3),
    ("mobile app for my school", "mobile-application-development", 3),
    ("we want an Android and iOS app", "mobile-application-development", 1),
    ("chip design and FPGA", "vlsi-semiconductor-engineering", 1),
    ("IoT smart lock for my lodge", "embedded-project-examples", 1),
    ("do you use Node.js?", "digital-solutions", 3),
    ("how can I contact you", "contact-details", 1),
    ("where is your office", "contact-details", 1),
    ("what clients have you worked with", "public-website-claims", 3),
    ("how does your process work", "engagement-approach", 1),
    ("what is the pricing", "pricing-and-timelines", 1),
    ("how long will a project take", "pricing-and-timelines", 1),
    ("do you build AI chatbots", "capabilities-not-listed", 1),
    ("can you build an e-commerce store", "capabilities-not-listed", 1),
    ("ERP software for my factory", "capabilities-not-listed", 1),
    ("cooperative society software", "digital-platform-project-examples", 3),
    ("uptime and projects delivered", "public-website-claims", 1),
    ("CCTV analytics", "embedded-project-examples", 1),
]


@pytest.mark.parametrize("query, expected, top_n", RETRIEVAL_CASES)
def test_retrieval_quality(query, expected, top_n):
    ids = ranked_ids(query)
    assert expected in ids[:top_n], f"{query!r}: expected {expected} in top {top_n}, got {ids}"


@pytest.mark.parametrize("query", [
    "Node.js?", "e-commerce site", "what's your pricing", 'say "hello"', "a OR b NOT c",
    "***", "", "   ", "the and of", "foo:bar", "(unclosed", "price; DROP TABLE kb;--",
])
def test_hostile_or_odd_queries_never_raise(query):
    assert isinstance(index().search(query), list)


def test_nonsense_query_returns_nothing():
    assert index().search("zzzzqqqq xxyyzz") == []


def test_limit_is_respected_and_scores_descend():
    hits = index().search("website mobile app platform company", limit=3)
    assert len(hits) <= 3
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


def test_by_category_returns_the_five_services():
    titles = [d.title for d in index().by_category("service")]
    assert len(titles) == 5
    assert "Mobile Application Development" in titles


@pytest.mark.parametrize("text, expected", [
    ("Node.js?", '"node" OR "js"'),
    ("the and of", ""),
    ("mobile mobile app", '"mobile" OR "app"'),
    ("what's your pricing", '"pricing"'),
])
def test_build_match_query(text, expected):
    assert build_match_query(text) == expected