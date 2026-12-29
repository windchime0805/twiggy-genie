import asyncio
import json

import pytest

from app.llm.base import LLMMessage, LLMProviderError, LLMResponse, LLMToolCall, LLMToolDefinition
from app.llm.demo import DemoLLMProvider
from app.llm.fallback import FallbackLLMProvider
from app.agent.constraints import apply_constraints, extract_constraints


class SequencedProvider:
    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    async def complete(self, *, system, messages, tools):
        self.calls += 1
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


TOOLS = [LLMToolDefinition(name="search_restaurants", input_schema={
    "type": "object", "properties": {"query": {"type": "string"}},
})]


@pytest.mark.parametrize("code", ["provider_quota", "provider_unavailable", "provider_timeout"])
def test_retryable_gemini_failures_use_deterministic_fallback_and_recover(code):
    now = [10.0]
    primary = SequencedProvider([
        LLMProviderError(code, "sanitized", retryable=True),
        LLMResponse(content="Gemini recovered."),
    ])
    provider = FallbackLLMProvider(primary, DemoLLMProvider(), cooldown_seconds=20,
                                   clock=lambda: now[0])
    messages = [LLMMessage(role="user", content="Find paneer restaurants under Rs. 300")]

    fallback_response = asyncio.run(provider.complete(system="", messages=messages, tools=TOOLS))

    assert fallback_response.fallback_used is True
    assert fallback_response.tool_calls == [LLMToolCall(
        id="demo-search_restaurants", name="search_restaurants",
        arguments={"query": "paneer", "max_price": 300})]
    assert primary.calls == 1

    during_cooldown = asyncio.run(provider.complete(system="", messages=messages, tools=TOOLS))
    assert during_cooldown.fallback_used is True
    assert primary.calls == 1

    now[0] += 21
    recovered = asyncio.run(provider.complete(system="", messages=messages, tools=TOOLS))
    assert recovered.content == "Gemini recovered."
    assert recovered.fallback_used is False
    assert primary.calls == 2


@pytest.mark.parametrize("prompt,expected", [
    ("Find vegetarian paneer dishes under Rs. 300", {"query": "paneer", "max_price": 300, "diet": "veg"}),
    ("Find vegetarian biryani under Rs. 300 per dish", {"cuisine": "Biryani", "max_price": 300, "diet": "veg"}),
])
def test_fallback_search_constraints_cover_paneer_biryani_and_vegetarian(prompt, expected):
    provider = DemoLLMProvider()
    response = asyncio.run(provider.complete(system="", messages=[LLMMessage(role="user", content=prompt)],
                                             tools=TOOLS))
    state, _ = extract_constraints(prompt)

    assert apply_constraints("search_restaurants", response.tool_calls[0].arguments, state) == expected


def test_fallback_uses_only_authenticated_tool_results_for_menu_prices():
    provider = DemoLLMProvider()
    menu = {"restaurant": {"name": "Verified Kitchen"}, "dishes": [
        {"dish_id": "D1", "name": "Paneer Biryani", "price": 280},
    ]}
    messages = [
        LLMMessage(role="user", content="Show me the menu"),
        LLMMessage(role="assistant", tool_calls=[LLMToolCall(
            id="menu", name="get_menu", arguments={"restaurant_id": "R1"})]),
        LLMMessage(role="tool", tool_name="get_menu", content=json.dumps({"result": menu, "is_error": False})),
    ]
    response = asyncio.run(provider.complete(system="", messages=messages, tools=TOOLS))

    assert "Verified Kitchen" in response.content
    assert "280" not in response.content
    assert "Paneer Biryani" not in response.content
