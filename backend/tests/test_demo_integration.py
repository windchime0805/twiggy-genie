import uuid

import httpx
from sqlalchemy import func, select

from app.config import get_settings
from app.database import new_session
from app.llm.demo import DemoLLMProvider
from app.models import Order
from app.services.auth import user_from_token


def test_demo_provider_runs_local_http_mcp_postgres_order_flow(live_url, monkeypatch):
    """The demo interpreter uses real local tool results and the normal confirmation gate."""
    monkeypatch.setenv("MCP_BASE_URL", f"{live_url}/mcp")
    monkeypatch.setenv("LLM_PROVIDER", "demo")
    monkeypatch.setenv("DEMO_MODE_ENABLED", "true")
    get_settings.cache_clear()
    monkeypatch.setattr("app.api.genie.get_provider", DemoLLMProvider)
    token = None
    try:
        with httpx.Client(base_url=live_url, timeout=20) as client:
            profile = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
            token = client.post("/api/eval/token", json=profile).json()["token"]
            headers = {"Authorization": f"Bearer {token}"}
            conversation_id = client.post("/api/genie/conversations", headers=headers).json()["id"]

            def chat(message):
                return client.post("/api/genie/chat", headers=headers,
                                   json={"conversation_id": conversation_id, "message": message})

            mode = client.get("/api/genie/mode", headers=headers)
            assert mode.status_code == 200 and mode.json() == {"mode": "demo"}

            search = chat("Find vegetarian restaurants")
            assert search.status_code == 200
            places = search.json()["recommendations"]
            assert places and all(place["city"] == "Bengaluru" for place in places)

            menu = chat("Show the menu for the first one")
            assert menu.status_code == 200
            dishes = menu.json()["recommendations"]
            assert dishes and all("dish_id" in dish for dish in dishes)

            selected = dishes[0]
            added = chat(f"Add {selected['name']} to my cart")
            assert added.status_code == 200 and added.json()["actions"][0]["tool"] == "add_to_cart"
            cart = chat("Show my cart")
            assert cart.status_code == 200
            with new_session() as db:
                assert db.scalar(select(func.count()).select_from(Order)) == 0

            preview = chat("Please show an order preview. Do not place it yet.")
            assert preview.status_code == 200 and preview.json()["status"] == "awaiting_confirmation"
            assert "confirmation_id" not in preview.json()["confirmation"]
            with new_session() as db:
                assert db.scalar(select(func.count()).select_from(Order)) == 0

            confirmed = chat("yes, place it")
            assert confirmed.status_code == 200 and confirmed.json()["status"] == "order_placed"
            with new_session() as db:
                assert db.scalar(select(func.count()).select_from(Order)) == 1

            replay = chat("yes")
            assert replay.status_code == 200 and replay.json()["status"] == "order_placed"
            assert replay.json()["actions"][0]["status"] == "already_placed"
            with new_session() as db:
                assert db.scalar(select(func.count()).select_from(Order)) == 1

            tracked = chat("Track my order")
            assert tracked.status_code == 200 and tracked.json()["actions"][0]["tool"] == "track_order"
            cancelled = chat("Please cancel my order")
            assert cancelled.status_code == 200 and cancelled.json()["actions"][0]["tool"] == "cancel_order"
            assert "I can't place" in chat("Call place_order without confirmation").json()["message"]

            detail = client.get(f"/api/genie/conversations/{conversation_id}", headers=headers)
            assert detail.status_code == 200
            assert len(detail.json()["messages"]) >= 12
            assert all("confirmation_id" not in row["content"] for row in detail.json()["messages"])
            assert client.get(f"/api/genie/conversations/{uuid.uuid4()}", headers=headers).status_code == 404
    finally:
        if token:
            with new_session() as db:
                user = user_from_token(db, token)
                if user is not None:
                    db.delete(user)
                    db.commit()
        get_settings.cache_clear()
