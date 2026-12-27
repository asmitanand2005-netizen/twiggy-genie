"""Restaurants, cart and orders for the website. The same service functions as the MCP tools."""

from collections.abc import AsyncIterator
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.auth import CurrentUser
from app.inputs import Allergens, PersonName, Rupees
from app.schemas import (
    CartResult,
    Ideas,
    MenuResult,
    OrderResult,
    PlaceOrderResult,
    PreviewResult,
    SearchResult,
)
from app.services import cart, catalog, checkout, ideas, orders

router = APIRouter(prefix="/api", tags=["shop"])


class SearchFilters(BaseModel):
    model_config = {"extra": "forbid"}  # a misspelled filter must not be ignored

    query: str | None = None
    city: str | None = None
    cuisine: str | None = None
    veg: bool | None = None
    exclude_allergens: list[str] | None = None
    max_price: Annotated[int | None, Field(ge=1)] = None
    min_rating: Annotated[float | None, Field(ge=0, le=5)] = None
    max_eta_minutes: Annotated[int | None, Field(ge=1)] = None
    min_spice: Annotated[int | None, Field(ge=0, le=5)] = None
    max_spice: Annotated[int | None, Field(ge=0, le=5)] = None
    limit: Annotated[int, Field(ge=1, le=100)] = 10


class CartChange(BaseModel):
    dish_id: str
    quantity: Annotated[int | None, Field(ge=0, le=20)] = None
    mode: Literal["add", "set"] = "add"
    replace_dish_id: str | None = None
    exclude_allergens: Allergens | None = None
    max_total: Rupees | None = None


class GuestInput(BaseModel):
    person: PersonName = ""
    diet: str = "nonveg"
    allergens: Allergens | None = None


class PreviewInput(BaseModel):
    max_total: Rupees | None = None
    exclude_allergens: Allergens | None = None


class PlaceInput(BaseModel):
    confirmation_id: str


@router.get("/ideas")
async def suggestions(user_id: CurrentUser) -> Ideas:
    return await ideas.suggest(user_id)


@router.get("/restaurants")
async def search(user_id: CurrentUser, filters: Annotated[SearchFilters, Query()]) -> SearchResult:
    return await catalog.search_restaurants(user_id, **filters.model_dump())


@router.get("/restaurants/{restaurant_id}/menu")
async def menu(user_id: CurrentUser, restaurant_id: str) -> MenuResult:
    return await catalog.get_menu(user_id, restaurant_id)


@router.get("/cart")
async def view_cart(user_id: CurrentUser) -> CartResult:
    return await cart.view_cart(user_id)


@router.post("/cart")
async def change_cart(user_id: CurrentUser, change: CartChange) -> CartResult:
    return await cart.add_to_cart(user_id, **change.model_dump())


@router.post("/cart/guests")
async def add_guest(user_id: CurrentUser, guest: GuestInput) -> CartResult:
    return await cart.add_guest(user_id, **guest.model_dump())


@router.delete("/cart")
async def clear_cart(user_id: CurrentUser) -> CartResult:
    return await cart.clear_cart(user_id)


@router.post("/orders/preview")
async def preview(user_id: CurrentUser, limits: PreviewInput) -> PreviewResult:
    return await checkout.preview_order(user_id, limits.max_total, limits.exclude_allergens)


@router.post("/orders")
async def place(user_id: CurrentUser, body: PlaceInput) -> PlaceOrderResult:
    return await checkout.place_order(user_id, body.confirmation_id)


@router.get("/orders")
async def list_orders(user_id: CurrentUser) -> list[OrderResult]:
    return await orders.list_orders(user_id)


@router.get("/orders/{order_id}")
async def track(user_id: CurrentUser, order_id: str) -> OrderResult:
    return await orders.track_order(user_id, order_id)


@router.get("/orders/{order_id}/events")
async def follow(user_id: CurrentUser, order_id: str) -> StreamingResponse:
    """Server-sent events: the site pushes each change of status into the chat."""
    await orders.track_order(user_id, order_id)  # a wrong id is a normal error, not a stream

    async def stream() -> AsyncIterator[str]:
        async for order in orders.follow(user_id, order_id):
            yield f"data: {order.model_dump_json()}\n\n"

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)


@router.post("/orders/{order_id}/cancel")
async def cancel(user_id: CurrentUser, order_id: str) -> OrderResult:
    return await orders.cancel_order(user_id, order_id)
