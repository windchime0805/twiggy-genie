"""Preview, placement, the order simulator, tracking and cancellation."""
import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import CartItem, Confirmation, Order, OrderItem, Profile, Restaurant
from app.services import carts, guardrails
from app.services.errors import CommerceError
from app.services.eta import eta_minutes, user_location

CONFIRMATION_TTL = timedelta(minutes=10)
STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
CANCELLABLE = {"PLACED", "ACCEPTED"}


class Preview(BaseModel):
    confirmation_id: str
    expires_at: datetime
    restaurant_id: str
    restaurant_name: str
    items: list[carts.CartLine]
    total: int
    eta_minutes: int
    address: str
    over_budget: bool
    needs_second_confirmation: bool
    warnings: list[str]


class Stage(BaseModel):
    status: str
    at: datetime


class OrderView(BaseModel):
    order_id: str
    status: str
    restaurant_id: str
    items: list[carts.CartLine]
    total: int
    eta_minutes: int
    address: str
    placed_at: datetime
    cancelled_at: datetime | None
    can_cancel: bool
    timeline: list[Stage]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def status_at(placed_at: datetime, cancelled_at: datetime | None, now: datetime) -> str:
    """The whole simulator: status depends only on time, so no background job."""
    if cancelled_at:
        return "CANCELLED"
    step = int((now - placed_at).total_seconds() // get_settings().order_step_seconds)
    return STAGES[max(0, min(step, len(STAGES) - 1))]


def _checked_cart(db: Session, cart, user_id: uuid.UUID):
    """Load the cart and apply every rule to it. Used by preview and by placement."""
    rows = carts.cart_rows(db, cart)
    if not rows:
        raise CommerceError("empty_cart", "Your cart is empty")
    profile = db.get(Profile, user_id, populate_existing=True)
    restaurant = db.get(Restaurant, cart.restaurant_id, populate_existing=True,
                        with_for_update={"read": True})
    for _, dish in rows:
        if dish.restaurant_id != restaurant.id:
            raise CommerceError("different_restaurant", "Cart mixes restaurants")
        guardrails.check_orderable(dish, restaurant, profile)
    total = sum(dish.price * item.quantity for item, dish in rows)
    return rows, profile, restaurant, total


def _cart_hash(rows, profile: Profile, restaurant: Restaurant, total: int) -> str:
    """Fingerprint of everything the user was shown and agreed to."""
    shown = [restaurant.id, [[d.id, i.quantity, d.price] for i, d in rows], total,
             profile.address, profile.city, profile.lat, profile.lng]
    return hashlib.sha256(json.dumps(shown).encode()).hexdigest()


def _new_confirmation(db: Session, cart, cart_hash: str, total: int, now: datetime,
                      acknowledged: bool = False) -> Confirmation:
    confirmation = Confirmation(
        id=secrets.token_urlsafe(24), user_id=cart.user_id, cart_id=cart.id, cart_version=cart.version,
        cart_hash=cart_hash, total=total, high_value_acknowledged=acknowledged,
        expires_at=now + CONFIRMATION_TTL)
    db.add(confirmation)
    return confirmation


def preview_order(db: Session, user_id: uuid.UUID) -> Preview:
    now = utcnow()
    cart = carts.lock_cart(db, user_id)
    rows, profile, restaurant, total = _checked_cart(db, cart, user_id)
    confirmation = _new_confirmation(db, cart, _cart_hash(rows, profile, restaurant, total), total, now)
    over_budget = total > profile.budget
    high_value = total > guardrails.HIGH_VALUE_LIMIT
    warnings = []
    if over_budget:
        warnings.append(f"Total ₹{total} is above your budget of ₹{profile.budget}")
    if high_value:
        warnings.append(f"Total is above ₹{guardrails.HIGH_VALUE_LIMIT}: you will be asked to confirm twice")
    result = Preview(
        confirmation_id=confirmation.id, expires_at=confirmation.expires_at,
        restaurant_id=restaurant.id, restaurant_name=restaurant.name, items=carts.to_lines(rows),
        total=total, address=profile.address,
        eta_minutes=eta_minutes(max(d.prep_minutes for _, d in rows), user_location(db, profile), restaurant),
        over_budget=over_budget, needs_second_confirmation=high_value, warnings=warnings)
    db.commit()
    return result


def place_order(db: Session, user_id: uuid.UUID, confirmation_id: str) -> OrderView:
    """One transaction. The cart lock makes simultaneous calls wait their turn."""
    now = utcnow()
    cart = carts.lock_cart(db, user_id)
    confirmation = db.get(Confirmation, confirmation_id, populate_existing=True)
    # Someone else's id looks exactly like a made-up one
    if confirmation is None or confirmation.user_id != user_id:
        raise CommerceError("invalid_confirmation", "Unknown confirmation id. Call preview_order.", 404)
    if confirmation.consumed_at:
        raise CommerceError("confirmation_used", "This confirmation was already used. Call preview_order.")
    if confirmation.expires_at <= now:
        raise CommerceError("confirmation_expired", "Confirmation expired. Call preview_order again.")
    if confirmation.cart_version != cart.version:
        raise CommerceError("cart_changed", "The cart changed after preview. Call preview_order again.")

    rows, profile, restaurant, total = _checked_cart(db, cart, user_id)
    cart_hash = _cart_hash(rows, profile, restaurant, total)
    if cart_hash != confirmation.cart_hash:
        raise CommerceError("cart_changed", "Prices or address changed. Call preview_order again.")

    confirmation.consumed_at = now
    if total > guardrails.HIGH_VALUE_LIMIT and not confirmation.high_value_acknowledged:
        second = _new_confirmation(db, cart, cart_hash, total, now, acknowledged=True)
        db.commit()
        raise CommerceError(
            "second_confirmation_required",
            f"Total ₹{total} is above ₹{guardrails.HIGH_VALUE_LIMIT}. Ask the user to confirm again, "
            f"then call place_order with confirmation_id {second.id}. No order was placed.",
            confirmation_id=second.id)

    order = Order(
        id=uuid.uuid4(), user_id=user_id, restaurant_id=restaurant.id, confirmation_id=confirmation.id,
        total=total, address=profile.address, placed_at=now,
        eta_minutes=eta_minutes(max(d.prep_minutes for _, d in rows), user_location(db, profile), restaurant))
    db.add(order)
    db.flush()
    db.add_all([OrderItem(order_id=order.id, dish_id=d.id, name=d.name, unit_price=d.price,
                          quantity=i.quantity) for i, d in rows])
    db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.version += 1
    db.commit()
    return _view(db, order, now)


def _view(db: Session, order: Order, now: datetime) -> OrderView:
    items = db.scalars(select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.dish_id)).all()
    status = status_at(order.placed_at, order.cancelled_at, now)
    step = timedelta(seconds=get_settings().order_step_seconds)
    reached = [Stage(status=s, at=order.placed_at + step * n) for n, s in enumerate(STAGES)
               if order.placed_at + step * n <= (order.cancelled_at or now)]
    if order.cancelled_at:
        reached.append(Stage(status="CANCELLED", at=order.cancelled_at))
    return OrderView(
        order_id=str(order.id), status=status, restaurant_id=order.restaurant_id,
        items=[carts.CartLine(dish_id=i.dish_id, name=i.name, unit_price=i.unit_price, quantity=i.quantity)
               for i in items],
        total=order.total, eta_minutes=order.eta_minutes, address=order.address, placed_at=order.placed_at,
        cancelled_at=order.cancelled_at, can_cancel=status in CANCELLABLE, timeline=reached)


def _own_order(db: Session, user_id: uuid.UUID, order_id: str, lock: bool = False) -> Order:
    try:
        stmt = select(Order).where(Order.id == uuid.UUID(order_id), Order.user_id == user_id)
    except ValueError:
        stmt = None
    if stmt is not None and lock:
        stmt = stmt.with_for_update()
    order = db.scalar(stmt.execution_options(populate_existing=True)) if stmt is not None else None
    if order is None:
        raise CommerceError("not_found", "No such order", 404)
    return order


def track_order(db: Session, user_id: uuid.UUID, order_id: str) -> OrderView:
    return _view(db, _own_order(db, user_id, order_id), utcnow())


def cancel_order(db: Session, user_id: uuid.UUID, order_id: str) -> OrderView:
    order = _own_order(db, user_id, order_id, lock=True)
    now = utcnow()
    status = status_at(order.placed_at, order.cancelled_at, now)
    if status not in CANCELLABLE:
        raise CommerceError("cannot_cancel", f"An order in status {status} cannot be cancelled")
    order.cancelled_at = now
    db.commit()
    return _view(db, order, now)
