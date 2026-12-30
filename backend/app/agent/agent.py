"""Bounded conversational orchestration over the existing authenticated MCP tools."""
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.confirmation import (ConfirmationDecision, cart_matches_preview, classify_confirmation,
                                    explicit_cancel_intent, is_expired, model_preview, public_preview)
from app.agent.constraints import ConstraintState, apply_constraints, extract_constraints, tool_schema_by_name
from app.agent.context import append_message, json_text, load_history
from app.agent.prompts import SYSTEM_PROMPT, trusted_context
from app.agent.response_builder import order_message, preview_message, recommendations_from
from app.config import Settings
from app.llm.base import LLMMessage, LLMProvider, LLMProviderError, LLMUsage
from app.mcp_client.client import MCPClient, MCPClientError, MCPToolResult
from app.models import GenieConversation, GenieMessage, User
from app.schemas.genie import GenieAction, GenieChatResponse, GenieUsage
from app.agent.tool_registry import ToolArgumentError, to_llm_tools, validate_tool_arguments


class GenieNotFound(Exception):
    pass


def _intent(tool: str | None) -> str | None:
    return {
        "search_restaurants": "restaurant_search", "get_menu": "menu_lookup",
        "add_to_cart": "cart_update", "view_cart": "cart_view", "preview_order": "order_preview",
        "place_order": "place_order", "track_order": "order_tracking", "cancel_order": "order_cancellation",
    }.get(tool)


def _provider_user_message(message: str) -> str:
    return message.strip()


def _error_code(text: str) -> str:
    match = re.search(r"\[([a-z_]+)\]", text or "")
    return match.group(1) if match else "tool_error"


def _second_confirmation_id(text: str) -> str | None:
    match = re.search(r"confirmation_id\s+([A-Za-z0-9_-]{12,})", text or "", re.IGNORECASE)
    return match.group(1) if match else None


def _mcp_payload(result: MCPToolResult) -> Any:
    if result.data is not None:
        return result.data
    if result.text:
        try:
            return json.loads(result.text)
        except json.JSONDecodeError:
            return {"text": result.text}
    return {}


def _usage_add(current: LLMUsage, new: LLMUsage) -> LLMUsage:
    def add(a, b):
        return None if a is None and b is None else (a or 0) + (b or 0)
    return LLMUsage(input_tokens=add(current.input_tokens, new.input_tokens),
                    output_tokens=add(current.output_tokens, new.output_tokens),
                    total_tokens=add(current.total_tokens, new.total_tokens))


def _serialized_call(call) -> dict:
    serialized = {"id": call.id, "name": call.name, "arguments": call.arguments}
    if call.thought_signature:
        serialized["thought_signature"] = call.thought_signature
    return serialized


def _messages_for_profile(profile, state: dict) -> str:
    return trusted_context(profile, state.get("constraints", {}))


def _looks_like_cart_change(message: str) -> bool:
    return bool(re.search(r"\b(add|remove|change|update|quantity|make it|make that|replace|swap)\b", message,
                          re.IGNORECASE))


def _is_food_discovery_request(message: str) -> bool:
    text = message.lower()
    has_food = bool(re.search(
        r"\b(?:restaurants?|food|dishes?|vegetarian|vegan|jain|eggetarian|non[- ]?vegetarian|"
        r"cuisine|meals?|breakfast|lunch|dinner|paneer|biryani|dosa|idli|upma|pulao|pizza|noodles|thali|salad)\b",
        text,
    ))
    has_search_intent = bool(re.search(
        r"\b(?:find|search|recommend|suggest|show|looking for|browse|list)\b", text,
    ))
    has_search_constraint = bool(re.search(
        r"\b(?:under|below|up to|at most|less than|within|near me|nearby)\b", text,
    ))
    return has_food and (has_search_intent or has_search_constraint)


def _is_short_affirmative(message: str) -> bool:
    return bool(re.fullmatch(r"\s*(?:yes|yes please|yeah|yep|ok|okay|sure)\s*[.!]?\s*", message, re.I))


def _legacy_latest_intent(state: dict, latest_assistant: GenieMessage | None) -> str | None:
    intent = state.get("last_assistant_intent")
    if intent or latest_assistant is None:
        return intent
    content = latest_assistant.content.strip().lower()
    if content.startswith("should ") and "each dish" in content and "whole order" in content:
        return "budget_clarification"
    if content.startswith("order placed:"):
        return "place_order"
    return None


class GenieAgent:
    def __init__(self, db: Session, user: User, token: str, *, provider: LLMProvider,
                 mcp_client: MCPClient, settings: Settings):
        self.db = db
        self.user = user
        self.token = token
        self.provider = provider
        self.mcp = mcp_client
        self.settings = settings

    def _new_conversation(self, first_message: str) -> GenieConversation:
        title = re.sub(r"\s+", " ", first_message.strip())[:120] or "New conversation"
        conversation = GenieConversation(user_id=self.user.id, title=title, state={})
        self.db.add(conversation)
        self.db.commit()
        return conversation

    def _locked_conversation(self, conversation_id: uuid.UUID | None, first_message: str) -> GenieConversation:
        if conversation_id is None:
            conversation = self._new_conversation(first_message)
            conversation_id = conversation.id
        conversation = self.db.scalar(
            select(GenieConversation).where(
                GenieConversation.id == conversation_id, GenieConversation.user_id == self.user.id
            ).with_for_update())
        if conversation is None:
            raise GenieNotFound
        return conversation

    def _save_response(self, conversation: GenieConversation, state: dict, message: str, *,
                       status: str = "completed", intent: str | None = None,
                       actions: list[GenieAction] | None = None, recommendations: list[dict] | None = None,
                       cart: dict | None = None, confirmation: dict | None = None,
                       warnings: list[str] | None = None, usage: LLMUsage | None = None,
                       tool_calls: int = 0) -> GenieChatResponse:
        state["last_assistant_intent"] = intent
        state["last_assistant_status"] = status
        state.pop("awaiting_clarification", None)
        append_message(self.db, conversation, "assistant", message)
        conversation.state = state
        conversation.state_version += 1
        conversation.updated_at = datetime.now(timezone.utc)
        result = GenieChatResponse(
            conversation_id=conversation.id, message=message, status=status, intent=intent,
            actions=actions or [], recommendations=recommendations or [], cart=cart,
            confirmation=confirmation, warnings=warnings or [],
            usage=GenieUsage(input_tokens=usage.input_tokens if usage else None,
                             output_tokens=usage.output_tokens if usage else None, tool_calls=tool_calls),
        )
        self.db.commit()
        return result

    def _public_order(self, order: dict) -> dict:
        return {key: value for key, value in order.items() if key not in {"address", "confirmation_id"}}

    def _preview_response(self, conversation: GenieConversation, state: dict, preview: dict, *,
                          actions: list[GenieAction], warnings: list[str] | None = None,
                          second_confirmation: bool = False) -> GenieChatResponse:
        pending = state.get("pending_confirmation") or {}
        budget = None
        constraints = state.get("constraints", {})
        if constraints.get("budget_scope") == "total":
            budget = constraints.get("budget_amount")
        content = preview_message(preview, second_confirmation=second_confirmation,
                                  requested_total_budget=budget)
        return self._save_response(
            conversation, state, content, status="awaiting_confirmation", intent="order_preview",
            actions=actions, confirmation=public_preview(preview), warnings=warnings,
        )

    async def _refresh_preview(self, conversation: GenieConversation, state: dict,
                               actions: list[GenieAction]) -> GenieChatResponse:
        try:
            result = await self.mcp.call_tool(self.token, "preview_order", {})
        except MCPClientError:
            state.pop("pending_confirmation", None)
            return self._save_response(conversation, state,
                "I couldn't refresh the preview, so I did not place an order. Please try previewing your cart again.",
                status="error", intent="order_preview", actions=actions)
        data = _mcp_payload(result)
        if result.is_error or not isinstance(data, dict) or not data.get("confirmation_id"):
            state.pop("pending_confirmation", None)
            return self._save_response(conversation, state,
                "The cart changed or is no longer orderable. No order was placed. Please review your cart and preview it again.",
                status="awaiting_user_input", intent="order_preview",
                actions=actions + [GenieAction(tool="preview_order", status="error")])
        state["pending_confirmation"] = {
            "confirmation_id": data["confirmation_id"], "preview": data,
            "expires_at": data.get("expires_at"), "approvals": 0,
            "needs_second_confirmation": bool(data.get("needs_second_confirmation")),
        }
        actions.append(GenieAction(tool="preview_order", status="success"))
        return self._preview_response(conversation, state, data, actions=actions,
                                      warnings=["The cart changed after the earlier preview; this is a new preview."])

    async def _resolve_confirmation(self, conversation: GenieConversation, state: dict,
                                    message: str) -> GenieChatResponse:
        pending = state.get("pending_confirmation") or {}
        decision = classify_confirmation(message)
        if decision == ConfirmationDecision.DECLINE:
            state.pop("pending_confirmation", None)
            return self._save_response(conversation, state, "Okay, I did not place the order.",
                                       status="completed", intent="order_preview")
        if decision == ConfirmationDecision.AMBIGUOUS:
            return self._preview_response(conversation, state, pending.get("preview", {}), actions=[],
                                          warnings=["I need a clear confirmation before placing this order."])
        if is_expired(pending.get("expires_at")):
            state.pop("pending_confirmation", None)
            return self._save_response(conversation, state,
                "That preview expired. No order was placed. Ask me to preview the cart again.",
                status="awaiting_user_input", intent="order_preview")

        actions: list[GenieAction] = []
        try:
            cart_result = await self.mcp.call_tool(self.token, "view_cart", {})
        except MCPClientError:
            return self._save_response(conversation, state,
                "I couldn't verify the cart, so I did not place the order. Please try again shortly.",
                status="error", intent="order_preview")
        cart = _mcp_payload(cart_result)
        preview = pending.get("preview") or {}
        if cart_result.is_error or not isinstance(cart, dict) or not cart_matches_preview(preview, cart):
            return await self._refresh_preview(conversation, state, actions)
        actions.append(GenieAction(tool="view_cart", status="success"))

        try:
            result = await self.mcp.call_tool(self.token, "place_order",
                                              {"confirmation_id": pending.get("confirmation_id", "")})
        except MCPClientError:
            state["placement_unknown"] = True
            state.pop("pending_confirmation", None)
            return self._save_response(conversation, state,
                "I couldn't verify whether the order request completed. I will not retry it automatically. "
                "Please check the order in the application before trying again.",
                status="error", intent="place_order",
                actions=actions + [GenieAction(tool="place_order", status="unknown")],
                warnings=["Order status is unknown; do not repeat the confirmation until it is checked."])
        data = _mcp_payload(result)
        if result.is_error:
            error_text = result.text or ""
            code = _error_code(error_text)
            if code == "second_confirmation_required":
                second_id = _second_confirmation_id(error_text)
                if second_id:
                    pending["confirmation_id"] = second_id
                    pending["expires_at"] = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
                    pending["approvals"] = int(pending.get("approvals", 0)) + 1
                    pending["needs_second_confirmation"] = True
                    state["pending_confirmation"] = pending
                    return self._preview_response(
                        conversation, state, preview,
                        actions=actions + [GenieAction(tool="place_order", status="confirmation_required")],
                        warnings=["The backend requires a second explicit confirmation."], second_confirmation=True)
            if code in {"cart_changed", "confirmation_expired", "invalid_confirmation"}:
                return await self._refresh_preview(conversation, state,
                    actions + [GenieAction(tool="place_order", status=code)])
            if code == "confirmation_used":
                state["placement_unknown"] = True
                state.pop("pending_confirmation", None)
                return self._save_response(conversation, state,
                    "The preview confirmation has already been consumed, but I couldn't verify an order result. "
                    "I did not retry it. Please check the application before continuing.", status="error",
                    intent="place_order", actions=actions + [GenieAction(tool="place_order", status="unknown")])
            return self._save_response(conversation, state,
                "The backend rejected this order request. No successful order result was returned; please review the cart and try a fresh preview.",
                status="blocked", intent="place_order",
                actions=actions + [GenieAction(tool="place_order", status="rejected")])
        if not isinstance(data, dict) or not data.get("order_id"):
            state["placement_unknown"] = True
            state.pop("pending_confirmation", None)
            return self._save_response(conversation, state,
                "The order service returned an incomplete result. I will not retry automatically; please check the application.",
                status="error", intent="place_order",
                actions=actions + [GenieAction(tool="place_order", status="unknown")])
        state.pop("pending_confirmation", None)
        state["last_order_id"] = data["order_id"]
        state["last_order"] = self._public_order(data)
        state.pop("placement_unknown", None)
        return self._save_response(conversation, state, order_message(data), status="order_placed",
                                   intent="place_order",
                                   actions=actions + [GenieAction(tool="place_order", status="success")],
                                   cart={"restaurant_id": None, "items": [], "total": 0, "warnings": []})

    async def chat(self, conversation_id: uuid.UUID | None, message: str) -> GenieChatResponse:
        message = _provider_user_message(message)
        if not message:
            raise ValueError("message must not be empty")
        self.db.commit()
        conversation = self._locked_conversation(conversation_id, message)
        state = dict(conversation.state or {})
        if conversation.state_version == 0 and conversation.title == "New conversation":
            conversation.title = re.sub(r"\s+", " ", message)[:120] or "New conversation"
        latest_assistant = self.db.scalar(
            select(GenieMessage).where(
                GenieMessage.conversation_id == conversation.id,
                GenieMessage.role == "assistant",
            ).order_by(GenieMessage.sequence.desc()).limit(1)
        )
        latest_intent = _legacy_latest_intent(state, latest_assistant)
        is_food_search = _is_food_discovery_request(message)
        append_message(self.db, conversation, "user", message)
        previous = ConstraintState() if is_food_search else ConstraintState.model_validate(state.get("constraints", {}))
        constraints, constraint_warnings = extract_constraints(message, previous)
        state["constraints"] = constraints.model_dump(mode="json")

        if state.get("placement_unknown") and not is_food_search:
            return self._save_response(conversation, state,
                "I can't safely retry an order with an unknown result. Check its status in the application first.",
                status="error", warnings=["No order retry was attempted."])

        pending = state.get("pending_confirmation")
        resolving_budget_clarification = False
        if is_food_search:
            # A fresh search supersedes a preview question without touching the cart or order.
            state.pop("pending_confirmation", None)
            state.pop("awaiting_clarification", None)
            pending = None
        elif pending:
            decision = classify_confirmation(message)
            if decision != ConfirmationDecision.AMBIGUOUS or not _looks_like_cart_change(message):
                return await self._resolve_confirmation(conversation, state, message)
            state.pop("pending_confirmation", None)

        if (not is_food_search and not pending and latest_intent == "budget_clarification"
                and _is_short_affirmative(message)):
            amount = constraints.budget_amount
            if amount is not None:
                constraints.budget_scope = "per_item"
                constraints.max_price = amount
                state["constraints"] = constraints.model_dump(mode="json")
                resolving_budget_clarification = True

        resolving_latest_question = bool(
            not is_food_search and not pending and not resolving_budget_clarification
            and _is_short_affirmative(message) and latest_assistant
            and latest_assistant.content.strip().endswith("?")
            and latest_intent not in {"order_preview", "place_order"}
        )

        if (not is_food_search and not pending and not resolving_budget_clarification
                and not resolving_latest_question
                and classify_confirmation(message) == ConfirmationDecision.CONFIRM):
            if latest_intent == "place_order" and state.get("last_order"):
                order = state["last_order"]
                return self._save_response(conversation, state,
                    "That order was already placed; I did not place another one.\n" + order_message(order),
                    status="order_placed", intent="place_order", actions=[
                        GenieAction(tool="place_order", status="already_placed")])
            return self._save_response(conversation, state,
                "I need to show you a current order preview before I can accept confirmation.",
                status="awaiting_user_input", intent="order_preview")

        if re.search(r"\b(?:under|below|up to|at most|less than|within)\s+(?:₹|rs\.?\s*|rupees?\s*)?\d{2,6}\b", message, re.I) \
                and constraints.budget_scope == "ambiguous":
            amount = constraints.budget_amount
            return self._save_response(conversation, state,
                f"Should ₹{amount} be your maximum for each dish or for the whole order?",
                status="awaiting_user_input", intent="budget_clarification", warnings=constraint_warnings)
        if constraints.unsupported_ingredients:
            items = ", ".join(constraints.unsupported_ingredients)
            return self._save_response(conversation, state,
                f"The catalogue doesn't provide ingredient data to verify {items}. I haven't searched or added anything. "
                "Say ‘search anyway’ if you want me to continue without that ingredient filter.",
                status="blocked", warnings=constraint_warnings + ["Ingredient metadata is incomplete."])

        if not self.settings.genie_enabled:
            return self._save_response(conversation, state, "Genie is disabled for this service.",
                                       status="provider_unavailable")
        if not self.user.profile:
            return self._save_response(conversation, state, "Your profile is unavailable, so I can't safely make recommendations.",
                                       status="error")
        try:
            specs = await self.mcp.list_tools(self.token)
        except MCPClientError as exc:
            return self._save_response(conversation, state,
                "I can't reach the authenticated commerce tools right now. Please try again shortly.",
                status="error", warnings=[exc.code])
        schema_map = tool_schema_by_name(specs)
        tools = to_llm_tools(specs)
        history = load_history(self.db, conversation, self.settings.genie_max_history_messages)
        if is_food_search:
            # A new discovery request must not inherit an older order or preview turn.
            history = [LLMMessage(role="user", content=message)]
        elif resolving_budget_clarification:
            previous_search = next((item.content for item in reversed(history[:-1])
                                    if item.role == "user" and _is_food_discovery_request(item.content)), None)
            if previous_search:
                amount = constraints.budget_amount
                history = [LLMMessage(role="user", content=f"{previous_search} per dish (maximum {amount})")]
        elif resolving_latest_question:
            current_user_index = next((index for index in range(len(history) - 1, -1, -1)
                                       if history[index].role == "user"), None)
            previous_user_index = next((index for index in range((current_user_index or 0) - 1, -1, -1)
                                        if history[index].role == "user"), None)
            if previous_user_index is not None:
                history = history[previous_user_index:]
        system = SYSTEM_PROMPT + "\n\n" + _messages_for_profile(self.user.profile, state)
        usage = LLMUsage()
        actions: list[GenieAction] = []
        tool_results: list[tuple[str, Any]] = []
        tool_count = 0

        for _iteration in range(self.settings.genie_max_iterations):
            try:
                response = await self.provider.complete(system=system, messages=history, tools=tools)
            except LLMProviderError as exc:
                status = "provider_unavailable" if exc.code.startswith("provider") else "error"
                return self._save_response(conversation, state, exc.message, status=status,
                    intent=_intent(actions[-1].tool) if actions else None, actions=actions,
                    recommendations=recommendations_from(tool_results), warnings=constraint_warnings,
                    usage=usage, tool_calls=tool_count)
            if response.fallback_used:
                warning = "Gemini is temporarily unavailable; deterministic fallback was used."
                if warning not in constraint_warnings:
                    constraint_warnings.append(warning)
            usage = _usage_add(usage, response.usage)
            if not response.tool_calls:
                answer = (response.content or "I couldn't form a reliable answer from the available information.").strip()
                return self._save_response(conversation, state, answer, status="completed",
                    intent=_intent(actions[-1].tool) if actions else None, actions=actions,
                    recommendations=recommendations_from(tool_results), warnings=constraint_warnings,
                    usage=usage, tool_calls=tool_count)
            if tool_count + len(response.tool_calls) > self.settings.genie_max_tool_calls:
                return self._save_response(conversation, state,
                    "I reached the safe tool-call limit for this turn. Please narrow the request or try again.",
                    status="blocked", actions=actions, recommendations=recommendations_from(tool_results),
                    warnings=constraint_warnings, usage=usage, tool_calls=tool_count)

            calls = response.tool_calls
            append_message(self.db, conversation, "assistant", response.content or "",
                           metadata={"tool_calls": [_serialized_call(call) for call in calls]})
            history.append(LLMMessage(role="assistant", content=response.content or "", tool_calls=calls))
            for call_index, call in enumerate(calls):
                tool_count += 1
                if call.name == "place_order":
                    action = GenieAction(tool=call.name, status="blocked")
                    actions.append(action)
                    blocked = json_text({"is_error": True,
                                         "message": "Order placement requires a fresh preview and explicit confirmation."})
                    history.append(LLMMessage(role="tool", content=blocked, tool_name=call.name,
                                              tool_call_id=call.id))
                    append_message(self.db, conversation, "tool", blocked, tool_name=call.name,
                                   tool_call_id=call.id, metadata={"is_error": True})
                    self._record_skipped_calls(conversation, history, calls[call_index + 1:])
                    return self._save_response(conversation, state,
                        "I haven't placed an order. Orders require a fresh preview followed by your explicit confirmation.",
                        status="awaiting_user_input", intent="order_preview", actions=actions,
                        recommendations=recommendations_from(tool_results), warnings=constraint_warnings,
                        usage=usage, tool_calls=tool_count)
                if call.name == "cancel_order" and not explicit_cancel_intent(message):
                    actions.append(GenieAction(tool=call.name, status="blocked"))
                    history.append(LLMMessage(role="tool", tool_name=call.name, tool_call_id=call.id,
                                              content=json_text({"error": "Clear cancellation intent is required."})))
                    append_message(self.db, conversation, "tool", history[-1].content,
                                   tool_name=call.name, tool_call_id=call.id,
                                   metadata={"is_error": True})
                    continue
                if call.name not in schema_map:
                    actions.append(GenieAction(tool=call.name[:80] or "unknown", status="blocked"))
                    blocked = json_text({"is_error": True, "message": "Tool is not available."})
                    history.append(LLMMessage(role="tool", content=blocked, tool_name=call.name,
                                              tool_call_id=call.id))
                    append_message(self.db, conversation, "tool", blocked,
                                   tool_name=call.name[:80] or "unknown", tool_call_id=call.id,
                                   metadata={"is_error": True})
                    self._record_skipped_calls(conversation, history, calls[call_index + 1:])
                    return self._save_response(conversation, state,
                        "The model requested a tool that isn't available. I did not run it.", status="blocked",
                        actions=actions, warnings=constraint_warnings, usage=usage, tool_calls=tool_count)
                arguments = dict(call.arguments)
                if call.name in {"track_order", "cancel_order"} and not arguments.get("order_id") \
                        and state.get("last_order_id"):
                    arguments["order_id"] = state["last_order_id"]
                arguments = apply_constraints(call.name, arguments, constraints)
                try:
                    arguments = validate_tool_arguments(schema_map[call.name], arguments)
                except ToolArgumentError:
                    actions.append(GenieAction(tool=call.name, status="invalid_arguments"))
                    payload = {"is_error": True, "message": "Arguments did not match the tool schema."}
                    history.append(LLMMessage(role="tool", tool_name=call.name, tool_call_id=call.id,
                                              content=json_text(payload)))
                    append_message(self.db, conversation, "tool", history[-1].content, tool_name=call.name,
                                   tool_call_id=call.id, metadata=payload)
                    continue
                try:
                    result = await self.mcp.call_tool(self.token, call.name, arguments)
                except MCPClientError as exc:
                    actions.append(GenieAction(tool=call.name, status="unavailable"))
                    payload = {"is_error": True, "code": exc.code,
                               "message": "The commerce tool is temporarily unavailable."}
                    history.append(LLMMessage(role="tool", tool_name=call.name, tool_call_id=call.id,
                                              content=json_text(payload)))
                    append_message(self.db, conversation, "tool", history[-1].content,
                                   tool_name=call.name, tool_call_id=call.id, metadata=payload)
                    continue
                data = _mcp_payload(result)
                if call.name in {"track_order", "cancel_order"} and isinstance(data, dict):
                    data = self._public_order(data)
                actions.append(GenieAction(tool=call.name, status="error" if result.is_error else "success"))
                tool_results.append((call.name, data))
                if call.name == "preview_order" and not result.is_error and isinstance(data, dict) \
                        and data.get("confirmation_id"):
                    state["pending_confirmation"] = {
                        "confirmation_id": data["confirmation_id"], "preview": data,
                        "expires_at": data.get("expires_at"), "approvals": 0,
                        "needs_second_confirmation": bool(data.get("needs_second_confirmation")),
                    }
                    append_message(self.db, conversation, "tool", json_text(model_preview(data)),
                                   tool_name=call.name, tool_call_id=call.id,
                                   metadata={"redacted_confirmation": True})
                    self._record_skipped_calls(conversation, history, calls[call_index + 1:])
                    return self._preview_response(conversation, state, data, actions=actions,
                                                  warnings=constraint_warnings)
                if call.name == "place_order":
                    # This branch is unreachable by design; the gate above refuses model calls.
                    raise RuntimeError("place_order escaped deterministic confirmation gate")
                if call.name in {"track_order", "cancel_order"} and not result.is_error and isinstance(data, dict):
                    state["last_order_id"] = data.get("order_id")
                    state["last_order"] = self._public_order(data)
                content = json_text({"is_error": result.is_error, "result": data,
                                     "error": result.text if result.is_error else None})
                history.append(LLMMessage(role="tool", content=content, tool_name=call.name,
                                          tool_call_id=call.id))
                append_message(self.db, conversation, "tool", content, tool_name=call.name,
                               tool_call_id=call.id, metadata={"is_error": result.is_error})

        return self._save_response(conversation, state,
            "I reached the safe reasoning limit for this turn. Please ask a more specific question.",
            status="blocked", actions=actions, recommendations=recommendations_from(tool_results),
            warnings=constraint_warnings, usage=usage, tool_calls=tool_count)

    def _record_skipped_calls(self, conversation: GenieConversation, history: list[LLMMessage], calls) -> None:
        """Close all function-call records when a batch is stopped by a safety gate."""
        for call in calls:
            content = json_text({"is_error": True, "message": "Not executed because an earlier call was blocked."})
            history.append(LLMMessage(role="tool", content=content, tool_name=call.name,
                                      tool_call_id=call.id))
            append_message(self.db, conversation, "tool", content, tool_name=call.name[:80],
                           tool_call_id=call.id, metadata={"is_error": True, "skipped": True})
