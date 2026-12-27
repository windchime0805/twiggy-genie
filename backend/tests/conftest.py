"""Tests run against a real PostgreSQL database whose name ends in _test."""
import os
import socket
import threading
import time

import pytest
from dotenv import load_dotenv

load_dotenv(".env")
TEST_URL = os.environ.get("TEST_DATABASE_URL", "")
if not TEST_URL.split("?")[0].endswith("_test"):
    raise pytest.UsageError("Set TEST_DATABASE_URL to a database whose name ends in _test")
os.environ["DATABASE_URL"] = TEST_URL
os.environ["JWT_SECRET"] = "test-only-secret-that-is-long-enough-000"
os.environ["MCP_ALLOWED_HOSTS"] = ""
os.environ["ORDER_STEP_SECONDS"] = "60"

import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402
from scripts.seed import seed  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    config = Config("alembic.ini")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    seed()


@pytest.fixture
def client():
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
