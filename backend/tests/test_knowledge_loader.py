from pathlib import Path

import pytest

from app.knowledge.loader import KnowledgeLoadError, load_knowledge, parse_document

KB_DIR = Path(__file__).resolve().parents[1] / "data" / "knowledge"
KNOWN_CATEGORIES = {"company", "contact", "portfolio", "service", "process", "technology", "policy"}

VALID = "---\ntitle: Test Doc\ncategory: service\naliases: one, two ,three\n---\nBody text here.\n"


def test_real_knowledge_base_loads_and_is_consistent():
    docs = load_knowledge(KB_DIR)
    assert len(docs) >= 15
    assert len({d.id for d in docs}) == len(docs)
    for d in docs:
        assert d.category in KNOWN_CATEGORIES, f"{d.id}: unknown category {d.category}"
        assert d.aliases, f"{d.id}: no aliases"
        assert len(d.content.split()) > 30, f"{d.id}: suspiciously short"
    assert sum(d.category == "service" for d in docs) == 5


def test_parse_document_reads_frontmatter_and_body():
    doc = parse_document("test-doc", VALID)
    assert doc.title == "Test Doc"
    assert doc.category == "service"
    assert doc.aliases == ("one", "two", "three")
    assert doc.content == "Body text here."


def test_parse_handles_bom_and_windows_line_endings():
    doc = parse_document("x", "\ufeff" + VALID.replace("\n", "\r\n"))
    assert doc.title == "Test Doc"
    assert "\r" not in doc.content


@pytest.mark.parametrize("raw, fragment", [
    ("No frontmatter at all", "missing YAML frontmatter"),
    ("---\ntitle: T\ncategory: service\n---\nBody\n", "aliases"),
    ("---\ntitle: T\ncategory: service\naliases: a\n---\n   \n", "body is empty"),
    ("---\ntitle: Bad: colon here\ncategory: x\naliases: a\n---\nBody\n", "invalid frontmatter"),
])
def test_malformed_documents_raise_clear_errors(raw, fragment):
    with pytest.raises(KnowledgeLoadError) as exc:
        parse_document("bad", raw)
    assert fragment in str(exc.value)


def test_missing_directory_raises(tmp_path):
    with pytest.raises(KnowledgeLoadError):
        load_knowledge(tmp_path / "does-not-exist")


def test_empty_directory_raises(tmp_path):
    with pytest.raises(KnowledgeLoadError):
        load_knowledge(tmp_path)