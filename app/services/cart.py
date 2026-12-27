"""The cart. One restaurant at a time, and every change bumps `version`."""

from dataclasses import dataclass

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager

from app import rules
from app.db import transaction
from app.errors import Refusal
from app.models import Cart, CartItem, Dish, User
from app.schemas import CartLine, CartResult, Guest
from app.services.catalog import (
    avoided_allergens,
    safe_alternatives,
    shared_diet,
    travel_minutes,
)


@dataclass
class OpenCart:
    """A user's locked cart with everything needed to price and check it."""

    user: User
    cart: Cart
    lines: list[tuple[Dish, int]]  # (dish, quantity)

    @property
    def items_total(self) -> int:
        return sum(dish.price * quantity for dish, quantity in self.lines)

    @property
    def total(self) -> int:
        return self.items_total + rules.DELIVERY_FEE if self.lines else 0

    @property
    def priced_lines(self) -> list[list[str | int]]:
        """What the bill shows, line by line. An approval counts only for exactly this."""
        return [[dish.id, dish.name, dish.price, quantity] for dish, quantity in self.lines]

    def over_cap(self) -> str:
        """The sum, so the user can see why the cart is over the limit they set."""
        cap = self.cart.max_total or 0
        return (
            f"₹{self.items_total} + ₹{rules.DELIVERY_FEE} delivery = ₹{self.total}, "
            f"which is ₹{self.total - cap} above the ₹{cap} limit for this order"
        )

    @property
    def avoid(self) -> set[str]:
        return avoided_allergens(self.user, self.cart)

    @property
    def diet(self) -> str:
        return shared_diet(self.user, self.cart)

    @property
    def share(self) -> int | None:
        """Rounded up, so that the shares always cover the bill."""
        people = len(self.cart.guests) + 1
        return -(-self.total // people) if people > 1 and self.lines else None


async def open_cart(db: AsyncSession, user_id: int) -> OpenCart:
    """Lock the cart row first, then read. Two requests for one user therefore take turns."""
    cart = await db.get_one(Cart, user_id, with_for_update=True)
    user = await db.get_one(User, user_id)
    rows = await db.execute(
        select(Dish, CartItem.quantity)
        .join(CartItem, CartItem.dish_id == Dish.id)
        .join(Dish.restaurant)
        .options(contains_eager(Dish.restaurant))
        .where(CartItem.user_id == user_id)
        .order_by(Dish.id)
    )
    return OpenCart(user, cart, [(dish, quantity) for dish, quantity in rows])


def describe(open_: OpenCart) -> CartResult:
    user, cart, lines = open_.user, open_.cart, open_.lines
    restaurant = lines[0][0].restaurant if lines else None
    warnings = []
    if restaurant:
        if unknown := rules.unverifiable(open_.avoid):
            warnings.append(rules.allergen_warning(unknown))
        if not restaurant.is_open:
            warnings.append(f"{restaurant.name} is closed and cannot take orders.")
        if restaurant.city != user.city:
            warnings.append(
                f"{restaurant.name} is in {restaurant.city} but your address is in {user.city}. "
                f"The delivery time shown is for {restaurant.city}."
            )
        if cart.max_total is not None and open_.total > cart.max_total:
            warnings.append(f"{open_.over_cap()}.")
        for dish, _ in lines:
            if problem := rules.why_unsafe(dish, open_.diet, open_.avoid):
                warnings.append(f"{problem[1]}. Remove it before ordering.")
    return CartResult(
        restaurant_id=restaurant.id if restaurant else None,
        restaurant_name=restaurant.name if restaurant else None,
        items=[
            CartLine(
                dish_id=dish.id,
                name=dish.name,
                price=dish.price,
                quantity=quantity,
                line_total=dish.price * quantity,
                spice_level=dish.spice_level,
            )
            for dish, quantity in lines
        ],
        items_total=open_.items_total,
        delivery_fee=rules.DELIVERY_FEE if lines else 0,
        total=open_.total,
        eta_minutes=sum(delivery_times(open_)) if lines else None,
        max_total=cart.max_total,
        exclude_allergens=cart.exclude_allergens,
        guests=[Guest(**guest) for guest in cart.guests],
        share_per_person=open_.share,
        warnings=warnings,
    )


def delivery_times(open_: OpenCart) -> tuple[int, int]:
    """(prep, travel) minutes. Dishes cook side by side, so the slowest one decides."""
    prep = max(dish.prep_minutes for dish, _ in open_.lines)
    return prep, travel_minutes(open_.user, open_.lines[0][0].restaurant)


async def view_cart(user_id: int) -> CartResult:
    async with transaction() as db:
        return describe(await open_cart(db, user_id))


async def save_limits(
    user_id: int, exclude_allergens: list[str] | None = None, max_total: int | None = None
) -> None:
    """Remember limits the user gave for this order.

    This commits on its own, before the rest of the request. If the dish is then refused, the
    limit still stands, so a second try that forgets to repeat "no peanuts" is refused too.
    """
    new = rules.normalise_allergens(exclude_allergens or [])
    if not new and max_total is None:
        return
    async with transaction() as db:
        apply_limits(await db.get_one(Cart, user_id, with_for_update=True), new, max_total)


def apply_limits(cart: Cart, new: set[str], max_total: int | None) -> None:
    """Limits last until an order is placed. A cap changes only when a new one is given."""
    if max_total is not None:
        cart.max_total = max_total
    if not new <= set(cart.exclude_allergens):
        cart.exclude_allergens = sorted(new | set(cart.exclude_allergens))
        cart.version += 1


async def add_guest(
    user_id: int, person: str = "", diet: str = "nonveg", allergens: list[str] | None = None
) -> CartResult:
    """Someone else will eat from this order, so every dish must now be safe for them too.

    A guest can only make the order stricter. Naming the same person again adds to what we know
    about them. To remove one, the user clears the cart on the website: an assistant must not be
    able to drop somebody's allergy.
    """
    diet = rules.normalise_diet(diet)
    avoid = rules.normalise_allergens(allergens or [])
    async with transaction() as db:
        open_ = await open_cart(db, user_id)
        cart = open_.cart
        guests = {guest["person"].lower(): guest for guest in cart.guests}
        numbers = range(1, len(guests) + 2)
        unused = next(n for n in numbers if f"guest {n}" not in guests)
        person = " ".join(person.split()) or f"Guest {unused}"
        known = guests.get(person.lower(), {"person": person, "diet": diet, "allergens": []})
        guests[person.lower()] = {
            "person": known["person"],
            "diet": rules.strictest_diet([known["diet"], diet]),
            "allergens": sorted(avoid | set(known["allergens"])),
        }
        if len(guests) > rules.MAX_GUESTS:
            raise Refusal("too_many_guests", f"At most {rules.MAX_GUESTS} guests in one order.")
        if (changed := list(guests.values())) != cart.guests:
            cart.guests = changed
            cart.version += 1  # a preview from before this guest no longer counts
        await db.flush()
        return describe(await open_cart(db, user_id))


async def clear_cart(user_id: int) -> CartResult:
    """Start over: no dishes and no limits for this order. Profile allergens are not touched.

    Only the website offers this, as a button. No tool does, so an assistant can never drop a
    limit that its user set.
    """
    async with transaction() as db:
        cart = (await open_cart(db, user_id)).cart
        await db.execute(delete(CartItem).where(CartItem.user_id == user_id))
        cart.restaurant_id = None
        cart.max_total = None
        cart.exclude_allergens = []
        cart.guests = []
        cart.version += 1
        await db.flush()
        return describe(await open_cart(db, user_id))


async def add_to_cart(
    user_id: int,
    dish_id: str,
    quantity: int | None = None,
    mode: str = "add",
    replace_dish_id: str | None = None,
    exclude_allergens: list[str] | None = None,
    max_total: int | None = None,
    restaurant_id: str | None = None,
) -> CartResult:
    """Add a dish, set its quantity (0 removes it), or swap it for another one."""
    dish_id = dish_id.strip().upper()
    await save_limits(user_id, exclude_allergens, max_total)

    async with transaction() as db:
        open_ = await open_cart(db, user_id)
        cart = open_.cart
        # Again, in case another request placed an order, which clears limits, in between.
        apply_limits(cart, rules.normalise_allergens(exclude_allergens or []), max_total)
        quantities = {dish.id: count for dish, count in open_.lines}

        if replace_dish_id:
            replaced = quantities.pop(replace_dish_id.strip().upper(), None)
            if replaced is None:
                raise Refusal("not_in_cart", f"{replace_dish_id} is not in the cart to replace.")
            quantity = replaced if quantity is None else quantity
        quantity = 1 if quantity is None else quantity

        if quantity == 0:
            if mode != "set" or replace_dish_id:
                raise Refusal("invalid_quantity", "To remove a dish use mode 'set', quantity 0.")
            if dish_id not in quantities:
                raise Refusal("not_in_cart", f"{dish_id} is not in the cart.")
            del quantities[dish_id]
        else:
            dish = await _sellable_dish(db, dish_id, open_)
            if restaurant_id and restaurant_id.strip().lower() not in (
                dish.restaurant_id.lower(),
                dish.restaurant.name.lower(),
            ):
                raise Refusal(
                    "dish_not_found",
                    f"{dish_id} is not sold by {restaurant_id} but by {dish.restaurant_id}.",
                )
            if quantities and dish.restaurant_id != cart.restaurant_id:
                raise Refusal(
                    "different_restaurant",
                    f"The cart holds dishes from {open_.lines[0][0].restaurant.name}. An order is "
                    "from one restaurant: remove those first (mode 'set', quantity 0).",
                )
            new_quantity = quantity + (quantities.get(dish_id, 0) if mode == "add" else 0)
            if new_quantity > rules.MAX_QUANTITY:
                raise Refusal("quantity_limit", f"At most {rules.MAX_QUANTITY} of one dish.")
            quantities[dish_id] = new_quantity
            cart.restaurant_id = dish.restaurant_id

        await db.execute(delete(CartItem).where(CartItem.user_id == user_id))
        if quantities:
            await db.execute(
                insert(CartItem),
                [{"user_id": user_id, "dish_id": d, "quantity": q} for d, q in quantities.items()],
            )
        cart.version += 1
        await db.flush()
        return describe(await open_cart(db, user_id))


async def _sellable_dish(db: AsyncSession, dish_id: str, open_: OpenCart) -> Dish:
    dish = await db.scalar(
        select(Dish)
        .join(Dish.restaurant)
        .options(contains_eager(Dish.restaurant))
        .where(Dish.id == dish_id)
    )
    if dish is None:
        raise Refusal("dish_not_found", f"There is no dish {dish_id}.")
    problem = rules.why_unsafe(dish, open_.diet, open_.avoid)
    if problem is None and not dish.restaurant.is_open:
        problem = "restaurant_closed", f"{dish.restaurant.name} is closed and cannot take orders"
    if problem:
        alternatives = await safe_alternatives(db, dish, open_.user, open_.diet, open_.avoid)
        raise Refusal(problem[0], f"{problem[1]}.", alternatives)
    return dish
