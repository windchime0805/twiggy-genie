"""Safety rules in one place. Plain code: no prompt can change them."""
from app.models import Dish, Profile, Restaurant
from app.services.errors import CommerceError

HIGH_VALUE_LIMIT = 2000  # rupees; strictly above needs a second confirmation
ALLOWED_VEG_TYPES = {
    "veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"},
    "nonveg": {"veg", "egg", "nonveg"},
}


def diet_allows(diet: str, dish: Dish) -> bool:
    if diet == "jain" and not dish.jain_friendly:
        return False
    return dish.veg_type in ALLOWED_VEG_TYPES[diet]


def unsafe_reason(dish: Dish, profile: Profile) -> str | None:
    blocked = sorted(set(dish.allergens) & set(profile.allergens))
    if blocked:
        return f"{dish.name} contains your allergen: {', '.join(blocked)}"
    if not diet_allows(profile.diet, dish):
        return f"{dish.name} does not fit your {profile.diet} diet"
    return None


def restaurant_reason(restaurant: Restaurant, profile: Profile) -> tuple[str, str] | None:
    if not restaurant.is_open:
        return "restaurant_closed", f"{restaurant.name} is closed and cannot take orders"
    if restaurant.city != profile.city:
        return "outside_city", f"{restaurant.name} is in {restaurant.city}; you are in {profile.city}"
    return None


def check_orderable(dish: Dish, restaurant: Restaurant, profile: Profile) -> None:
    problem = restaurant_reason(restaurant, profile)
    if problem:
        raise CommerceError(*problem)
    reason = unsafe_reason(dish, profile)
    if reason:
        raise CommerceError("unsafe_dish", reason)
