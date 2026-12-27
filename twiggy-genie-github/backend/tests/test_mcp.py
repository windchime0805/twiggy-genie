"""A real MCP client over real HTTP against the running app."""
import anyio
import httpx
import httpx2
import jwt
import uuid
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.database import new_session
from app.models import Cart, CartItem

PROFILE = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}


def new_token(url):
    return httpx.post(f"{url}/api/eval/token", json=PROFILE).json()["token"]


def call_view_cart(url, token):
    async def run():
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http:
            async with Client(streamable_http_client(f"{url}/mcp", http_client=http)) as mcp:
                tools = (await mcp.list_tools()).tools
                result = await mcp.call_tool("view_cart", {})
                return tools, result

    return anyio.run(run)


def test_mcp_requires_a_valid_token(live_url):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    for headers in ({}, {"Authorization": "Bearer nonsense"}):
        assert httpx.post(f"{live_url}/mcp", json=body, headers=headers).status_code == 401


def test_typed_tool_and_cart_isolation(live_url):
    alice, bob = new_token(live_url), new_token(live_url)
    alice_id = uuid.UUID(jwt.decode(alice, options={"verify_signature": False})["sub"])
    with new_session() as db:
        cart = Cart(user_id=alice_id, restaurant_id="R001")
        db.add(cart)
        db.flush()
        db.add(CartItem(cart_id=cart.id, dish_id="D0001", quantity=2))
        db.commit()

    tools, result = call_view_cart(live_url, alice)
    view = next(t for t in tools if t.name == "view_cart")
    assert view.input_schema.get("properties", {}) == {}  # no user_id input
    assert "total" in view.output_schema["properties"]
    assert result.structured_content["total"] == 686  # 2 x D0001 at 343

    _, other = call_view_cart(live_url, bob)
    assert other.structured_content["items"] == []
