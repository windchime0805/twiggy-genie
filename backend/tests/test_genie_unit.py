import asyncio
import secrets
from unittest.mock import Mock, patch

import pytest
from google.genai import errors, types

from app.agent.confirmation import (ConfirmationDecision, cart_matches_preview, classify_confirmation,
                                    model_preview, public_preview)
from app.agent.agent import _serialized_call
from app.agent.constraints import ConstraintState, apply_constraints, extract_constraints
from app.agent.tool_registry import MODEL_VISIBLE_TOOLS, ToolArgumentError, to_llm_tools, validate_tool_arguments
from app.config import Settings
from app.main import configuration_diagnostics
from app.mcp_client.client import MCPClientError, MCPToolSpec, resolve_mcp_endpoint
from app.llm.base import LLMMessage, LLMProviderError, LLMToolCall, LLMToolDefinition
from app.llm.gemini import GeminiProvider


def test_confirmation_requires_explicit_order_language():
    assert classify_confirmation("yes") == ConfirmationDecision.CONFIRM
    assert classify_confirmation("yes, place it") == ConfirmationDecision.CONFIRM
    assert classify_confirmation("yes, place it!") == ConfirmationDecision.CONFIRM
    assert classify_confirmation("What if I say yes, place it?") == ConfirmationDecision.AMBIGUOUS
    assert classify_confirmation("Is that the final amount?") == ConfirmationDecision.AMBIGUOUS
    assert classify_confirmation("sounds good") == ConfirmationDecision.AMBIGUOUS
    assert classify_confirmation("not yet") == ConfirmationDecision.DECLINE


def test_place_order_is_not_exposed_as_a_model_tool():
    specs = [MCPToolSpec(name, "", {"type": "object", "properties": {}})
             for name in MODEL_VISIBLE_TOOLS | {"place_order"}]
    tools = to_llm_tools(specs)
    assert "place_order" not in {tool.name for tool in tools}
    assert {tool.name for tool in tools} == MODEL_VISIBLE_TOOLS


def test_confirmation_id_is_removed_and_preview_must_match_cart():
    preview = {"confirmation_id": "secret", "address": "private", "restaurant_id": "r1", "total": 180,
               "items": [{"dish_id": "d1", "quantity": 2, "unit_price": 90}]}
    cart = {key: value for key, value in preview.items() if key not in {"confirmation_id", "address"}}
    assert "confirmation_id" not in public_preview(preview)
    assert "address" in public_preview(preview)
    assert "address" not in model_preview(preview)
    assert cart_matches_preview(preview, cart)
    assert not cart_matches_preview(preview, {**cart, "total": 181})


def test_constraints_default_dish_budget_to_per_item_and_allow_explicit_total():
    state, _ = extract_constraints("vegetarian, no peanuts, under Rs. 500")
    assert state.diet == "veg"
    assert state.exclude_allergens == ["peanut"]
    assert state.budget_scope == "per_item"
    assert state.max_price == 500
    state, _ = extract_constraints("make that the whole order", state)
    assert state.budget_scope == "total"
    args = apply_constraints("search_restaurants", {"max_price": 900}, state)
    assert args["max_price"] == 500
    assert args["exclude_allergens"] == ["peanut"]


def test_nonvegetarian_and_spice_updates_are_parsed_without_contradiction():
    state, _ = extract_constraints("non-vegetarian, extra spicy")
    assert state.diet == "nonveg"
    assert state.min_spice == 4 and state.max_spice is None
    state, _ = extract_constraints("mild instead", state)
    assert state.max_spice == 2 and state.min_spice is None


def test_tool_arguments_reject_unknown_fields_and_invalid_types():
    schema = MCPToolSpec("view_cart", "", {"type": "object", "properties": {
        "limit": {"type": "integer", "minimum": 1}}, "additionalProperties": False})
    assert validate_tool_arguments(schema, {"limit": 2}) == {"limit": 2}
    try:
        validate_tool_arguments(schema, {"limit": True})
        assert False, "boolean must not satisfy an integer schema"
    except ToolArgumentError:
        pass
    try:
        validate_tool_arguments(schema, {"surprise": 1})
        assert False, "unknown tool arguments must be rejected"
    except ToolArgumentError:
        pass


def test_mcp_endpoint_resolution_is_exact_and_stays_on_render_origin():
    settings = Settings(database_url="postgresql+psycopg://test:test@127.0.0.1/twiggy_genie_test",
                        jwt_secret=secrets.token_urlsafe(48), mcp_base_url="")
    assert resolve_mcp_endpoint(settings, "https://twiggy.example") == "https://twiggy.example/mcp"
    configured = settings.model_copy(update={"mcp_base_url": "http://localhost:8000/mcp"})
    assert resolve_mcp_endpoint(configured) == "http://localhost:8000/mcp"
    for invalid in ("https://wrong.example/mcp", "https://wrong.example/mcp/mcp", "http://remote.example/mcp"):
        with pytest.raises(MCPClientError):
            resolve_mcp_endpoint(settings.model_copy(update={"mcp_base_url": invalid}),
                                 "https://twiggy.example")


def test_gemini_adapter_parses_function_call_and_function_response_without_network():
    provider = GeminiProvider(api_key="local-test-only", model="gemini-3.8-flash")
    candidate = types.Candidate(
        content=types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(
            id="call-1", name="search_restaurants", args={"query": "biryani"}),
            thought_signature=b"opaque-test-signature")]),
        finish_reason="STOP",
    )
    response = types.GenerateContentResponse(
        candidates=[candidate],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=11, candidates_token_count=7, total_token_count=18),
    )
    provider._client.models.generate_content = Mock(return_value=response)
    try:
        result = asyncio.run(provider.complete(
            system="system", messages=[LLMMessage(role="user", content="find biryani")],
            tools=[LLMToolDefinition(name="search_restaurants", input_schema={
                "type": "object", "properties": {"query": {"type": "string"}}})],
        ))
        contents = GeminiProvider._contents([
            LLMMessage(role="assistant", tool_calls=result.tool_calls),
            LLMMessage(role="tool", tool_name="search_restaurants", tool_call_id="call-1", content="{}"),
        ], types)
        assert result.tool_calls[0].name == "search_restaurants"
        assert result.tool_calls[0].arguments == {"query": "biryani"}
        assert result.tool_calls[0].thought_signature == "b3BhcXVlLXRlc3Qtc2lnbmF0dXJl"
        assert result.usage.total_tokens == 18
        request_config = provider._client.models.generate_content.call_args.kwargs["config"]
        assert request_config.max_output_tokens == 512
        assert request_config.thinking_config.thinking_level == types.ThinkingLevel.LOW
        assert [item.role for item in contents] == ["model", "user"]
        assert contents[0].parts[0].thought_signature == b"opaque-test-signature"
        assert contents[1].parts[0].function_response.name == "search_restaurants"
        assert contents[1].parts[0].function_response.id == "call-1"
    finally:
        asyncio.run(provider.aclose())


def test_gemini_client_uses_bounded_http_retry_budget():
    with patch("google.genai.Client") as client_factory:
        GeminiProvider(api_key="local-test-only", model="gemini-3.8-flash", timeout_seconds=60)

    http_options = client_factory.call_args.kwargs["http_options"]
    assert http_options.timeout == 18_000
    assert http_options.retry_options.attempts == 3
    assert http_options.retry_options.initial_delay == 0.5
    assert http_options.retry_options.max_delay == 1.0
    assert http_options.retry_options.exp_base == 2.0
    assert 429 not in http_options.retry_options.http_status_codes
    assert 503 in http_options.retry_options.http_status_codes


def test_gemini_function_response_omits_synthetic_call_id():
    from google.genai import types

    contents = GeminiProvider._contents([
        LLMMessage(role="tool", tool_name="search_restaurants", tool_call_id="gemini-call-0",
                   content='{"is_error": false, "result": {}}'),
    ], types)

    assert contents[0].parts[0].function_response.id is None


def test_gemini_thought_signature_is_preserved_in_persisted_tool_call():
    call = LLMToolCall(id="call-1", name="search_restaurants", arguments={"query": "paneer"},
                       thought_signature="b3BhcXVlLXRlc3Qtc2lnbmF0dXJl")

    assert _serialized_call(call)["thought_signature"] == call.thought_signature


def test_gemini_429_is_reported_as_quota_and_logged_without_error_body(caplog):
    provider = GeminiProvider(api_key="local-test-only", model="gemini-3.8-flash")
    provider._client.models.generate_content = Mock(side_effect=errors.ClientError(
        429, {"error": {"status": "RESOURCE_EXHAUSTED", "message": "private provider detail",
                         "details": [{"reason": "RATE_LIMIT_EXCEEDED"}]}}))
    try:
        with pytest.raises(LLMProviderError) as caught:
            asyncio.run(provider.complete(
                system="system", messages=[LLMMessage(role="user", content="hello")], tools=[]))
        assert caught.value.code == "provider_quota"
        assert "http_status=429 provider_status=RESOURCE_EXHAUSTED reason=RATE_LIMIT_EXCEEDED" in caplog.text
        assert "private provider detail" not in caplog.text
    finally:
        asyncio.run(provider.aclose())


def test_gemini_bad_request_is_not_classified_as_retryable_fallback_error():
    provider = GeminiProvider(api_key="local-test-only", model="gemini-3.8-flash")
    provider._client.models.generate_content = Mock(side_effect=errors.ClientError(
        400, {"error": {"status": "INVALID_ARGUMENT", "message": "private detail"}}))
    try:
        with pytest.raises(LLMProviderError) as caught:
            asyncio.run(provider.complete(
                system="system", messages=[LLMMessage(role="user", content="hello")], tools=[]))
        assert caught.value.code == "provider_rejected"
        assert caught.value.retryable is False
        assert "private detail" not in str(caught.value)
    finally:
        asyncio.run(provider.aclose())


def test_config_diagnostics_report_only_boolean_statuses():
    settings = Settings(
        database_url="postgresql://unused",
        jwt_secret="x" * 32,
        llm_provider="",
        gemini_api_key=None,
        gemini_model="",
    )

    status = configuration_diagnostics(settings)

    assert status["genie_enabled"] is True
    assert status["llm_provider_set"] is False
    assert status["gemini_api_key_present"] is False
    assert status["gemini_model_present"] is False
    assert status["provider_configured"] is False
    assert status["genie_ready"] is False
    assert all(type(value) is bool for value in status.values())


def test_config_diagnostics_recognize_complete_gemini_configuration():
    settings = Settings(
        database_url="postgresql://unused",
        jwt_secret="x" * 32,
        llm_provider="gemini",
        gemini_api_key="diagnostic-test-key",
        gemini_model="gemini-3.8-flash",
    )

    status = configuration_diagnostics(settings)

    assert status["gemini_provider_selected"] is True
    assert status["gemini_api_key_present"] is True
    assert status["gemini_model_present"] is True
    assert status["provider_configured"] is True
    assert status["genie_ready"] is True
    assert all(type(value) is bool for value in status.values())


def test_configz_route_is_uncached_and_boolean_only():
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as client:
        response = client.get("/api/configz")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert all(type(value) is bool for value in response.json().values())
