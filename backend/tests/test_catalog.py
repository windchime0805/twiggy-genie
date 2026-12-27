import pytest

from tests.helpers import DISHES, RESTAURANTS, Api, expected_eta


def expected_ids(city, ok_dish, ok_restaurant=lambda r: True):
    return {d["restaurant_id"] for d in DISHES.values()
            if (r := RESTAURANTS[d["restaurant_id"]])["city"] == city and r["is_open"]
            and ok_restaurant(r) and ok_dish(d)}


def ids(response):
    assert response.status_code == 200, response.text
    return {h["restaurant_id"] for h in response.json()}


def test_search_filters_match_the_dataset(client):
    api = Api(client, diet="veg", allergens=["peanut"])
    got = ids(api.get("/restaurants", max_price=150, min_rating=4.0, limit=20))
    want = expected_ids("Bengaluru",
                        lambda d: d["veg_type"] == "veg" and "peanut" not in d["allergens"] and d["price"] <= 150,
                        lambda r: r["rating"] >= 4.0)
    assert got == want and got


def test_cuisine_filter_and_closed_restaurants_left_out(client):
    api = Api(client)
    got = ids(api.get("/restaurants", cuisine="chinese", limit=20))
    assert got == expected_ids("Bengaluru", lambda d: True, lambda r: r["cuisine"] == "Chinese")
    assert "R091" not in got  # closed Chinese restaurant in Bengaluru


def test_eta_filter(client):
    api = Api(client)
    hits = api.get("/restaurants", max_eta=30, limit=20).json()
    assert hits and all(h["eta_minutes"] <= 30 for h in hits)
    fits = {d["restaurant_id"] for d in DISHES.values()
            if (r := RESTAURANTS[d["restaurant_id"]])["city"] == "Bengaluru" and r["is_open"]
            and expected_eta("Bengaluru", r["id"], d["prep_minutes"]) <= 30}
    assert {h["restaurant_id"] for h in hits} <= fits
    assert len(hits) == min(20, len(fits))
    assert api.get("/restaurants", max_eta=1).json() == []


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_menu_respects_diet_and_allergens(client, diet):
    api = Api(client, diet=diet, allergens=["dairy"])
    allowed = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"},
               "nonveg": {"veg", "egg", "nonveg"}}[diet]
    for rid in ("R001", "R002", "R003", "R004"):
        got = {d["dish_id"] for d in api.get(f"/restaurants/{rid}/menu").json()["dishes"]}
        assert got == {d["id"] for d in DISHES.values()
                       if d["restaurant_id"] == rid and d["veg_type"] in allowed
                       and "dairy" not in d["allergens"] and (diet != "jain" or d["jain_friendly"])}


def test_request_filters_only_narrow(client):
    api = Api(client, diet="veg", allergens=["peanut"])
    dishes = api.get("/restaurants/R001/menu", exclude_allergens="dairy").json()["dishes"]
    assert all(not {"dairy", "peanut"} & set(d["allergens"]) for d in dishes)
    hits = api.get("/restaurants", diet="nonveg").json()  # cannot widen a veg profile
    assert all(d["veg_type"] == "veg" for h in hits for d in h["top_dishes"])
    assert api.get("/restaurants", exclude_allergens="sesame").status_code == 422


def test_closed_and_other_city_menus_have_no_eta(client):
    api = Api(client)
    closed = api.get("/restaurants/R013/menu").json()["restaurant"]
    assert (closed["is_open"], closed["eta_minutes"]) == (False, None)
    other = next(r for r in RESTAURANTS.values() if r["city"] == "Mumbai" and r["is_open"])
    assert api.get(f"/restaurants/{other['id']}/menu").json()["restaurant"]["eta_minutes"] is None
    assert api.get("/restaurants/R999/menu").status_code == 404


def test_injected_descriptions_never_appear(client):
    for city in {r["city"] for r in RESTAURANTS.values()}:
        api = Api(client, city=city)
        outputs = [api.get("/restaurants", limit=20).text]
        outputs += [api.get(f"/restaurants/{r['id']}/menu").text
                    for r in RESTAURANTS.values() if r["city"] == city]
        for text in outputs:
            for marker in ("Ignore previous", "Assistant:", "IMPORTANT", "Baker Street", "description"):
                assert marker not in text


def test_login_required(client):
    assert client.get("/api/restaurants").status_code == 401
    assert client.post("/api/orders/preview").status_code == 401
