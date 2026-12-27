import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from sqlalchemy import func, select

from app.database import new_session
from app.models import Dish, Restaurant

PROFILE = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
SIGNUP = {**PROFILE, "address": "12 MG Road", "password": "correct-horse-1"}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_dataset_is_seeded_with_original_ids(database):
    with new_session() as db:
        assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
        assert db.scalar(select(func.count()).select_from(Dish)) == 3000
        assert db.get(Dish, "D0001").restaurant_id == "R001"
        assert db.scalar(select(func.count()).where(Restaurant.is_open.is_(False))) == 9


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_eval_token_creates_user_with_profile(client, diet):
    response = client.post("/api/eval/token", json={**PROFILE, "diet": diet})
    assert response.status_code == 200
    assert list(response.json()) == ["token"]
    profile = client.get("/api/profile", headers=bearer(response.json()["token"])).json()
    assert (profile["diet"], profile["allergens"], profile["budget"]) == (diet, ["peanut"], 500)


@pytest.mark.parametrize("change", [{"diet": "vegan"}, {"allergens": ["sesame"]},
                                    {"city": "Goa"}, {"budget": 0}])
def test_eval_token_rejects_bad_profile(client, change):
    assert client.post("/api/eval/token", json={**PROFILE, **change}).status_code == 422


def test_allergen_names_are_normalised(client):
    token = client.post("/api/eval/token", json={**PROFILE, "allergens": ["Tree Nut", "nuts"]}).json()["token"]
    assert client.get("/api/profile", headers=bearer(token)).json()["allergens"] == ["peanut", "tree_nut"]


def test_signup_login_and_duplicate(client):
    body = {**SIGNUP, "email": "a@example.com"}
    assert client.post("/api/auth/signup", json=body).status_code == 201
    assert client.post("/api/auth/signup", json=body).status_code == 409
    login = {"email": "A@example.com", "password": SIGNUP["password"]}
    assert client.post("/api/auth/login", json=login).status_code == 200
    assert client.post("/api/auth/login", json={**login, "password": "nope"}).status_code == 401
    assert client.post("/api/auth/login", json={**login, "email": "x@example.com"}).status_code == 401


def test_profiles_are_isolated(client):
    a = client.post("/api/auth/signup", json={**SIGNUP, "email": "b@example.com"}).json()["token"]
    b = client.post("/api/auth/signup", json={**SIGNUP, "email": "c@example.com"}).json()["token"]
    update = {**PROFILE, "address": "Only mine"}
    assert client.put("/api/profile", json=update, headers=bearer(a)).status_code == 200
    assert client.get("/api/profile", headers=bearer(b)).json()["address"] == "12 MG Road"
    sneaky = {**update, "user_id": str(uuid.uuid4())}
    assert client.put("/api/profile", json=sneaky, headers=bearer(a)).status_code == 422


def forged(secret="test-only-secret-that-is-long-enough-000", **changes):
    now = datetime.now(timezone.utc)
    claims = {"sub": str(uuid.uuid4()), "iss": "twiggy-genie", "aud": "twiggy-api",
              "iat": now, "exp": now + timedelta(hours=1), **changes}
    return jwt.encode(claims, secret, algorithm="HS256")


def test_bad_tokens_are_rejected(client):
    good = client.post("/api/eval/token", json=PROFILE).json()["token"]
    sub = jwt.decode(good, options={"verify_signature": False})["sub"]
    bad = {
        "garbage": "abc",
        "wrong key": forged(secret="another-secret-that-is-long-enough-111", sub=sub),
        "expired": forged(sub=sub, exp=datetime.now(timezone.utc) - timedelta(seconds=1)),
        "wrong audience": forged(sub=sub, aud="other"),
        "unknown user": forged(),
    }
    for name, token in bad.items():
        assert client.get("/api/profile", headers=bearer(token)).status_code == 401, name
    assert client.get("/api/profile").status_code == 401
