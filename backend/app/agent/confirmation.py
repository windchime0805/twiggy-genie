"""Deterministic order approval decisions. LLM output is never treated as approval."""
import re
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


class ConfirmationDecision(StrEnum):
    CONFIRM = "confirm"
    DECLINE = "decline"
    AMBIGUOUS = "ambiguous"


CONFIRM_PATTERNS = (
    r"^(?:yes|yes please|yes\s*,?\s*(?:please\s+)?(?:place|confirm|submit)\s+(?:it|the order)|"
    r"confirm\s+(?:the\s+)?order|place\s+(?:it|the order)|yes\s*,?\s*go ahead|"
    r"go ahead and place(?:\s+(?:it|the order))?)$",
)
DECLINE_PATTERNS = (
    r"\bno\b", r"\bnot yet\b", r"\bnot now\b", r"\bmaybe later\b",
    r"\bdon't place\b", r"\bdo not place\b", r"\bcancel that\b", r"\bhold off\b",
)


def classify_confirmation(message: str) -> ConfirmationDecision:
    text = re.sub(r"\s+", " ", message.strip().lower())
    text = re.sub(r"[.!]+$", "", text)
    if any(re.search(pattern, text) for pattern in DECLINE_PATTERNS):
        return ConfirmationDecision.DECLINE
    if any(re.search(pattern, text) for pattern in CONFIRM_PATTERNS):
        return ConfirmationDecision.CONFIRM
    return ConfirmationDecision.AMBIGUOUS


def explicit_cancel_intent(message: str) -> bool:
    text = message.strip().lower()
    return bool(re.search(r"\bcancel\s+(?:my\s+|this\s+|the\s+)?order\b", text)) and not bool(
        re.search(r"\b(don't|do not|not)\s+cancel\b", text))


def is_expired(value: Any, *, now: datetime | None = None) -> bool:
    if not value:
        return True
    try:
        expires = datetime.fromisoformat(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return True
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires <= (now or datetime.now(timezone.utc))


def cart_matches_preview(preview: dict, cart: dict) -> bool:
    def lines(value):
        return sorted((str(x.get("dish_id")), int(x.get("quantity", 0)), int(x.get("unit_price", 0)))
                      for x in value or [])
    return (preview.get("restaurant_id") == cart.get("restaurant_id")
            and lines(preview.get("items")) == lines(cart.get("items"))
            and int(preview.get("total", -1)) == int(cart.get("total", -2)))


def public_preview(preview: dict) -> dict:
    """Remove the backend-only approval token from the authenticated user's preview."""
    return {key: value for key, value in preview.items() if key != "confirmation_id"}


def model_preview(preview: dict) -> dict:
    """Remove both approval token and delivery address before provider/history use."""
    return {key: value for key, value in preview.items() if key not in {"confirmation_id", "address"}}
