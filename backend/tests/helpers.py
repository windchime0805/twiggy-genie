import json
import uuid
from math import asin, ceil, cos, radians, sin, sqrt
from pathlib import Path

import jwt

DATA = Path(__file__).resolve().parents[2] / "data"
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}
DISHES = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))}


class Api:
    """One fresh evaluation user."""

    def __init__(self, client, diet="nonveg", allergens=(), city="Bengaluru", budget=500):
        self.client = client
        response = client.post("/api/eval/token", json={
            "diet": diet, "allergens": list(allergens), "city": city, "budget": budget})
        token = response.json()["token"]
        self.headers = {"Authorization": f"Bearer {token}"}
        self.user_id = uuid.UUID(jwt.decode(token, options={"verify_signature": False})["sub"])

    def get(self, path, **params):
        return self.client.get("/api" + path, params=params, headers=self.headers)

    def post(self, path, body=None):
        return self.client.post("/api" + path, json=body, headers=self.headers)

    def add(self, dish_id, quantity=1):
        return self.post("/cart/items", {"dish_id": dish_id, "quantity": quantity})

    def preview(self):
        return self.post("/orders/preview")

    def place(self, confirmation_id):
        return self.post("/orders", {"confirmation_id": confirmation_id})


def dish(city="Bengaluru", is_open=True, where=lambda d: True):
    """First dataset dish matching, so tests never invent data."""
    return next(d for d in DISHES.values()
                if RESTAURANTS[d["restaurant_id"]]["city"] == city
                and RESTAURANTS[d["restaurant_id"]]["is_open"] is is_open and where(d))


def expected_eta(city, restaurant_id, prep):
    in_city = [r for r in RESTAURANTS.values() if r["city"] == city]
    lat1 = radians(sum(r["lat"] for r in in_city) / len(in_city))
    lng1 = radians(sum(r["lng"] for r in in_city) / len(in_city))
    r = RESTAURANTS[restaurant_id]
    lat2, lng2 = radians(r["lat"]), radians(r["lng"])
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return prep + ceil(12742 * asin(sqrt(a)) / 20 * 60)
