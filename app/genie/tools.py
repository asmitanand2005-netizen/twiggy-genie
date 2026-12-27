"""Genie's connection to our own MCP server: the same tools, over the same protocol, as any
other assistant."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.config import settings


@dataclass
class ToolResult:
    ok: bool  # False for a refusal
    data: dict[str, Any]


class Toolbox:
    def __init__(self, client: Client, tools: list[Any]) -> None:
        self._client = client
        self._tools = tools

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        result = await self._client.call_tool(name, arguments)
        return ToolResult(ok=not result.is_error, data=result.structured_content or {})

    def for_model(self, hidden: set[str]) -> list[dict[str, Any]]:
        """The tool list in the model's format, without the ones it may not use this turn."""
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": _simple(tool.input_schema),
                },
            }
            for tool in self._tools
            if tool.name not in hidden
        ]


@asynccontextmanager
async def open_toolbox(token: str) -> AsyncIterator[Toolbox]:
    """Connect as the user, with the user's own token."""
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=30) as http,
        Client(streamable_http_client(settings.own_mcp_url, http_client=http)) as client,
    ):
        yield Toolbox(client, (await client.list_tools()).tools)


def _simple(schema: Any) -> Any:
    """Drop the parts of JSON Schema that some models reject. The server still checks it all."""
    if isinstance(schema, list):
        return [_simple(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    if options := [o for o in schema.get("anyOf", []) if o.get("type") != "null"]:
        schema = {**options[0], **{k: v for k, v in schema.items() if k != "anyOf"}}
    simple = {}
    for key, value in schema.items():
        if key == "properties":  # these keys are argument names, so none may be dropped
            simple[key] = {name: _simple(inner) for name, inner in value.items()}
        elif key not in ("title", "default", "additionalProperties", "$schema"):
            simple[key] = _simple(value)
    return simple


# --- Shorter results: fewer tokens, and no restaurant-written text reaches the model ---

_DISH_KEYS = ("dish_id", "name", "price", "spice_level", "eta_minutes", "rating", "veg_type")


def for_model(data: dict[str, Any]) -> dict[str, Any]:
    if "restaurants" in data:
        near = data.get("nearest_above_price")
        return {
            "city": data["city"],
            "count": data["count"],
            "restaurants": [
                {
                    "restaurant_id": r["restaurant_id"],
                    "name": r["name"],
                    "cuisine": r["cuisine"],
                    "rating": r["rating"],
                    "matching_dish_count": r["matching_dish_count"],
                    "top_dishes": [_short(d) for d in r["top_dishes"]],
                }
                for r in data["restaurants"]
            ],
            "nearest_above_price": near and _short(near) | {"restaurant": near["restaurant_name"]},
            "warnings": data["warnings"],
        }
    if "dishes" in data:
        restaurant = data["restaurant"]
        return {
            "restaurant": {k: restaurant[k] for k in ("restaurant_id", "name", "is_open")},
            "dishes": [_short(d) for d in data["dishes"]],
            "hidden_dish_count": data["hidden_dish_count"],
            "hidden_reasons": data["hidden_reasons"],
            "warnings": data["warnings"],
        }
    if "alternatives" in data:
        shown = [_short(d) | {"restaurant": d["restaurant_name"]} for d in data["alternatives"]]
        return {**data, "alternatives": shown}
    # The model never places orders, so it has no use for the id.
    return {k: v for k, v in data.items() if k not in ("confirmation_id", "next_step")}


def _short(dish: dict[str, Any]) -> dict[str, Any]:
    return {key: dish[key] for key in _DISH_KEYS}


def dishes_in(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Every full dish record in a result, for the cards on the website."""
    return [
        *(d for r in data.get("restaurants", []) for d in r["top_dishes"]),
        *data.get("dishes", []),
        *data.get("alternatives", []),
        *([data["nearest_above_price"]] if data.get("nearest_above_price") else []),
    ]
