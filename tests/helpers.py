"""A small client, so that tests read like a conversation with the MCP server."""

import asyncio
import json
import os
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import asyncpg
import httpx
import httpx2
import jsonschema
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://twiggy:twiggy@127.0.0.1:5440/twiggy_test"
)
DATA = Path(__file__).parent.parent / "data"
DISHES = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))}
RESTAURANTS = {
    r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))
}


@dataclass
class Reply:
    is_error: bool
    data: dict

    @property
    def code(self):
        return self.data.get("code")


class Twiggy:
    def __init__(self, url):
        self.url = url

    def user(self, **profile):
        response = httpx.post(f"{self.url}/api/eval/token", json=profile, timeout=90)
        assert response.status_code == 200, response.text
        return User(self.url, response.json()["token"])


@dataclass
class User:
    url: str
    token: str

    def call(self, tool, **arguments):
        return self.call_together((tool, arguments))[0]

    def call_together(self, *calls):
        """Make several calls at the same moment."""

        async def run():
            return await asyncio.gather(*(self._call(tool, args) for tool, args in calls))

        return asyncio.run(run())

    def tools(self):
        async def run():
            async with self._client() as client:
                return (await client.list_tools()).tools

        return asyncio.run(run())

    async def _call(self, tool, arguments):
        async with self._client() as client:
            schemas = {t.name: t.output_schema for t in (await client.list_tools()).tools}
            result = await client.call_tool(tool, arguments)
        data = result.structured_content
        # MCP Inspector rejects any reply, refusals included, that does not fit the schema.
        if tool in schemas:
            jsonschema.validate(data, schemas[tool])
        assert json.loads(result.content[0].text) == data, "text and data must say the same"
        if result.is_error:
            assert data["ok"] is False and data["code"] and data["message"]
        return Reply(bool(result.is_error), data)

    def _client(self):
        return connect(self.url, self.token)

    # Shortcuts for the usual steps.

    def add(self, dish_id, quantity=1, **more):
        reply = self.call("add_to_cart", dish_id=dish_id, quantity=quantity, **more)
        assert not reply.is_error, reply.data
        return reply.data

    def preview(self, **more):
        reply = self.call("preview_order", **more)
        assert not reply.is_error, reply.data
        return reply.data

    def place(self, preview):
        return self.call("place_order", confirmation_id=preview["confirmation_id"])


class connect:
    """An MCP client session that sends the user's bearer token."""

    def __init__(self, url, token):
        headers = {"Authorization": f"Bearer {token}"}
        self.http = httpx2.AsyncClient(headers=headers, timeout=60)
        self.client = Client(streamable_http_client(f"{url}/mcp", http_client=self.http))

    async def __aenter__(self):
        return await self.client.__aenter__()

    async def __aexit__(self, *error):
        await self.client.__aexit__(*error)
        await self.http.aclose()


def sql(statement, *values):
    """Change the test database directly, for things no tool can do (such as moving time)."""

    async def run():
        db = await asyncpg.connect(TEST_DB_URL)
        try:
            return await db.fetch(statement, *values)
        finally:
            await db.close()

    return asyncio.run(run())


def basket_for(items_total):
    """Dishes and quantities from one open restaurant that cost exactly this much."""
    for restaurant in RESTAURANTS.values():
        if not restaurant["is_open"]:
            continue
        menu = [d for d in DISHES.values() if d["restaurant_id"] == restaurant["id"]]
        # baskets[t] is one way to spend exactly t. Build each from a cheaper one.
        baskets = {0: Counter()}
        for total in range(1, items_total + 1):
            for dish in menu:
                smaller = baskets.get(total - dish["price"])
                if smaller is not None and smaller[dish["id"]] < 20:
                    baskets[total] = smaller + Counter([dish["id"]])
                    break
        if items_total in baskets:
            return list(baskets[items_total].items())
    raise AssertionError(f"no basket costs {items_total}")
