"""HTTP routes only. All rules live in app/services."""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.database import get_db
from app.models import User
from app.schemas.auth import Diet
from app.services import carts, catalog, orders

router = APIRouter(prefix="/api")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AddItem(Strict):
    dish_id: str
    quantity: int = 1


class SetQuantity(Strict):
    quantity: int


class PlaceOrder(Strict):
    confirmation_id: str


@router.get("/restaurants", response_model=list[catalog.SearchHit])
def search(
    query: str | None = None, cuisine: str | None = None, diet: Diet | None = None,
    max_price: int | None = Query(None, gt=0), min_rating: float | None = Query(None, ge=0, le=5),
    max_eta: int | None = Query(None, gt=0), min_spice: int | None = Query(None, ge=0, le=5),
    max_spice: int | None = Query(None, ge=0, le=5), exclude_allergens: list[str] | None = Query(None),
    limit: int = Query(10, ge=1, le=20),
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    return catalog.search_restaurants(
        db, user.profile, query=query, cuisine=cuisine, diet=diet, max_price=max_price,
        min_rating=min_rating, max_eta=max_eta, min_spice=min_spice, max_spice=max_spice,
        exclude_allergens=exclude_allergens, limit=limit)


@router.get("/restaurants/{restaurant_id}/menu", response_model=catalog.Menu)
def menu(
    restaurant_id: str, max_price: int | None = Query(None, gt=0),
    min_spice: int | None = Query(None, ge=0, le=5), max_spice: int | None = Query(None, ge=0, le=5),
    exclude_allergens: list[str] | None = Query(None),
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    return catalog.get_menu(db, user.profile, restaurant_id, max_price=max_price, min_spice=min_spice,
                            max_spice=max_spice, exclude_allergens=exclude_allergens)


@router.get("/cart", response_model=carts.CartView)
def read_cart(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return carts.view_cart(db, user.id)


@router.post("/cart/items", response_model=carts.CartView)
def add_item(body: AddItem, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return carts.add_to_cart(db, user.id, body.dish_id, body.quantity)


@router.put("/cart/items/{dish_id}", response_model=carts.CartView)
def set_item(dish_id: str, body: SetQuantity, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    return carts.set_quantity(db, user.id, dish_id, body.quantity)


@router.delete("/cart/items/{dish_id}", response_model=carts.CartView)
def remove_item(dish_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return carts.set_quantity(db, user.id, dish_id, 0)


@router.post("/orders/preview", response_model=orders.Preview)
def preview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return orders.preview_order(db, user.id)


@router.post("/orders", response_model=orders.OrderView, status_code=201)
def place(body: PlaceOrder, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return orders.place_order(db, user.id, body.confirmation_id)


@router.get("/orders/{order_id}", response_model=orders.OrderView)
def track(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return orders.track_order(db, user.id, order_id)


@router.post("/orders/{order_id}/cancel", response_model=orders.OrderView)
def cancel(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return orders.cancel_order(db, user.id, order_id)
