"""The eight MCP tools: typed wrappers around app/services. No business rules here.

The user id is read from the verified token and is never a tool argument."""
import uuid
from functools import wraps
from typing import Annotated

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from app.database import new_session
from app.models import Profile
from app.schemas.auth import Diet
from app.services import carts, catalog, orders
from app.services.errors import CommerceError


class SearchResults(BaseModel):
    restaurants: list[catalog.SearchHit]


MaxPrice = Annotated[int | None, Field(gt=0, description="Highest price per dish, in rupees")]
MinSpice = Annotated[int | None, Field(ge=0, le=5, description="Lowest spice level, 0 to 5")]
MaxSpice = Annotated[int | None, Field(ge=0, le=5, description="Highest spice level, 0 to 5")]
Exclude = Annotated[list[str] | None, Field(
    description="Extra allergens to avoid: dairy, gluten, soy, peanut, tree_nut, egg, shellfish")]


def current_user_id() -> uuid.UUID:
    return uuid.UUID(get_access_token().subject)


def readable_errors(fn):
    """Turn a rule's "no" into a tool error the model can read and act on.
    Anything else is a bug, and the SDK hides its details from the client."""
    @wraps(fn)  # keeps the signature, which the SDK reads to build the schema
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except CommerceError as exc:
            raise ToolError(f"[{exc.code}] {exc.message}") from exc
    return wrapper


def search_restaurants(
    query: Annotated[str | None, Field(description="Part of a dish or restaurant name")] = None,
    cuisine: Annotated[str | None, Field(description=(
        "South Indian, Chinese, Street Food, Healthy, North Indian, Seafood, Biryani or Desserts"))] = None,
    diet: Annotated[Diet | None, Field(description="Narrows the user's diet, never widens it")] = None,
    max_price: MaxPrice = None,
    min_rating: Annotated[float | None, Field(ge=0, le=5)] = None,
    max_eta: Annotated[int | None, Field(gt=0, description="Delivery time limit in minutes")] = None,
    min_spice: MinSpice = None,
    max_spice: MaxSpice = None,
    exclude_allergens: Exclude = None,
    limit: Annotated[int, Field(ge=1, le=20)] = 10,
) -> SearchResults:
    """Search open restaurants in the user's city. Only dishes that fit the user's
    diet and allergies are counted."""
    with new_session() as db:
        profile = db.get(Profile, current_user_id())
        return SearchResults(restaurants=catalog.search_restaurants(
            db, profile, query=query, cuisine=cuisine, diet=diet, max_price=max_price,
            min_rating=min_rating, max_eta=max_eta, min_spice=min_spice, max_spice=max_spice,
            exclude_allergens=exclude_allergens, limit=limit))


def get_menu(
    restaurant_id: Annotated[str, Field(description="For example R001")],
    max_price: MaxPrice = None,
    min_spice: MinSpice = None,
    max_spice: MaxSpice = None,
    exclude_allergens: Exclude = None,
) -> catalog.Menu:
    """A restaurant's menu, without dishes that are unsafe for this user."""
    with new_session() as db:
        profile = db.get(Profile, current_user_id())
        return catalog.get_menu(db, profile, restaurant_id, max_price=max_price, min_spice=min_spice,
                                max_spice=max_spice, exclude_allergens=exclude_allergens)


def add_to_cart(
    dish_id: Annotated[str, Field(description="For example D0001")],
    quantity: Annotated[int, Field(description=(
        "Change in quantity: 1 adds one, -1 removes one. Going to 0 removes the dish"))] = 1,
) -> carts.CartView:
    """Add a dish to the user's cart, or change how many there are."""
    with new_session() as db:
        return carts.add_to_cart(db, current_user_id(), dish_id, quantity)


def view_cart() -> carts.CartView:
    """Show the signed-in user's cart and total (rupees)."""
    with new_session() as db:
        return carts.view_cart(db, current_user_id())


def preview_order() -> orders.Preview:
    """Price the cart and get a confirmation_id (valid 10 minutes). Show the user the
    items, total, address and ETA, and get a clear yes before calling place_order."""
    with new_session() as db:
        return orders.preview_order(db, current_user_id())


def place_order(
    confirmation_id: Annotated[str, Field(description="From preview_order")],
) -> orders.OrderView:
    """Place the previewed order. Call only after the user has explicitly agreed."""
    with new_session() as db:
        return orders.place_order(db, current_user_id(), confirmation_id)


def track_order(order_id: str) -> orders.OrderView:
    """Current status and timeline of one of the user's orders."""
    with new_session() as db:
        return orders.track_order(db, current_user_id(), order_id)


def cancel_order(order_id: str) -> orders.OrderView:
    """Cancel an order. Possible only while it is PLACED or ACCEPTED."""
    with new_session() as db:
        return orders.cancel_order(db, current_user_id(), order_id)


# Hints a client can use to decide when to ask the user before calling a tool
READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
CHANGE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
IMPORTANT = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

TOOLS = [
    (search_restaurants, READ), (get_menu, READ), (add_to_cart, CHANGE), (view_cart, READ),
    (preview_order, CHANGE), (place_order, IMPORTANT), (track_order, READ), (cancel_order, IMPORTANT),
]


def register_tools(mcp) -> None:
    for fn, annotations in TOOLS:
        mcp.add_tool(readable_errors(fn), annotations=annotations)
