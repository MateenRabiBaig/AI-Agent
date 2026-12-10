"""Tools for browsing the service catalog and searching the knowledge base."""
from typing import Any

from app.knowledge.search import KnowledgeIndex
from app.tools.base import Tool


class ListServicesTool(Tool):
    name = "list_services"
    description = "List Shellsort's services and their summaries."
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, index: KnowledgeIndex) -> None:
        self._index = index

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        services = [
            {"name": doc.title, "summary": doc.content}
            for doc in self._index.by_category("service")
        ]
        return {"services": services}


class SearchKnowledgeTool(Tool):
    name = "search_knowledge"
    description = "Search Shellsort's knowledge base for facts relevant to the visitor's question."
    input_schema = {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "The question or keywords to search."}},
        "required": ["query"],
    }

    def __init__(self, index: KnowledgeIndex, limit: int = 5) -> None:
        self._index = index
        self._limit = limit

    async def run(self, query: str = "", **kwargs: Any) -> dict[str, Any]:
        hits = self._index.search(query, limit=self._limit) if isinstance(query, str) else []
        if not hits:
            return {"results": [], "note": "No matching knowledge base entries. Do not guess."}
        return {
            "results": [
                {"id": hit.doc.id, "title": hit.doc.title, "category": hit.doc.category,
                 "content": hit.doc.content}
                for hit in hits
            ]
        }
