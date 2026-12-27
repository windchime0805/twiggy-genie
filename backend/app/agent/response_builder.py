"""Small deterministic response helpers; order/preview facts are copied from MCP."""
from typing import Any


def preview_message(preview: dict[str, Any], *, second_confirmation: bool = False,
                    requested_total_budget: int | None = None) -> str:
    items = preview.get("items") or []
    lines = [f"• {item.get('quantity', 0)} × {item.get('name', 'item')} — ₹{item.get('unit_price', 0)} each"
             for item in items]
    total = preview.get("total", 0)
    eta = preview.get("eta_minutes")
    message = [f"Order preview from {preview.get('restaurant_name', 'the selected restaurant')}:", *lines,
               f"Total: ₹{total}"]
    if eta is not None:
        message.append(f"Estimated delivery: {eta} minutes")
    if preview.get("over_budget"):
        message.append("This total is over your profile budget.")
    if requested_total_budget is not None and total > requested_total_budget:
        message.append(f"This is over your requested total budget of ₹{requested_total_budget}.")
    message.extend(preview.get("warnings") or [])
    if second_confirmation:
        message.append("This total requires a second confirmation. Reply ‘yes, place it’ to complete the order.")
    else:
        message.append("I have not placed this order. Reply ‘yes, place it’ to confirm, or ‘not yet’ to stop.")
    return "\n".join(message)


def order_message(order: dict[str, Any]) -> str:
    return (f"Order placed: {order.get('order_id')} from {order.get('restaurant_id')}. "
            f"Total ₹{order.get('total')}; current status {order.get('status')}. "
            "This is the application's simulated order lifecycle.")


def recommendations_from(results: list[tuple[str, Any]]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for name, data in results:
        if name == "search_restaurants" and isinstance(data, dict):
            found.extend(item for item in data.get("restaurants", []) if isinstance(item, dict))
        elif name == "get_menu" and isinstance(data, dict):
            found.extend(item for item in data.get("dishes", []) if isinstance(item, dict))
    return found
