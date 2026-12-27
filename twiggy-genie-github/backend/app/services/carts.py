"""Cart reading and changes. Every function takes the user id from a verified token."""
import uuid

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Cart, CartItem, Dish, Profile, Restaurant
from app.services import guardrails
from app.services.errors import CommerceError

MAX_QUANTITY = 50


class CartLine(BaseModel):
    dish_id: str
    name: str
    unit_price: int
    quantity: int


class CartView(BaseModel):
    restaurant_id: str | None
    items: list[CartLine]
    total: int
    warnings: list[str] = []


def lock_cart(db: Session, user_id: uuid.UUID) -> Cart:
    """Create the cart if needed and lock its row until commit. All changes and
    order placement take this lock first, so one user's requests run one at a time."""
    db.execute(insert(Cart).values(id=uuid.uuid4(), user_id=user_id, version=0)
               .on_conflict_do_nothing(index_elements=["user_id"]))
    return db.scalars(select(Cart).where(Cart.user_id == user_id).with_for_update()
                      .execution_options(populate_existing=True)).one()


def cart_rows(db: Session, cart: Cart) -> list[tuple[CartItem, Dish]]:
    return db.execute(
        select(CartItem, Dish).join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.cart_id == cart.id).order_by(Dish.id)
        .execution_options(populate_existing=True)
    ).all()


def to_lines(rows) -> list[CartLine]:
    return [CartLine(dish_id=d.id, name=d.name, unit_price=d.price, quantity=i.quantity) for i, d in rows]


def view_cart(db: Session, user_id: uuid.UUID) -> CartView:
    cart = db.scalar(select(Cart).where(Cart.user_id == user_id))
    if cart is None:
        return CartView(restaurant_id=None, items=[], total=0)
    rows = cart_rows(db, cart)
    lines = to_lines(rows)
    warnings = []
    if rows:
        profile = db.get(Profile, user_id)
        problem = guardrails.restaurant_reason(db.get(Restaurant, cart.restaurant_id), profile)
        if problem:
            warnings.append(problem[1])
        warnings += [r for _, d in rows if (r := guardrails.unsafe_reason(d, profile))]
    return CartView(restaurant_id=cart.restaurant_id, items=lines, warnings=warnings,
                    total=sum(line.unit_price * line.quantity for line in lines))


def _write(db: Session, cart: Cart, dish: Dish, quantity: int) -> None:
    """Set one line to an exact quantity (0 removes it). Safety is checked only when
    the quantity goes up, so a user can always remove things."""
    item = db.get(CartItem, (cart.id, dish.id))
    current = item.quantity if item else 0
    if quantity == current:
        return
    if quantity > MAX_QUANTITY:
        raise CommerceError("quantity_limit", f"At most {MAX_QUANTITY} of one dish", 422)
    if quantity > current:
        restaurant = db.get(Restaurant, dish.restaurant_id)
        guardrails.check_orderable(dish, restaurant, db.get(Profile, cart.user_id))
        if cart.restaurant_id not in (None, dish.restaurant_id):
            raise CommerceError("different_restaurant",
                                "Your cart has items from another restaurant. Remove them first.")
        cart.restaurant_id = dish.restaurant_id

    if quantity == 0:
        db.delete(item)
    elif item:
        item.quantity = quantity
    else:
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity))
    db.flush()
    if db.scalar(select(CartItem.dish_id).where(CartItem.cart_id == cart.id).limit(1)) is None:
        cart.restaurant_id = None
    cart.version += 1  # older confirmations no longer match


def _change(db: Session, user_id: uuid.UUID, dish_id: str, new_quantity) -> CartView:
    cart = lock_cart(db, user_id)
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise CommerceError("not_found", "No such dish", 404)
    item = db.get(CartItem, (cart.id, dish_id))
    _write(db, cart, dish, new_quantity(item.quantity if item else 0))
    db.commit()
    return view_cart(db, user_id)


def add_to_cart(db: Session, user_id: uuid.UUID, dish_id: str, quantity: int = 1) -> CartView:
    """Signed change: 1 adds one, -1 takes one away."""
    if quantity == 0:
        raise CommerceError("invalid_quantity", "quantity must not be 0", 422)
    return _change(db, user_id, dish_id, lambda current: max(current + quantity, 0))


def set_quantity(db: Session, user_id: uuid.UUID, dish_id: str, quantity: int) -> CartView:
    if quantity < 0:
        raise CommerceError("invalid_quantity", "quantity must not be negative", 422)
    return _change(db, user_id, dish_id, lambda _: quantity)
