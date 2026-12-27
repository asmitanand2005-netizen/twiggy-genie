"""Preference memory: "your usual", worked out from past orders. Nothing extra is stored."""

from collections import Counter

from app import rules
from app.db import transaction
from app.models import Cart, Dish, User
from app.schemas import OrderResult, Usual
from app.services import catalog, orders

LOOK_BACK = 20
ENOUGH = 2  # one order is not a habit

Basket = tuple[tuple[str, int], ...]  # (dish_id, quantity)


def _basket(order: OrderResult) -> Basket:
    return tuple(sorted((item.dish_id, item.quantity) for item in order.items))


def most_repeated(past: list[OrderResult]) -> Usual | None:
    """The same dishes, in the same quantities, at least twice. The newest wins a tie."""
    kept = [order for order in past if order.status != "CANCELLED"]
    for basket, times in Counter(map(_basket, kept)).most_common(1):
        if times >= ENOUGH:
            order = next(order for order in kept if _basket(order) == basket)
            return Usual(restaurant_name=order.restaurant_name, items=order.items, times=times)
    return None


async def find(user_id: int) -> Usual | None:
    """Their usual, if they can still order it: an allergy or a guest may be new."""
    usual = most_repeated(await orders.list_orders(user_id, limit=LOOK_BACK))
    if usual is None:
        return None
    async with transaction() as db:
        user, cart = await db.get_one(User, user_id), await db.get_one(Cart, user_id)
        ids = [item.dish_id for item in usual.items]
        dishes = await catalog.dishes_of(db, Dish.id.in_(ids))
        avoid, diet = catalog.avoided_allergens(user, cart), catalog.shared_diet(user, cart)
        possible = all(
            dish.restaurant.is_open
            and dish.restaurant.city == user.city
            and not rules.why_unsafe(dish, diet, avoid)
            for dish in dishes
        )
    return usual if possible else None
