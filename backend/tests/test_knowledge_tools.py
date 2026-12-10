import json
from functools import lru_cache
from pathlib import Path

import pytest

from app.knowledge.loader import load_knowledge
from app.knowledge.search import KnowledgeIndex
from app.tools.knowledge_tools import ListServicesTool, SearchKnowledgeTool
from app.tools.registry import ToolRegistry

KB_DIR = Path(__file__).resolve().parents[1] / "data" / "knowledge"


@lru_cache(maxsize=1)
def index() -> KnowledgeIndex:
    return KnowledgeIndex(load_knowledge(KB_DIR))


@pytest.mark.asyncio
async def test_list_services_returns_all_five_with_summaries():
    result = await ListServicesTool(index()).run()
    names = [s["name"] for s in result["services"]]
    assert len(names) == 5
    assert "VLSI Design and Semiconductor Engineering" in names
    assert all(len(s["summary"]) > 40 for s in result["services"])


@pytest.mark.asyncio
async def test_search_tool_returns_content_for_the_model():
    result = await SearchKnowledgeTool(index()).run(query="contact email")
    assert result["results"][0]["id"] == "contact-details"
    assert "contact@shellsorttechnologies.com" in result["results"][0]["content"]


@pytest.mark.asyncio
async def test_search_tool_tells_model_not_to_guess_when_empty():
    result = await SearchKnowledgeTool(index()).run(query="zzzzqqqq")
    assert result["results"] == []
    assert "Do not guess" in result["note"]


@pytest.mark.asyncio
async def test_search_tool_tolerates_missing_or_extra_arguments():
    tool = SearchKnowledgeTool(index())
    assert (await tool.run())["results"] == []                      # model forgot the argument
    assert (await tool.run(query="pricing", foo="bar"))["results"]  # model added an unknown one


@pytest.mark.asyncio
async def test_tools_work_through_the_registry_as_valid_json():
    registry = ToolRegistry([ListServicesTool(index()), SearchKnowledgeTool(index())])
    output, is_error = await registry.execute("search_knowledge", {"query": "pricing"})
    assert not is_error
    assert json.loads(output)["results"][0]["id"] == "pricing-and-timelines"
    names = [s["function"]["name"] for s in registry.schemas()]
    assert sorted(names) == ["list_services", "search_knowledge"]