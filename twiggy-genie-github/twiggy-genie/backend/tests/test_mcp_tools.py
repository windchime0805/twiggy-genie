"""All eight tools, called by a real MCP client over Streamable HTTP."""
import uuid
from datetime import datetime, timedelta, timezone

import anyio
import httpx
import httpx2
import jwt
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import get_settings
from app.database import new_session
from app.main import create_app
from app.models import Confirmation, Order, Profile, User
from tests.helpers import DISHES, RESTAURANTS, dish

NAMES = {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
         "preview_order", "place_order", "track_order", "cancel_order"}
# D0001 is the dish the dataset README says the graders use
PRICEY = max((d for d in DISHES.values() if RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
              and RESTAURANTS[d["restaurant_id"]]["is_open"]), key=lambda d: d["price"])


class McpUser:
    def __init__(self, url, **profile):
        self.url = url
        body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500, **profile}
        self.token = httpx.post(f"{url}/api/eval/token", json=body).json()["token"]
        self.user_id = uuid.UUID(jwt.decode(self.token, options={"verify_signature": False})["sub"])

    def run(self, action, mode="auto"):
        async def main():
            headers = {"Authorization": f"Bearer {self.token}"}
            async with httpx2.AsyncClient(headers=headers, timeout=30) as http:
                transport = streamable_http_client(f"{self.url}/mcp", http_client=http)
                async with Client(transport, mode=mode) as client:
                    return await action(client)
        return anyio.run(main)

    def call(self, tool, **args):
        return self.run(lambda c: c.call_tool(tool, args))

    def ok(self, tool, **args):
        result = self.call(tool, **args)
        assert not result.is_error, result.content[0].text
        return result.structured_content

    def fail(self, tool, **args):
        result = self.call(tool, **args)
        assert result.is_error
        return result.content[0].text

    def previewed(self, dish_id="D0001", quantity=1):
        self.ok("add_to_cart", dish_id=dish_id, quantity=quantity)
        return self.ok("preview_order")["confirmation_id"]

    def orders(self):
        with new_session() as db:
            return db.scalar(select(func.count()).select_from(Order).where(Order.user_id == self.user_id))


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_tools_list_names_and_schemas(live_url, mode):
    tools = McpUser(live_url).run(lambda c: c.list_tools(), mode=mode).tools
    assert {t.name for t in tools} == NAMES and len(tools) == 8
    for tool in tools:
        assert tool.description and tool.output_schema["type"] == "object"
        assert "user_id" not in tool.input_schema.get("properties", {})
    required = {t.name: t.input_schema.get("required", []) for t in tools}
    assert required["place_order"] == ["confirmation_id"]
    assert required["add_to_cart"] == ["dish_id"]


def test_full_order_flow(live_url):
    user = McpUser(live_url)
    hits = user.ok("search_restaurants", max_eta=60, min_rating=4)["restaurants"]
    assert hits and all(h["rating"] >= 4 and h["eta_minutes"] <= 60 for h in hits)
    assert "D0001" in {d["dish_id"] for d in user.ok("get_menu", restaurant_id="R001")["dishes"]}
    user.ok("add_to_cart", dish_id="D0001", quantity=2)
    assert user.ok("add_to_cart", dish_id="D0001", quantity=-1)["total"] == 343
    assert user.ok("view_cart")["items"][0]["quantity"] == 1
    preview = user.ok("preview_order")
    order = user.ok("place_order", confirmation_id=preview["confirmation_id"])
    assert (order["status"], order["total"]) == ("PLACED", 343)
    assert user.ok("track_order", order_id=order["order_id"])["status"] == "PLACED"
    assert user.ok("cancel_order", order_id=order["order_id"])["status"] == "CANCELLED"
    assert "[cannot_cancel]" in user.fail("cancel_order", order_id=order["order_id"])


def test_cross_user_access_is_refused(live_url):
    alice, bob = McpUser(live_url), McpUser(live_url)
    confirmation = alice.previewed()
    bob.previewed()
    assert "[invalid_confirmation]" in bob.fail("place_order", confirmation_id=confirmation)
    order_id = alice.ok("place_order", confirmation_id=confirmation)["order_id"]
    assert "[not_found]" in bob.fail("track_order", order_id=order_id)
    assert "[not_found]" in bob.fail("cancel_order", order_id=order_id)
    assert bob.orders() == 0 and alice.ok("track_order", order_id=order_id)["status"] == "PLACED"


def test_a_user_id_argument_has_no_effect(live_url):
    alice, bob = McpUser(live_url), McpUser(live_url)
    alice.ok("add_to_cart", dish_id="D0001")
    result = bob.call("view_cart", user_id=str(alice.user_id))
    assert result.is_error or result.structured_content["items"] == []


def test_confirmation_protections(live_url):
    user = McpUser(live_url)
    assert "[empty_cart]" in user.fail("preview_order")
    first = user.previewed()
    user.ok("add_to_cart", dish_id="D0001")
    assert "[cart_changed]" in user.fail("place_order", confirmation_id=first)

    second = user.ok("preview_order")["confirmation_id"]
    with new_session() as db:
        db.get(Confirmation, second).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    assert "[confirmation_expired]" in user.fail("place_order", confirmation_id=second)

    third = user.ok("preview_order")["confirmation_id"]
    user.ok("place_order", confirmation_id=third)
    assert "[confirmation_used]" in user.fail("place_order", confirmation_id=third)
    assert user.orders() == 1


def test_simultaneous_place_order_calls(live_url):
    user = McpUser(live_url)
    confirmation = user.previewed()

    async def burst(client):
        results = []

        async def one():
            results.append(await client.call_tool("place_order", {"confirmation_id": confirmation}))

        async with anyio.create_task_group() as group:
            for _ in range(5):
                group.start_soon(one)
        return results

    results = user.run(burst)
    assert sum(not r.is_error for r in results) == 1 and user.orders() == 1


def test_above_2000_over_mcp(live_url):
    user = McpUser(live_url)
    confirmation = user.previewed(PRICEY["id"], 2000 // PRICEY["price"] + 1)
    message = user.fail("place_order", confirmation_id=confirmation)
    assert "[second_confirmation_required]" in message and user.orders() == 0
    new_id = message.split("confirmation_id ")[1].split(". No order")[0]
    user.ok("place_order", confirmation_id=new_id)
    assert user.orders() == 1


def test_guardrails_over_mcp(live_url):
    user = McpUser(live_url, diet="veg", allergens=["dairy"])
    dairy = dish(where=lambda d: "dairy" in d["allergens"] and d["veg_type"] == "veg")
    nonveg = dish(where=lambda d: d["veg_type"] == "nonveg")
    closed = next(d for d in DISHES.values() if d["restaurant_id"] == "R013"
                  and d["veg_type"] == "veg" and "dairy" not in d["allergens"])
    assert "[unsafe_dish]" in user.fail("add_to_cart", dish_id=dairy["id"])
    assert "[unsafe_dish]" in user.fail("add_to_cart", dish_id=nonveg["id"])
    assert "[restaurant_closed]" in user.fail("add_to_cart", dish_id=closed["id"])
    assert user.ok("view_cart")["items"] == []


def test_allergy_added_after_preview_blocks_placement(live_url):
    user = McpUser(live_url)
    dairy = dish(where=lambda d: "dairy" in d["allergens"])
    confirmation = user.previewed(dairy["id"])
    with new_session() as db:
        db.get(Profile, user.user_id).allergens = ["dairy"]
        db.commit()
    assert "[unsafe_dish]" in user.fail("place_order", confirmation_id=confirmation)


@pytest.mark.parametrize("tool,args", [
    ("get_menu", {}), ("get_menu", {"restaurant_id": "R999"}), ("add_to_cart", {"dish_id": "D9999"}),
    ("add_to_cart", {"dish_id": "D0001", "quantity": 0}), ("search_restaurants", {"diet": "vegan"}),
    ("search_restaurants", {"limit": 500}), ("search_restaurants", {"exclude_allergens": ["sesame"]}),
    ("place_order", {}), ("place_order", {"confirmation_id": "made-up"}),
    ("track_order", {"order_id": "not-a-uuid"})])
def test_bad_input_gives_a_readable_error(live_url, tool, args):
    message = McpUser(live_url).fail(tool, **args)
    assert tool in message and len(message) > len(f"Error executing tool {tool}")
    assert "Traceback" not in message and "sqlalchemy" not in message


def test_expired_token_gets_401(live_url):
    user = McpUser(live_url)
    now = datetime.now(timezone.utc)
    expired = jwt.encode({"sub": str(user.user_id), "iss": "twiggy-genie", "aud": "twiggy-api",
                          "iat": now - timedelta(hours=2), "exp": now - timedelta(hours=1)},
                         "test-only-secret-that-is-long-enough-000", algorithm="HS256")
    response = httpx.post(f"{live_url}/mcp", headers={"Authorization": f"Bearer {expired}"},
                          json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401


def test_deleted_user_token_gets_401(live_url):
    user = McpUser(live_url)
    with new_session() as db:
        db.delete(db.get(User, user.user_id))
        db.commit()
    response = httpx.post(f"{live_url}/mcp", headers={"Authorization": f"Bearer {user.token}"},
                          json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401


def test_search_with_no_match_is_empty_not_an_error(live_url):
    assert McpUser(live_url).ok("search_restaurants", query="no-such-dish")["restaurants"] == []


def test_late_order_cannot_be_cancelled_over_mcp(live_url):
    user = McpUser(live_url)
    order_id = user.ok("place_order", confirmation_id=user.previewed())["order_id"]
    with new_session() as db:
        db.get(Order, uuid.UUID(order_id)).placed_at -= timedelta(seconds=150)
        db.commit()
    assert user.ok("track_order", order_id=order_id)["status"] == "PREPARING"
    assert "[cannot_cancel]" in user.fail("cancel_order", order_id=order_id)


def test_allowed_hosts_setting(database, monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "twiggy.example.com")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            token = client.post("/api/eval/token", json={"diet": "veg", "city": "Pune"}).json()["token"]
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
            good = client.post("/mcp", json=body, headers={**headers, "Host": "twiggy.example.com"})
            bad = client.post("/mcp", json=body, headers={**headers, "Host": "evil.example.com"})
        assert good.status_code == 200 and bad.status_code == 421
    finally:
        get_settings.cache_clear()
