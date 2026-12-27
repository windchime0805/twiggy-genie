"""Restaurant search and menus. Restaurant.description is never read into any output."""
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Dish, Profile, Restaurant
from app.schemas.auth import ProfileData
from app.services import guardrails
from app.services.errors import CommerceError
from app.services.eta import eta_minutes, user_location


class DishOut(BaseModel):
    dish_id: str
    name: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    rating: float
    prep_minutes: int


class RestaurantOut(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    eta_minutes: int | None  # null when it cannot deliver to the user


class SearchHit(RestaurantOut):
    matching_dishes: int
    top_dishes: list[DishOut]


class Menu(BaseModel):
    restaurant: RestaurantOut
    dishes: list[DishOut]
    hidden_unsafe_dishes: int


def dish_out(d: Dish) -> DishOut:
    return DishOut(dish_id=d.id, name=d.name, price=d.price, veg_type=d.veg_type,
                   jain_friendly=d.jain_friendly, spice_level=d.spice_level,
                   allergens=d.allergens, rating=d.rating, prep_minutes=d.prep_minutes)


def restaurant_fields(r: Restaurant, eta: int | None) -> dict:
    return dict(restaurant_id=r.id, name=r.name, city=r.city, cuisine=r.cuisine, rating=r.rating,
                price_band=r.price_band, is_open=r.is_open, eta_minutes=eta)


def _excluded(values: list[str] | None) -> set[str]:
    """Allergens named in this request. They can only add to the profile's."""
    try:
        return set(ProfileData.known_allergens(values or []))
    except ValueError as exc:
        raise CommerceError("unknown_allergen", str(exc), 422)


def _matches(d: Dish, profile: Profile, diet, excluded, max_price, min_spice, max_spice) -> bool:
    return (guardrails.unsafe_reason(d, profile) is None
            and (diet is None or guardrails.diet_allows(diet, d))
            and not excluded & set(d.allergens)
            and (max_price is None or d.price <= max_price)
            and (min_spice is None or d.spice_level >= min_spice)
            and (max_spice is None or d.spice_level <= max_spice))


def search_restaurants(
    db: Session, profile: Profile, *, query: str | None = None, cuisine: str | None = None,
    diet: str | None = None, max_price: int | None = None, min_rating: float | None = None,
    max_eta: int | None = None, min_spice: int | None = None, max_spice: int | None = None,
    exclude_allergens: list[str] | None = None, limit: int = 10,
) -> list[SearchHit]:
    """Open restaurants in the user's city that have at least one suitable dish."""
    excluded = _excluded(exclude_allergens)
    stmt = (select(Restaurant, Dish).join(Dish, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.city == profile.city, Restaurant.is_open.is_(True)))
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(cuisine.strip()))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)

    location = user_location(db, profile)
    needle = (query or "").strip().lower()
    found: dict[str, tuple[Restaurant, list[tuple[Dish, int]]]] = {}
    for restaurant, dish in db.execute(stmt).all():
        if needle and needle not in dish.name.lower() and needle not in restaurant.name.lower():
            continue
        if not _matches(dish, profile, diet, excluded, max_price, min_spice, max_spice):
            continue
        eta = eta_minutes(dish.prep_minutes, location, restaurant)
        if max_eta is not None and eta > max_eta:
            continue
        found.setdefault(restaurant.id, (restaurant, []))[1].append((dish, eta))

    hits = []
    for restaurant, dishes in found.values():
        best = sorted(dishes, key=lambda x: (-x[0].rating, x[0].price, x[0].id))[:3]
        hits.append(SearchHit(**restaurant_fields(restaurant, min(eta for _, eta in dishes)),
                              matching_dishes=len(dishes), top_dishes=[dish_out(d) for d, _ in best]))
    hits.sort(key=lambda h: (-h.rating, h.eta_minutes, h.restaurant_id))
    return hits[:limit]


def get_menu(
    db: Session, profile: Profile, restaurant_id: str, *, max_price: int | None = None,
    min_spice: int | None = None, max_spice: int | None = None,
    exclude_allergens: list[str] | None = None,
) -> Menu:
    """Any restaurant's menu, with dishes unsafe for this user removed."""
    excluded = _excluded(exclude_allergens)
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise CommerceError("not_found", "No such restaurant", 404)
    dishes = db.scalars(select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.id)).all()
    safe = [d for d in dishes if guardrails.unsafe_reason(d, profile) is None]
    shown = [d for d in safe if _matches(d, profile, None, excluded, max_price, min_spice, max_spice)]
    eta = None
    if shown and guardrails.restaurant_reason(restaurant, profile) is None:
        eta = eta_minutes(min(d.prep_minutes for d in shown), user_location(db, profile), restaurant)
    return Menu(restaurant=RestaurantOut(**restaurant_fields(restaurant, eta)),
                dishes=[dish_out(d) for d in shown], hidden_unsafe_dishes=len(dishes) - len(safe))
