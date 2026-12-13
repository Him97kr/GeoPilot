import json

import httpx
import pytest
from google.adk.agents import Agent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import Runner
from google.adk.tools import FunctionTool
from google.genai import types

from geopilot import agents, tools
from geopilot.models import BUSY_MESSAGE, fallback_on_model_error
from geopilot.runtime import GeoPilot, build_user_text


@pytest.mark.parametrize("name", tools.__all__)
def test_every_tool_builds_a_valid_declaration(name):
    decl = FunctionTool(getattr(tools, name))._get_declaration()
    assert decl.name == name and decl.description


def test_agent_graph_builds():
    root = agents.make_root()
    assert [a.name for a in root.sub_agents] == ["trip_planner", "health_researcher", "data_analyst"]
    health = agents.make_health_researcher()
    names = {getattr(t, "name", getattr(t, "__name__", "")) for t in health.tools}
    assert {"search_pubmed", "search_ddbj", "get_who_outbreak_news", "web_search"} <= names
    for mode in agents.MODES:
        assert agents.make_agent(mode).name


def test_instructions_contain_safety_rules_and_date():
    from geopilot import prompts
    import datetime as dt

    text = prompts.health_instruction()
    assert "Never state a definitive cause" in text and dt.date.today().isoformat() in text


def test_build_user_text():
    assert build_user_text("hi", None) == "hi"
    assert build_user_text("hi", {"country": "Kenya"}).startswith('[Client context: {"country": "Kenya"}]')


class FakeLlm(BaseLlm):
    """Scripted model: call get_country_profile once, then answer using the tool result."""

    model: str = "fake"

    @classmethod
    def supported_models(cls):
        return ["fake"]

    async def generate_content_async(self, llm_request, stream=False):
        last = llm_request.contents[-1]
        responses = [p.function_response for p in (last.parts or []) if p.function_response]
        if responses:
            capital = responses[0].response.get("profile", {}).get("capital", "?")
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=f"Capital: {capital}")]))
        else:
            call = types.FunctionCall(name="get_country_profile", args={"country": "Kenya"})
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(function_call=call)]))


async def test_end_to_end_agent_calls_tool_and_streams(mock_http):
    mock_http(lambda req: httpx.Response(200, json={"data": {"country": {"name": "Kenya", "capital": "Nairobi"}}}))
    copilot = GeoPilot()
    agent = agents.make_data_analyst()
    agent.model = FakeLlm()
    copilot._runners["data"] = Runner(app_name="geopilot-data", agent=agent, session_service=copilot.sessions)

    events = [e async for e in copilot.stream("capital of Kenya?", mode="data", user_id="u1")]
    types_seen = [e["type"] for e in events]
    assert types_seen[0] == "session" and "status" in types_seen and types_seen[-1] == "final"
    assert events[-1]["text"] == "Capital: Nairobi"
    assert any(e.get("tool") == "get_country_profile" for e in events if e["type"] == "status")

    # same session id keeps working (multi-turn) and non-streaming helper agrees
    sid = events[0]["session_id"]
    res = await copilot.ask("and again?", mode="data", user_id="u1", session_id=sid)
    assert res["answer"] == "Capital: Nairobi" and res["tools_used"] == ["get_country_profile"] and not res["error"]


async def test_invalid_mode_raises():
    with pytest.raises(ValueError):
        GeoPilot()._runner("nope")


def _install_fake_litellm(monkeypatch, cls):
    """Stand in for google.adk.models.lite_llm so tests pass without the optional litellm package."""
    import sys
    import types as pytypes

    fake = pytypes.ModuleType("google.adk.models.lite_llm")
    fake.LiteLlm = cls
    monkeypatch.setitem(sys.modules, "google.adk.models.lite_llm", fake)


async def test_fallback_returns_busy_message_without_fallback_model():
    resp = await fallback_on_model_error(None, None, RuntimeError("429"))
    assert resp.content.parts[0].text == BUSY_MESSAGE


async def test_fallback_uses_litellm_when_configured(monkeypatch):
    monkeypatch.setenv("GEOPILOT_FALLBACK_MODEL", "groq/some-model")
    from geopilot import config

    config.get_settings.cache_clear()

    class StubLiteLlm:
        def __init__(self, model):
            assert model == "groq/some-model"

        async def generate_content_async(self, req, stream=False):
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="from fallback")]))

    _install_fake_litellm(monkeypatch, StubLiteLlm)
    resp = await fallback_on_model_error(None, None, RuntimeError("429"))
    assert resp.content.parts[0].text == "from fallback"


async def test_fallback_failure_degrades_to_busy_message(monkeypatch):
    monkeypatch.setenv("GEOPILOT_FALLBACK_MODEL", "groq/some-model")
    from geopilot import config

    config.get_settings.cache_clear()

    class Boom:
        def __init__(self, model):
            pass

        async def generate_content_async(self, req, stream=False):
            raise RuntimeError("down")
            yield  # pragma: no cover

    _install_fake_litellm(monkeypatch, Boom)
    resp = await fallback_on_model_error(None, None, RuntimeError("429"))
    assert resp.content.parts[0].text == BUSY_MESSAGE
