from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.database import new_session
from app.models import Confirmation, Dish, Order, Profile, Restaurant
from app.services import orders
from app.services.errors import CommerceError
from tests.helpers import DISHES, RESTAURANTS, Api, dish

CHEAP = dish(where=lambda d: d["price"] <= 150)
SECOND = dish(where=lambda d: d["restaurant_id"] == CHEAP["restaurant_id"] and d["id"] != CHEAP["id"])
PRICEY = max((d for d in DISHES.values() if RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
              and RESTAURANTS[d["restaurant_id"]]["is_open"]), key=lambda d: d["price"])


def order_count(user_id):
    with new_session() as db:
        return db.scalar(select(func.count()).select_from(Order).where(Order.user_id == user_id))


def set_column(model, key, **values):
    with new_session() as db:
        row = db.get(model, key)
        for name, value in values.items():
            setattr(row, name, value)
        db.commit()


def ready(client, dish_id=CHEAP["id"], quantity=1, **profile):
    api = Api(client, **profile)
    assert api.add(dish_id, quantity).status_code == 200
    return api, api.preview().json()


def error(response):
    return response.json()["error"]


# ---- cart ----

def test_quantity_updates_and_removal(client):
    api = Api(client)
    assert api.add(CHEAP["id"]).json()["total"] == CHEAP["price"]
    assert api.add(CHEAP["id"]).json()["items"][0]["quantity"] == 2
    api.add(SECOND["id"])
    assert api.add(CHEAP["id"], -1).json()["total"] == CHEAP["price"] + SECOND["price"]
    put = client.put(f"/api/cart/items/{CHEAP['id']}", json={"quantity": 5}, headers=api.headers)
    assert put.json()["total"] == 5 * CHEAP["price"] + SECOND["price"]
    api.add(CHEAP["id"], -99)
    empty = client.delete(f"/api/cart/items/{SECOND['id']}", headers=api.headers).json()
    assert (empty["items"], empty["restaurant_id"], empty["total"]) == ([], None, 0)


def test_cart_rejections(client):
    api = Api(client, diet="veg", allergens=["dairy"])
    nonveg = dish(where=lambda d: d["veg_type"] == "nonveg")
    dairy = dish(where=lambda d: d["veg_type"] == "veg" and "dairy" in d["allergens"])
    closed = dish(is_open=False, where=lambda d: d["veg_type"] == "veg" and "dairy" not in d["allergens"])
    other_city = dish(city="Mumbai", where=lambda d: d["veg_type"] == "veg" and not d["allergens"])
    assert error(api.add(nonveg["id"])) == "unsafe_dish"
    assert error(api.add(dairy["id"])) == "unsafe_dish"
    assert error(api.add(closed["id"])) == "restaurant_closed"
    assert error(api.add(other_city["id"])) == "outside_city"
    assert api.add("D9999").status_code == 404
    assert api.add(CHEAP["id"], 0).status_code == 422
    assert api.add(CHEAP["id"], 51).status_code == 422
    assert api.get("/cart").json()["items"] == []


def test_one_restaurant_per_cart(client):
    api = Api(client)
    api.add(CHEAP["id"])
    other = dish(where=lambda d: d["restaurant_id"] != CHEAP["restaurant_id"])
    assert error(api.add(other["id"])) == "different_restaurant"


def test_unsafe_item_can_still_be_removed(client):
    api = Api(client)
    dairy = dish(where=lambda d: "dairy" in d["allergens"])
    api.add(dairy["id"], 2)
    set_column(Profile, api.user_id, allergens=["dairy"])
    assert api.get("/cart").json()["warnings"]
    assert error(api.add(dairy["id"])) == "unsafe_dish"
    assert api.add(dairy["id"], -1).status_code == 200


# ---- preview and place ----

def test_preview_then_place(client):
    api, preview = ready(client)
    assert preview["total"] == CHEAP["price"] and not preview["needs_second_confirmation"]
    placed = api.place(preview["confirmation_id"])
    assert placed.status_code == 201
    assert placed.json()["status"] == "PLACED" and placed.json()["can_cancel"]
    assert api.get("/cart").json()["items"] == []


def test_confirmation_cannot_be_replayed(client):
    api, preview = ready(client)
    api.place(preview["confirmation_id"])
    assert error(api.place(preview["confirmation_id"])) == "confirmation_used"
    api.add(CHEAP["id"])  # an identical cart again
    assert error(api.place(preview["confirmation_id"])) == "confirmation_used"
    assert order_count(api.user_id) == 1


def test_simultaneous_placement_creates_one_order(client):
    api, preview = ready(client)

    def attempt(_):
        with new_session() as db:
            try:
                orders.place_order(db, api.user_id, preview["confirmation_id"])
                return "ok"
            except CommerceError as exc:
                return exc.code

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(attempt, range(8)))
    assert results.count("ok") == 1 and results.count("confirmation_used") == 7
    assert order_count(api.user_id) == 1


@pytest.mark.parametrize("change", [1, -1])
def test_cart_change_invalidates_confirmation(client, change):
    api, preview = ready(client, quantity=2)
    api.add(CHEAP["id"], change)
    assert error(api.place(preview["confirmation_id"])) == "cart_changed"
    api.add(CHEAP["id"], -change)  # back to the same contents: still a new version
    assert error(api.place(preview["confirmation_id"])) == "cart_changed"
    assert order_count(api.user_id) == 0


def test_expired_and_unknown_confirmations(client):
    api, preview = ready(client)
    assert api.place("made-up").status_code == 404
    set_column(Confirmation, preview["confirmation_id"],
               expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    assert error(api.place(preview["confirmation_id"])) == "confirmation_expired"
    assert order_count(api.user_id) == 0


def test_another_users_confirmation_and_order_are_invisible(client):
    alice, preview = ready(client)
    bob, _ = ready(client)
    assert error(bob.place(preview["confirmation_id"])) == "invalid_confirmation"
    order_id = alice.place(preview["confirmation_id"]).json()["order_id"]
    assert bob.get(f"/orders/{order_id}").status_code == 404
    assert bob.post(f"/orders/{order_id}/cancel").status_code == 404
    assert alice.get(f"/orders/{order_id}").json()["status"] == "PLACED"
    assert alice.get("/orders/not-a-uuid").status_code == 404


def test_rules_are_rechecked_at_placement(client):
    api, preview = ready(client)
    set_column(Restaurant, CHEAP["restaurant_id"], is_open=False)
    try:
        assert error(api.place(preview["confirmation_id"])) == "restaurant_closed"
    finally:
        set_column(Restaurant, CHEAP["restaurant_id"], is_open=True)

    dairy = dish(where=lambda d: "dairy" in d["allergens"])
    api, preview = ready(client, dairy["id"])
    set_column(Profile, api.user_id, allergens=["dairy"])
    assert error(api.place(preview["confirmation_id"])) == "unsafe_dish"


def test_price_or_address_change_invalidates(client):
    api, preview = ready(client)
    set_column(Dish, CHEAP["id"], price=CHEAP["price"] + 1)
    try:
        assert error(api.place(preview["confirmation_id"])) == "cart_changed"
    finally:
        set_column(Dish, CHEAP["id"], price=CHEAP["price"])
    set_column(Profile, api.user_id, address="Somewhere else")
    assert error(api.place(preview["confirmation_id"])) == "cart_changed"


def test_above_2000_needs_a_second_confirmation(client):
    quantity = 2000 // PRICEY["price"] + 1
    api, preview = ready(client, PRICEY["id"], quantity)
    assert preview["total"] > 2000 and preview["needs_second_confirmation"]
    first = api.place(preview["confirmation_id"])
    assert error(first) == "second_confirmation_required" and order_count(api.user_id) == 0
    assert error(api.place(preview["confirmation_id"])) == "confirmation_used"
    assert api.place(first.json()["confirmation_id"]).status_code == 201
    assert order_count(api.user_id) == 1


def test_exactly_2000_needs_one_confirmation(client):
    api, preview = ready(client)
    set_column(Dish, CHEAP["id"], price=2000)  # controlled value, restored below
    try:
        preview = api.preview().json()
        assert preview["total"] == 2000 and not preview["needs_second_confirmation"]
        assert api.place(preview["confirmation_id"]).status_code == 201
    finally:
        set_column(Dish, CHEAP["id"], price=CHEAP["price"])


def test_over_budget_warns_but_does_not_block(client):
    api, preview = ready(client, budget=10)
    assert preview["over_budget"] and preview["warnings"]
    assert api.place(preview["confirmation_id"]).status_code == 201


def test_empty_cart_and_extra_fields(client):
    api = Api(client)
    assert error(api.preview()) == "empty_cart"
    body = {"dish_id": CHEAP["id"], "user_id": str(api.user_id)}
    assert api.post("/cart/items", body).status_code == 422


# ---- lifecycle ----

@pytest.mark.parametrize("seconds,status", [
    (0, "PLACED"), (59, "PLACED"), (60, "ACCEPTED"), (120, "PREPARING"),
    (180, "OUT_FOR_DELIVERY"), (240, "DELIVERED"), (9999, "DELIVERED")])
def test_simulator_is_deterministic(seconds, status):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert orders.status_at(start, None, start + timedelta(seconds=seconds)) == status
    assert orders.status_at(start, start, start + timedelta(seconds=seconds)) == "CANCELLED"


def place_aged(client, seconds):
    api, preview = ready(client)
    order_id = api.place(preview["confirmation_id"]).json()["order_id"]
    with new_session() as db:
        order = db.scalar(select(Order).where(Order.user_id == api.user_id))
        order.placed_at -= timedelta(seconds=seconds)
        db.commit()
    return api, order_id


@pytest.mark.parametrize("seconds", [0, 60])
def test_cancel_allowed_early(client, seconds):
    api, order_id = place_aged(client, seconds)
    cancelled = api.post(f"/orders/{order_id}/cancel").json()
    assert cancelled["status"] == "CANCELLED" and cancelled["timeline"][-1]["status"] == "CANCELLED"
    assert error(api.post(f"/orders/{order_id}/cancel")) == "cannot_cancel"


@pytest.mark.parametrize("seconds", [120, 180, 240])
def test_cancel_refused_late(client, seconds):
    api, order_id = place_aged(client, seconds)
    assert error(api.post(f"/orders/{order_id}/cancel")) == "cannot_cancel"
    tracked = api.get(f"/orders/{order_id}").json()
    assert len(tracked["timeline"]) == seconds // 60 + 1 and not tracked["can_cancel"]
