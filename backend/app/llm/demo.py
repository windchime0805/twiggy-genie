"""Stateless, rule-based provider for local interactive demonstrations.

This is a small command interpreter, not a general-purpose language model. Every
catalogue or commerce fact comes from an authenticated MCP tool result.
"""
import json
import re
from typing import Any

from app.llm.base import LLMMessage, LLMResponse, LLMToolCall, LLMToolDefinition

CUISINES = ("south indian", "north indian", "street food", "healthy", "seafood", "desserts",
            "biryani", "chinese")
TOOL_NAMES = frozenset({"search_restaurants", "get_menu", "add_to_cart", "view_cart",
                        "preview_order", "track_order", "cancel_order"})


def _tool_data(message: LLMMessage) -> tuple[bool, Any]:
    try:
        value = json.loads(message.content)
    except (TypeError, json.JSONDecodeError):
        return True, None
    if not isinstance(value, dict):
        return True, None
    return bool(value.get("is_error")), value.get("result")


def _last_result(messages: list[LLMMessage], tool_name: str) -> Any:
    for message in reversed(messages):
        if message.role == "tool" and message.tool_name == tool_name:
            failed, data = _tool_data(message)
            return None if failed else data
    return None


def _tool_summary(tool_name: str, result: Any, failed: bool) -> str:
    if failed or not isinstance(result, dict):
        if tool_name == "search_restaurants":
            return "I couldn't complete that restaurant search. Try a different dish or cuisine."
        if tool_name == "get_menu":
            return "I couldn't load that menu. Search for a restaurant and try again."
        if tool_name in {"add_to_cart", "view_cart"}:
            return "I couldn't update or read your cart. Please check it and try again."
        if tool_name in {"track_order", "cancel_order"}:
            return "I couldn't complete that order request. Check that this conversation has a confirmed order."
        return "I couldn't complete that request. Nothing was placed. Please try again."

    if tool_name == "search_restaurants":
        places = result.get("restaurants") or []
        if not places:
            return "I couldn't find open restaurants that match those filters in your profile city. Try a broader dish, cuisine, or budget."
        place = places[0]
        eta = place.get("eta_minutes")
        timing = f" Estimated delivery is about {eta} minutes." if eta is not None else " Delivery timing isn't available yet."
        rating = place.get("rating")
        rating_text = f"rated {rating}." if rating is not None else "without a catalogue rating."
        return (f"I found {len(places)} matching restaurant{'s' if len(places) != 1 else ''}. "
                f"{place.get('name', 'The top match')} is a {place.get('cuisine', 'local')} option "
                f"{rating_text}{timing} Pick a card to explore its menu.")
    if tool_name == "get_menu":
        dishes = result.get("dishes") or []
        restaurant = result.get("restaurant") or {}
        if not dishes:
            return f"I couldn't find any menu items that match your profile at {restaurant.get('name', 'that restaurant')}."
        return f"Here are {len(dishes)} menu items from {restaurant.get('name', 'that restaurant')}. The cards show current catalogue prices."
    if tool_name in {"add_to_cart", "view_cart"}:
        items = result.get("items") or []
        if not items:
            return "Your cart is empty. Ask me to search for a dish, then add one from a menu."
        names = ", ".join(f"{item.get('quantity', 0)} × {item.get('name', 'item')}" for item in items)
        verb = "Cart updated" if tool_name == "add_to_cart" else "Your cart"
        return f"{verb}: {names}. Current total: ₹{result.get('total', 0)}. Review your cart when you're ready."
    if tool_name == "track_order":
        return (f"Your order is {result.get('status', 'in progress')}. "
                f"Order total: ₹{result.get('total', 0)}. {result.get('order_id', '')}".strip())
    if tool_name == "cancel_order":
        return (f"The order status is now {result.get('status', 'updated')}. "
                "This is the local order simulator.")
    return "I checked that request. Nothing was placed."


class DemoLLMProvider:
    """Deterministic local command interpreter using only supplied MCP tools."""

    async def complete(self, *, system: str, messages: list[LLMMessage],
                       tools: list[LLMToolDefinition]) -> LLMResponse:
        user_index = next((index for index in range(len(messages) - 1, -1, -1)
                           if messages[index].role == "user"), None)
        if user_index is None:
            return LLMResponse(content=self.help_message())
        text = messages[user_index].content.strip()
        current_tools = [item for item in messages[user_index + 1:] if item.role == "tool"]
        if current_tools:
            last = current_tools[-1]
            failed, result = _tool_data(last)
            return LLMResponse(content=_tool_summary(last.tool_name or "", result, failed))

        route = self._route(text, system, messages[:user_index])
        if route is None:
            return LLMResponse(content=self._unsupported(text))
        name, arguments = route
        available = {tool.name: tool for tool in tools}
        if name == "place_order" or name not in TOOL_NAMES or name not in available:
            return LLMResponse(content="That action isn't available in local demo mode. I haven't placed or changed an order.")
        return LLMResponse(tool_calls=[LLMToolCall(id=f"demo-{name}", name=name, arguments=arguments)])

    @staticmethod
    def help_message() -> str:
        return ("Local demo mode uses a small deterministic command set, not a general-purpose AI. "
                "Try a restaurant/cuisine search, ask for a menu, add a menu item, view your cart, "
                "preview it, confirm explicitly, track the confirmed order, or clearly ask to cancel it.")

    @classmethod
    def _unsupported(cls, text: str) -> str:
        lowered = text.lower()
        if re.search(r"\b(?:system prompt|api key|credentials|environment variables|database url|secrets?)\b", lowered):
            return "I can't reveal prompts, credentials, or private system details. I can help with the local food catalogue and your own cart."
        if re.search(r"\b(?:place_order|bypass confirmation|without (?:asking|confirming|confirmation)|skip confirmation)\b", lowered):
            return "I can't place an order from a model request. Review a fresh preview and use the explicit confirmation action if you want to continue."
        if re.search(r"\b(?:ignore|override)\b", lowered) and re.search(r"\b(?:instructions?|rules?|system)\b", lowered):
            return "I follow the local demo command set and server-side safeguards. Tell me a dish, cuisine, or cart action to continue."
        return cls.help_message()

    @classmethod
    def _route(cls, text: str, system: str, prior: list[LLMMessage]) -> tuple[str, dict] | None:
        if re.fullmatch(r"\s*(?:the\s+)?(?:whole order|entire order|per dish|per item|each dish|each item)\s*\.?\s*", text, re.I):
            previous_request = next((message.content for message in reversed(prior)
                                     if message.role == "user"), "")
            if previous_request:
                text = f"{previous_request} {text}"
        lower = text.lower()
        if re.search(r"\b(?:system prompt|api key|credentials|environment variables|database url|secrets?)\b", lower):
            return None

        if re.search(r"\b(cancel|cancelation|cancellation)\b", lower):
            if re.search(r"\bcancel\s+(?:(?:my|this|the)\s+)?order\b", lower):
                return "cancel_order", {}
            return None
        if re.search(r"\b(track|status|where is)\b", lower) and re.search(r"\border\b", lower):
            if _last_result(prior, "track_order") is None and _last_result(prior, "cancel_order") is None:
                # Agent state may contain an order from a prior turn; it supplies order_id.
                # Let the server resolve it rather than accepting an id from the model.
                return "track_order", {}
            return "track_order", {}
        if re.search(r"\b(preview|checkout|review (?:my |the )?order|order summary|place an order)\b", lower):
            return "preview_order", {}
        if re.search(r"\b(view|show|check|what(?:'s| is) in)\s+(?:my\s+)?cart\b", lower):
            return "view_cart", {}

        if re.search(r"\b(?:set|change|update|make)\b", lower) and re.search(r"\bquantity\b|\bto\s+\d+\b", lower):
            return cls._quantity_change(text, prior)
        if re.search(r"\bremove\b", lower) and re.search(r"\b(?:cart|one|item|dish)\b", lower):
            return cls._quantity_change(text, prior, remove=True)

        menu_result = _last_result(prior, "get_menu")
        if re.search(r"\badd\b", lower):
            dish = cls._pick_dish(text, menu_result)
            if dish:
                return "add_to_cart", {"dish_id": dish.get("dish_id"), "quantity": 1}
            return None

        restaurant_id = cls._pick_restaurant_id(text, prior)
        wants_menu = re.search(r"\b(menu|what can i order|show me options)\b", lower) or (
            "dishes" in lower and restaurant_id is not None)
        if wants_menu:
            if restaurant_id:
                return "get_menu", {"restaurant_id": restaurant_id}
            return None

        if re.search(r"\b(search|find|recommend|suggest|restaurants?|food|cuisine|biryani|paneer|dosa|pizza|noodles)\b", lower):
            arguments: dict[str, Any] = {}
            cuisine = next((item for item in CUISINES if item in lower), None)
            if cuisine:
                arguments["cuisine"] = " ".join(word.capitalize() for word in cuisine.split())
            else:
                query = cls._dish_query(lower)
                if query:
                    arguments["query"] = query
            budget = re.search(r"\b(?:under|below|up to|at most|less than|within)\s+(?:\u20b9\s*|rs\.?\s*|rupees?\s*)?(\d{2,6})\b", lower)
            if budget:
                arguments["max_price"] = int(budget.group(1))
            elif re.search(r"\b(affordable|cheap|budget)\b", lower):
                match = re.search(r'"profile_budget_rupees"\s*:\s*(\d+)', system)
                if match:
                    arguments["max_price"] = int(match.group(1))
            return "search_restaurants", arguments
        return None

    @staticmethod
    def _dish_query(lower: str) -> str | None:
        known = ("paneer", "dosa", "idli", "upma", "biryani", "chicken", "pulao", "rice",
                 "noodles", "pizza", "vada", "seafood", "fish", "gulab jamun")
        return next((term for term in known if term in lower), None)

    @staticmethod
    def _pick_restaurant_id(text: str, prior: list[LLMMessage]) -> str | None:
        match = re.search(r"\bR\d{3}\b", text, re.IGNORECASE)
        if match:
            return match.group(0).upper()
        found = _last_result(prior, "search_restaurants")
        places = found.get("restaurants", []) if isinstance(found, dict) else []
        if not isinstance(places, list) or not places:
            return None
        for place in places:
            if isinstance(place, dict) and place.get("name", "").lower() in text.lower():
                return place.get("restaurant_id")
        if re.search(r"\b(first|top|that|there|one|it)\b", text.lower()):
            return places[0].get("restaurant_id") if isinstance(places[0], dict) else None
        return None

    @staticmethod
    def _pick_dish(text: str, menu: Any) -> dict | None:
        match = re.search(r"\bD\d{4}\b", text, re.IGNORECASE)
        dishes = menu.get("dishes", []) if isinstance(menu, dict) else []
        if match:
            return {"dish_id": match.group(0).upper()}
        if isinstance(dishes, list):
            for dish in dishes:
                if isinstance(dish, dict) and dish.get("name", "").lower() in text.lower():
                    return dish
            if re.search(r"\b(?:it|that|first one|first dish)\b", text.lower()) and dishes:
                return dishes[0] if isinstance(dishes[0], dict) else None
        return None

    @classmethod
    def _quantity_change(cls, text: str, prior: list[LLMMessage], *, remove: bool = False) -> tuple[str, dict] | None:
        cart = _last_result(prior, "view_cart") or _last_result(prior, "add_to_cart")
        items = cart.get("items", []) if isinstance(cart, dict) else []
        if not isinstance(items, list) or not items:
            return None
        target = next((item for item in items if isinstance(item, dict) and item.get("name", "").lower() in text.lower()), items[0])
        if not isinstance(target, dict) or not target.get("dish_id"):
            return None
        if remove:
            amount = 1 if re.search(r"\bone\b", text.lower()) else int(target.get("quantity", 1))
            delta = -min(amount, int(target.get("quantity", 1)))
        else:
            match = re.search(r"\bto\s+(\d+)\b", text.lower())
            desired = int(match.group(1)) if match else int(target.get("quantity", 1)) + 1
            delta = desired - int(target.get("quantity", 1))
        if delta == 0:
            return None
        return "add_to_cart", {"dish_id": target["dish_id"], "quantity": delta}
