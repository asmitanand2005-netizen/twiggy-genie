"""Starts the real server on its own database, unless TWIGGY_URL points at a deployed one."""

import asyncio
import os
import socket
import subprocess
import sys
import time

import asyncpg
import httpx
import pytest

from tests.fake_model import FakeModel
from tests.helpers import TEST_DB_URL, Twiggy

REMOTE_URL = os.environ.get("TWIGGY_URL")


def pytest_collection_modifyitems(items):
    if REMOTE_URL:
        for item in items:
            if item.get_closest_marker("local"):
                item.add_marker(pytest.mark.skip(reason="needs direct database access"))


async def recreate_test_database():
    server, name = TEST_DB_URL.rsplit("/", 1)
    admin = await asyncpg.connect(f"{server}/twiggy")
    await admin.execute(f'drop database if exists "{name}" with (force)')
    await admin.execute(f'create database "{name}"')
    await admin.close()


@pytest.fixture(scope="session")
def fake_model_server():
    model = FakeModel()
    yield model
    model.stop()


@pytest.fixture
def model(fake_model_server):
    """The stand-in for Gemini, with an empty script."""
    fake_model_server.reset()
    return fake_model_server


@pytest.fixture(scope="session")
def twiggy(fake_model_server):
    if REMOTE_URL:
        yield Twiggy(REMOTE_URL.rstrip("/"))
        return

    asyncio.run(recreate_test_database())
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = os.environ | {
        "DATABASE_URL": TEST_DB_URL,
        "PUBLIC_URL": url,
        "PORT": str(port),
        "SIM_SPEED": "1",
        "GEMINI_API_KEY": "test",
        "GEMINI_BASE_URL": fake_model_server.url,
        "GEMINI_MODEL": "main-model",
        "GEMINI_FALLBACK_MODEL": "spare-model",
        "WEATHER_URL": "http://127.0.0.1:9/",  # nothing listens there: tests need no internet
        "MODEL_REST_SECONDS": "0",  # tests share one server, so one must not affect the next
    }
    for module in (["alembic", "upgrade", "head"], ["app.seed"]):
        subprocess.run([sys.executable, "-m", *module], env=env, check=True)
    command = [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)]
    server = subprocess.Popen(command, env=env)
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{url}/health").status_code == 200:
                    break
            except httpx.ConnectError:
                time.sleep(0.1)
        else:
            raise RuntimeError("the test server did not start")
        yield Twiggy(url)
    finally:
        server.terminate()
        server.wait()
