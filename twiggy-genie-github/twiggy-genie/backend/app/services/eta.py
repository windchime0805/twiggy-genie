"""ETA = preparation time + travel time over the straight-line distance."""
from math import asin, ceil, cos, radians, sin, sqrt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Profile, Restaurant

SPEED_KMH = 20  # assumption: average city delivery speed


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 12742 * asin(sqrt(a))


def user_location(db: Session, profile: Profile) -> tuple[float, float]:
    """The saved coordinates, else the centre of the city's restaurants."""
    if profile.lat is not None and profile.lng is not None:
        return profile.lat, profile.lng
    lat, lng = db.execute(
        select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(Restaurant.city == profile.city)
    ).one()
    return float(lat), float(lng)


def eta_minutes(prep_minutes: int, location: tuple[float, float], restaurant: Restaurant) -> int:
    km = distance_km(*location, restaurant.lat, restaurant.lng)
    return prep_minutes + ceil(km / SPEED_KMH * 60)
