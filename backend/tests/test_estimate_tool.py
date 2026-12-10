import json

import pytest

from app.agent.prompts import build_system_prompt
from app.services.estimator import Estimator
from app.tools.estimate_tool import EstimateScopeTool
from app.tools.registry import ToolRegistry
from tests.helpers import make_config


def tool() -> EstimateScopeTool:
    return EstimateScopeTool(Estimator(make_config()))


def test_schema_enums_come_from_config():
    props = tool().input_schema["properties"]
    assert props["service_id"]["enum"] == ["chips", "web"]
    assert props["complexity"]["enum"] == ["simple", "standard", "complex"]
    assert props["features"]["items"]["enum"] == ["payments", "admin"]
    assert tool().input_schema["required"] == ["service_id"]


@pytest.mark.asyncio
async def test_tool_returns_estimate():
    r = await tool().run(service_id="web", complexity="standard", features=["payments"])
    assert r["is_sample"] is True and r["effort_weeks"] == {"min": 5, "max": 10}


@pytest.mark.asyncio
async def test_features_sent_as_comma_string_are_accepted():
    r = await tool().run(service_id="web", features="payments, admin")
    assert [f["key"] for f in r["features"]] == ["payments", "admin"]


@pytest.mark.asyncio
async def test_bad_input_returns_error_dict_with_valid_options_not_exception():
    r = await tool().run(service_id="web", features=["teleport"])
    assert "error" in r and "payments" in r["valid_features"]


@pytest.mark.asyncio
async def test_missing_service_id_is_a_recoverable_error():
    r = await tool().run()
    assert "error" in r and "valid_service_ids" in r


@pytest.mark.asyncio
async def test_works_through_registry_as_json():
    registry = ToolRegistry([tool()])
    output, is_error = await registry.execute("estimate_scope", {"service_id": "web", "extra": 1})
    assert not is_error and json.loads(output)["estimable"] is True


def test_prompt_mentions_estimator_only_when_enabled():
    assert "estimate_scope" in build_system_prompt(estimator_enabled=True)
    assert "estimate_scope" not in build_system_prompt(estimator_enabled=False)
    assert "never state a price" in build_system_prompt(estimator_enabled=False).lower()