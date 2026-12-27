"""Orders after they are placed: status, tracking and cancelling."""

import asyncio
import math
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import transaction
from app.errors import Refusal
from app.models import Order, OrderItem, Restaurant
from app.schemas import OrderLine, OrderResult

ACCEPTED_AFTER = 1
PREPARING_AFTER = 2
FINISHED = ("DELIVERED", "CANCELLED")
LOOK_EVERY = 3  # seconds, while someone is watching an order


def minutes_since_placed(order: Order, now: datetime) -> float:
    return (now - order.placed_at).total_seconds() / 60 * settings.sim_speed


def status_of(order: Order, now: datetime) -> str:
    """The order simulator. Status follows from the time, so no background job has to run
    and nothing is lost when the server restarts or sleeps."""
    if order.cancelled_at is not None:
        return "CANCELLED"
    elapsed = minutes_since_placed(order, now)
    if elapsed < ACCEPTED_AFTER:
        return "PLACED"
    if elapsed < PREPARING_AFTER:
        return "ACCEPTED"
    if elapsed < order.prep_minutes:
        return "PREPARING"
    if elapsed < order.prep_minutes + order.travel_minutes:
        return "OUT_FOR_DELIVERY"
    return "DELIVERED"


def can_cancel(order: Order, now: datetime) -> bool:
    return status_of(order, now) in ("PLACED", "ACCEPTED")


async def track_order(user_id: int, order_id: str) -> OrderResult:
    async with transaction() as db:
        return await describe(db, await _own_order(db, user_id, order_id))


async def follow(user_id: int, order_id: str) -> AsyncIterator[OrderResult]:
    """The order now, then again after every change, until it is delivered or cancelled."""
    shown = None
    while True:
        order = await track_order(user_id, order_id)
        if (order.status, order.minutes_left) != shown:
            shown = (order.status, order.minutes_left)
            yield order
        if order.status in FINISHED:
            return
        await asyncio.sleep(LOOK_EVERY)


async def list_orders(user_id: int, limit: int = 20) -> list[OrderResult]:
    """Newest first."""
    async with transaction() as db:
        found = await db.scalars(
            select(Order)
            .where(Order.user_id == user_id)
            .order_by(Order.placed_at.desc())
            .limit(limit)
        )
        return [await describe(db, order) for order in found.all()]


async def cancel_order(user_id: int, order_id: str) -> OrderResult:
    async with transaction() as db:
        order = await _own_order(db, user_id, order_id, lock=True)
        now = datetime.now(UTC)
        if order.cancelled_at is None:  # cancelling twice is harmless
            if not can_cancel(order, now):
                raise Refusal(
                    "too_late_to_cancel",
                    f"This order is already {status_of(order, now)}. "
                    "It can be cancelled only before the kitchen starts.",
                )
            order.cancelled_at = now
        return await describe(db, order)


async def _own_order(db: AsyncSession, user_id: int, order_id: str, lock: bool = False) -> Order:
    """Someone else's order gets the same answer as one that does not exist."""
    statement = select(Order).where(Order.id == order_id.strip(), Order.user_id == user_id)
    order = await db.scalar(statement.with_for_update() if lock else statement)
    if order is None:
        raise Refusal("order_not_found", "You have no order with that id.")
    return order


async def describe(db: AsyncSession, order: Order) -> OrderResult:
    now = datetime.now(UTC)
    restaurant = await db.get_one(Restaurant, order.restaurant_id)
    items = await db.scalars(select(OrderItem).where(OrderItem.order_id == order.id))
    left = order.prep_minutes + order.travel_minutes - minutes_since_placed(order, now)
    return OrderResult(
        order_id=order.id,
        status=status_of(order, now),
        restaurant_name=restaurant.name,
        items=[
            OrderLine(dish_id=i.dish_id, name=i.name, price=i.price, quantity=i.quantity)
            for i in items
        ],
        total=order.total,
        address=order.address,
        placed_at=order.placed_at,
        minutes_left=0 if order.cancelled_at else max(0, math.ceil(left)),
        can_cancel=can_cancel(order, now),
    )
