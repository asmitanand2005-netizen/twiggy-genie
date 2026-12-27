"""Preview and place. An order needs a confirmation id, and only preview_order makes those."""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select

from app import rules
from app.db import transaction
from app.errors import Refusal
from app.models import CartItem, Confirmation, Order, OrderItem
from app.schemas import PlaceOrderResult, PreviewResult
from app.services.cart import OpenCart, delivery_times, describe, open_cart, save_limits
from app.services.orders import status_of

CONFIRMATION_LIFETIME = timedelta(minutes=10)


def check_order(open_: OpenCart) -> None:
    """Everything that must hold to sell this cart. Runs at preview and again at place."""
    if not open_.lines:
        raise Refusal("cart_empty", "The cart is empty.")
    restaurant = open_.lines[0][0].restaurant
    if not restaurant.is_open:
        raise Refusal("restaurant_closed", f"{restaurant.name} is closed and cannot take orders.")
    for dish, _ in open_.lines:
        if problem := rules.why_unsafe(dish, open_.diet, open_.avoid):
            raise Refusal(problem[0], f"{problem[1]}. Remove it from the cart first.")
    cap = open_.cart.max_total
    if cap is not None and open_.total > cap:
        raise Refusal(
            "over_max_total",
            f"{open_.over_cap()}. "
            "Change the cart, or ask the user before sending a higher max_total.",
        )


def snapshot_of(open_: OpenCart, reasons: list[str]) -> dict[str, Any]:
    """Exactly what a first approval approves. If any of it changes, the approval is void."""
    return {
        "cart_version": open_.cart.version,
        "address": open_.user.address,
        "total": open_.total,
        "lines": open_.priced_lines,
        "reasons": reasons,
    }


def _reasons(open_: OpenCart) -> list[str]:
    return rules.second_confirmation_reasons(open_.total, open_.user.budget, open_.avoid)


async def preview_order(
    user_id: int, max_total: int | None = None, exclude_allergens: list[str] | None = None
) -> PreviewResult:
    # Saved even if this preview is then refused. A new allergen also bumps the cart version,
    # so a confirmation id from before the user mentioned it stops working.
    await save_limits(user_id, exclude_allergens, max_total)

    async with transaction() as db:
        open_ = await open_cart(db, user_id)
        check_order(open_)
        cart, user = open_.cart, open_.user
        reasons = _reasons(open_)
        now = datetime.now(UTC)
        stage, expires_at = 1, now + CONFIRMATION_LIFETIME
        if reasons and cart.first_approved_at is not None:
            approval_ends = cart.first_approved_at + CONFIRMATION_LIFETIME
            if now < approval_ends and cart.first_approval_snapshot == snapshot_of(open_, reasons):
                # The user has approved exactly this once. It cannot outlive that approval.
                stage, expires_at = 2, approval_ends

        confirmation = Confirmation(
            id=f"cnf_{secrets.token_urlsafe(18)}",
            user_id=user_id,
            cart_version=cart.version,
            total=open_.total,
            lines=open_.priced_lines,
            address=user.address,
            max_total=cart.max_total,
            reasons=reasons,
            stage=stage,
            expires_at=expires_at,
        )
        db.add(confirmation)

        if reasons and stage == 1:
            next_step = (
                "Show the user this preview and the reasons. After their yes, call place_order. "
                "That records a first approval only; a second preview and yes will follow."
            )
        elif stage == 2:
            next_step = "Show the reasons and ask again. After a new yes, call place_order."
        else:
            next_step = "Show the user this preview. Call place_order only after they say yes."
        return PreviewResult(
            **describe(open_).model_dump(),
            confirmation_id=confirmation.id,
            expires_at=expires_at,
            address=user.address,
            over_budget=user.budget is not None and open_.total > user.budget,
            unverified_allergen=bool(rules.unverifiable(open_.avoid)),
            requires_second_confirmation=bool(reasons),
            second_confirmation_reasons=reasons,
            confirmation_stage=stage,
            next_step=next_step,
        )


async def place_order(user_id: int, confirmation_id: str) -> PlaceOrderResult:
    """One transaction. Any refusal rolls it all back, so the confirmation id is not used up."""
    async with transaction() as db:
        open_ = await open_cart(db, user_id)  # locks, so two calls at once take turns
        cart, user = open_.cart, open_.user
        now = datetime.now(UTC)

        # Ownership first: another user's id looks the same as one that never existed.
        confirmation = await db.scalar(
            select(Confirmation).where(
                Confirmation.id == confirmation_id.strip(), Confirmation.user_id == user_id
            )
        )
        if confirmation is None:
            raise Refusal("confirmation_not_found", "No such confirmation id. Use preview_order.")
        if confirmation.order_id is not None:
            # A repeat of a call that worked, such as a network retry: same order, not a new one.
            return _placed(await db.get_one(Order, confirmation.order_id))
        if now >= confirmation.expires_at:
            raise Refusal("confirmation_expired", "This preview has expired. Preview again.")
        if confirmation.cart_version != cart.version:
            raise Refusal("cart_changed", "The cart changed after this preview. Preview again.")
        if confirmation.address != user.address:
            raise Refusal("address_changed", "Your address changed. Preview again.")
        check_order(open_)
        reasons = _reasons(open_)
        now_shown = (open_.total, open_.priced_lines, reasons)
        if now_shown != (confirmation.total, confirmation.lines, confirmation.reasons):
            raise Refusal("order_changed", "The order details changed. Preview again.")

        if reasons and confirmation.stage == 1:
            if confirmation.used_at is None:  # repeating the call must not extend the approval
                confirmation.used_at = now
                cart.first_approval_snapshot = snapshot_of(open_, reasons)
                cart.first_approved_at = now
            return PlaceOrderResult(
                ok=False,
                status="needs_second_confirmation",
                order_id=None,
                total=open_.total,
                eta_minutes=None,
                reasons=reasons,
                next_step="Nothing is ordered yet. Show the user the reasons, then call "
                "preview_order again and wait for a new yes.",
            )

        prep, travel = delivery_times(open_)
        order = Order(
            id=f"ord_{secrets.token_urlsafe(9)}",
            user_id=user_id,
            restaurant_id=open_.lines[0][0].restaurant_id,
            total=open_.total,
            address=user.address,
            prep_minutes=prep,
            travel_minutes=travel,
            placed_at=now,
        )
        db.add(order)
        await db.flush()
        db.add_all(
            OrderItem(
                order_id=order.id, dish_id=dish.id, name=dish.name, price=dish.price, quantity=count
            )
            for dish, count in open_.lines
        )
        confirmation.used_at = now
        confirmation.order_id = order.id

        await db.execute(delete(CartItem).where(CartItem.user_id == user_id))
        cart.restaurant_id = None
        cart.max_total = None
        cart.exclude_allergens = []
        cart.guests = []
        cart.first_approval_snapshot = None
        cart.first_approved_at = None
        cart.version += 1  # every other confirmation for this cart is now stale
        return _placed(order)


def _placed(order: Order) -> PlaceOrderResult:
    status = status_of(order, datetime.now(UTC))
    if status == "CANCELLED":
        next_step = "This order was cancelled. To order again, fill the cart and preview it."
    else:
        next_step = "The order is placed. Use track_order with this order_id to follow it."
    return PlaceOrderResult(
        ok=True,
        status=status,
        order_id=order.id,
        total=order.total,
        eta_minutes=order.prep_minutes + order.travel_minutes,
        reasons=[],
        next_step=next_step,
    )
