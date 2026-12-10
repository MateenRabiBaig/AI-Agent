"""Reads the hand-written knowledge base (Markdown + YAML frontmatter) from disk."""
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
_REQUIRED_FIELDS = ("title", "category", "aliases")


class KnowledgeLoadError(Exception):
    """Raised at startup when the knowledge base is missing or malformed."""


@dataclass(frozen=True)
class KnowledgeDoc:
    id: str                    # file name without extension
    title: str
    category: str              # service | portfolio | company | contact | process | technology | policy
    aliases: tuple[str, ...]   # synonyms that help keyword search
    content: str


def parse_document(doc_id: str, raw: str) -> KnowledgeDoc:
    text = raw.lstrip("\ufeff").replace("\r\n", "\n")   # tolerate BOM and Windows line endings
    match = _FRONTMATTER.match(text)
    if not match:
        raise KnowledgeLoadError(f"{doc_id}: missing YAML frontmatter (--- ... ---) at top of file")
    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        raise KnowledgeLoadError(f"{doc_id}: invalid frontmatter ({exc})") from exc
    if not isinstance(meta, dict):
        raise KnowledgeLoadError(f"{doc_id}: frontmatter must be key: value pairs")

    missing = [f for f in _REQUIRED_FIELDS if not meta.get(f)]
    if missing:
        raise KnowledgeLoadError(f"{doc_id}: missing frontmatter field(s): {', '.join(missing)}")

    content = match.group(2).strip()
    if not content:
        raise KnowledgeLoadError(f"{doc_id}: document body is empty")

    aliases = tuple(a.strip() for a in str(meta["aliases"]).split(",") if a.strip())
    return KnowledgeDoc(
        id=doc_id,
        title=str(meta["title"]).strip(),
        category=str(meta["category"]).strip().lower(),
        aliases=aliases,
        content=content,
    )


def load_knowledge(directory: Path) -> list[KnowledgeDoc]:
    if not directory.is_dir():
        raise KnowledgeLoadError(f"Knowledge directory not found: {directory}")
    docs = [
        parse_document(p.stem, p.read_text(encoding="utf-8"))
        for p in sorted(directory.glob("*.md"))
    ]
    if not docs:
        raise KnowledgeLoadError(f"No .md files found in {directory}")
    return docs