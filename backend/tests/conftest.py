"""Database tests may run only against the dedicated local twiggy_genie_test database."""
import os
import secrets
import socket
import threading
import time

import pytest
from dotenv import load_dotenv
from sqlalchemy.engine import make_url

load_dotenv(".env")
TEST_URL = os.environ.get("TEST_DATABASE_URL", "")
if TEST_URL:
    try:
        parsed_test_url = make_url(TEST_URL)
    except Exception:
        raise pytest.UsageError("TEST_DATABASE_URL must point to local PostgreSQL database twiggy_genie_test") from None
    if (parsed_test_url.get_backend_name() != "postgresql"
            or parsed_test_url.host not in {"localhost", "127.0.0.1", "::1"}
            or parsed_test_url.database != "twiggy_genie_test"):
        raise pytest.UsageError("Database tests require local PostgreSQL database twiggy_genie_test; no schema was touched")
    os.environ["DATABASE_URL"] = TEST_URL
else:
    # Even if a developer's .env contains a production URL, collection and pure
    # unit tests must never inherit it. Database fixtures fail before connecting.
    os.environ["DATABASE_URL"] = (
        "postgresql+psycopg://twiggy_test:twiggy_test@127.0.0.1:5432/twiggy_genie_test"
    )
os.environ["JWT_SECRET"] = secrets.token_urlsafe(48)
os.environ["MCP_ALLOWED_HOSTS"] = ""
os.environ["ORDER_STEP_SECONDS"] = "60"
os.environ["LLM_PROVIDER"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["GEMINI_MODEL"] = ""
os.environ["MCP_BASE_URL"] = "http://127.0.0.1:8000/mcp"

import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402
from scripts.seed import seed  # noqa: E402


@pytest.fixture(scope="session")
def database():
    if not TEST_URL:
        pytest.fail("Database tests require TEST_DATABASE_URL for local twiggy_genie_test; no schema was touched")
    config = Config("alembic.ini")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    seed()


@pytest.fixture
def client(database):
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture(scope="session")
def live_url(database):
    """A real server on a free port, for the MCP client."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(create_app(), log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    server.should_exit = True
    thread.join(timeout=5)
