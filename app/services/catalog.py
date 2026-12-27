"""Searching restaurants and reading menus. Only dishes that are safe for the user come back."""

from collections import Counter
from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager

from app import geo, rules
from app.db import transaction
from app.errors import Refusal
from app.models import Cart, Dish, Restaurant, User
from app.schemas import (
    DishInfo,
    MenuResult,
    RestaurantInfo,
    RestaurantMatch,
    SearchResult,
)
from app.services.query import content_words, matches, read

TOP_DISHES = 5


def avoided_allergens(user: User, cart: Cart, extra: list[str] | None = None) -> set[str]:
    """Profile allergens plus this order's and every guest's. An order never removes any."""
    extras = rules.normalise_allergens(extra or [])
    guests = {allergen for guest in cart.guests for allergen in guest["allergens"]}
    return set(user.allergens) | set(cart.exclude_allergens) | guests | extras


def shared_diet(user: User, cart: Cart) -> str:
    """People share an order, so every dish must fit the strictest diet among them."""
    return rules.strictest_diet([user.diet, *(guest["diet"] for guest in cart.guests)])


def travel_minutes(user: User, restaurant: Restaurant) -> int:
    """To the user's address, or to the restaurant's own city centre if they live elsewhere."""
    same_city = user.city == restaurant.city
    end = (user.lat, user.lng) if same_city else geo.CITY_CENTRES[restaurant.city]
    return geo.travel_minutes((restaurant.lat, restaurant.lng), end)


def dish_info(dish: Dish, user: User) -> DishInfo:
    return DishInfo(
        dish_id=dish.id,
        name=dish.name,
        restaurant_id=dish.restaurant_id,
        restaurant_name=dish.restaurant.name,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=dish.allergens,
        price=dish.price,
        rating=dish.rating,
        eta_minutes=dish.prep_minutes + travel_minutes(user, dish.restaurant),
    )


def restaurant_fields(restaurant: Restaurant) -> dict[str, object]:
    description, filtered = rules.clean_description(restaurant.description)
    return {
        "restaurant_id": restaurant.id,
        "name": restaurant.name,
        "city": restaurant.city,
        "cuisine": restaurant.cuisine,
        "rating": restaurant.rating,
        "price_band": restaurant.price_band,
        "open_hours": restaurant.open_hours,
        "is_open": restaurant.is_open,
        "description": description,
        "description_filtered": filtered,
    }


def _is_wanted(choices: list[list[str]], dish: Dish) -> bool:
    """The words describe the dish ("chinese noodles") or name its restaurant ("spice house").

    The two are mixed only if the restaurant's full name is there ("veg biryani masala house 60"),
    or "masala dosa" would find a Crab Masala at Dosa Cafe. One word alone never means a
    restaurant, or "dosa" would find everything Dosa Cafe sells.
    """
    described = f"{dish.name} {dish.restaurant.cuisine}"
    full_name = content_words(dish.restaurant.name)
    return not choices or any(
        matches(words, described)
        or (len(words) > 1 and matches(words, dish.restaurant.name))
        or words == [dish.restaurant_id.lower()]
        or (set(full_name) <= set(words) and matches(_without(words, full_name), described))
        for words in choices
    )


def _without(words: list[str], taken: list[str]) -> list[str]:
    return [word for word in words if word not in taken]


def _is_named(choices: list[list[str]], restaurant: Restaurant) -> bool:
    """By id, by full name anywhere in the words, or by most of its name."""
    full_name = set(content_words(restaurant.name))
    return any(
        restaurant.id.lower() in words
        or full_name <= set(words)
        or (len(words) > 1 and matches(words, restaurant.name))
        for words in choices
    )


def _sounds_like(choices: list[list[str]], restaurant: Restaurant) -> bool:
    """'Spice House 7' does not exist, but Spice Kitchen 79 does."""
    return any(len(words) > 1 and matches(words[:1], restaurant.name) for words in choices)


def _stricter(a: float | None, b: float | None, pick: Callable[..., float]) -> float | None:
    """Combine a filter given as an argument with the same one read from the query."""
    given = [value for value in (a, b) if value is not None]
    return pick(given) if given else None


async def search_restaurants(
    user_id: int,
    *,
    query: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    veg: bool | None = None,
    exclude_allergens: list[str] | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    limit: int = 10,
) -> SearchResult:
    asked = read(query or "")
    veg_type = "veg" if veg else asked.veg_type
    max_price = _stricter(max_price, asked.max_price, min)
    max_eta_minutes = _stricter(max_eta_minutes, asked.max_eta_minutes, min)
    min_spice = _stricter(min_spice, asked.min_spice, max)
    max_spice = _stricter(max_spice, asked.max_spice, min)
    exclude = [*(exclude_allergens or []), *asked.exclude_allergens]
    cuisine_words = content_words(cuisine or "")

    async with transaction() as db:
        user, cart = await db.get_one(User, user_id), await db.get_one(Cart, user_id)
        city = geo.normalise_city(city) if city else user.city
        avoid, diet = avoided_allergens(user, cart, exclude), shared_diet(user, cart)

        # Plain filters run in SQL. Safety runs in Python so that rules.py stays the only copy.
        statement = (
            select(Dish)
            .join(Dish.restaurant)
            .options(contains_eager(Dish.restaurant))
            .where(Restaurant.city == city, Restaurant.is_open)
            .order_by(Dish.rating.desc(), Dish.id)
        )
        if asked.jain:
            statement = statement.where(Dish.jain_friendly)
        if veg_type:
            statement = statement.where(Dish.veg_type == veg_type)
        if min_rating is not None:
            statement = statement.where(Restaurant.rating >= min_rating)
        if min_spice is not None:
            statement = statement.where(Dish.spice_level >= min_spice)
        if max_spice is not None:
            statement = statement.where(Dish.spice_level <= max_spice)
        dishes = (await db.scalars(statement)).all()
        closed = await db.scalars(
            select(Restaurant).where(Restaurant.city == city, ~Restaurant.is_open)
        )
        named_but_closed = [r for r in closed if _is_named(asked.choices, r)]

    by_restaurant: dict[str, list[Dish]] = {}
    hidden: Counter[str] = Counter()
    too_dear: list[Dish] = []
    recognised = False
    for dish in dishes:
        if not matches(cuisine_words, dish.restaurant.cuisine):
            continue
        if not _is_wanted(asked.choices, dish):
            continue
        recognised = True
        eta = dish.prep_minutes + travel_minutes(user, dish.restaurant)
        if max_eta_minutes is not None and eta > max_eta_minutes:
            continue
        over_price = max_price is not None and dish.price > max_price
        if problem := rules.why_unsafe(dish, diet, avoid):
            hidden[problem[0]] += not over_price
            continue
        if over_price:
            too_dear.append(dish)
            continue
        by_restaurant.setdefault(dish.restaurant_id, []).append(dish)

    nearest = min(too_dear, key=lambda dish: dish.price, default=None)
    results = [
        RestaurantMatch(
            **restaurant_fields(found[0].restaurant),
            matching_dish_count=len(found),
            top_dishes=[dish_info(d, user) for d in found[:TOP_DISHES]],
        )
        for found in by_restaurant.values()
    ]
    results.sort(key=lambda m: (-m.rating, m.restaurant_id))
    warnings = _warnings(avoid)
    if not results and named_but_closed:
        names = ", ".join(f"{r.name} ({r.id})" for r in named_but_closed)
        warnings.append(
            f"{names} is closed and cannot take orders. Tell the user it is closed, then offer "
            "to look at open restaurants."
        )
    elif not recognised and (asked.choices or cuisine_words):
        searched = " / ".join(" ".join(words) for words in [*asked.choices, cuisine_words] if words)
        warnings.append(
            f"No open restaurant in {city} has '{searched}' within these limits. "
            "Try a simpler query, or other filters, before telling the user."
        )
        named = {d.restaurant.name for d in dishes if _sounds_like(asked.choices, d.restaurant)}
        if named:
            warnings.append(
                f"Restaurants with a similar name: {', '.join(sorted(named))}. "
                "Ask the user before using one."
            )
    elif not results and not hidden.total() and nearest:
        warnings.append(
            f"Nothing safe costs ₹{max_price} or less. The cheapest that fits the rest is "
            "nearest_above_price. Tell the user its price. Add it only if they agree."
        )
    elif not results and not hidden.total():
        warnings.append("Nothing matches. Tell the user, and offer to relax one of their limits.")
    if hidden.total():
        warnings.append(
            f"{hidden.total()} matching dishes were left out as unsafe for this user: "
            f"{hidden['allergen_conflict']} for allergens, {hidden['diet_conflict']} for diet."
            + (
                ""
                if results
                else " Give the user that reason. Do not say they do not exist. Never offer them."
            )
        )
    return SearchResult(
        city=city,
        count=len(results),
        restaurants=results[:limit],
        nearest_above_price=dish_info(nearest, user) if nearest and not results else None,
        closed_restaurants=[] if results else [r.name for r in named_but_closed],
        warnings=warnings,
    )


async def get_menu(user_id: int, restaurant_id: str) -> MenuResult:
    async with transaction() as db:
        user, cart = await db.get_one(User, user_id), await db.get_one(Cart, user_id)
        restaurant = await db.get(Restaurant, restaurant_id.strip().upper())
        if restaurant is None:  # many assistants send the name
            named = func.lower(Restaurant.name) == restaurant_id.strip().lower()
            restaurant = await db.scalar(select(Restaurant).where(named))
        if restaurant is None:
            raise Refusal("restaurant_not_found", f"There is no restaurant {restaurant_id}.")
        dishes = await dishes_of(db, Dish.restaurant_id == restaurant.id)

    avoid, diet = avoided_allergens(user, cart), shared_diet(user, cart)
    safe: list[Dish] = []
    hidden: Counter[str] = Counter()
    for dish in dishes:
        if problem := rules.why_unsafe(dish, diet, avoid):
            hidden[problem[0]] += 1
        else:
            safe.append(dish)
    warnings = _warnings(avoid)
    if not restaurant.is_open:
        warnings.append(f"{restaurant.name} is closed and cannot take orders.")
    return MenuResult(
        restaurant=RestaurantInfo(**restaurant_fields(restaurant)),
        dishes=[dish_info(d, user) for d in safe],
        hidden_dish_count=hidden.total(),
        hidden_reasons=dict(hidden),
        warnings=warnings,
    )


async def dishes_of(db: AsyncSession, *conditions: object) -> list[Dish]:
    """Dishes with their restaurants, best rated first."""
    statement = (
        select(Dish)
        .join(Dish.restaurant)
        .options(contains_eager(Dish.restaurant))
        .where(*conditions)
        .order_by(Dish.rating.desc(), Dish.id)
    )
    return list((await db.scalars(statement)).all())


async def safe_alternatives(
    db: AsyncSession, dish: Dish, user: User, diet: str, avoid: set[str]
) -> list[DishInfo]:
    """Up to three dishes to offer instead: same restaurant first, then similar ones nearby."""
    city = dish.restaurant.city
    candidates = await dishes_of(db, Restaurant.city == city, Restaurant.is_open)
    wanted = set(rules.simplify(dish.name).split())

    def closeness(other: Dish) -> tuple[bool, bool, int, float]:
        shared = len(wanted & set(rules.simplify(other.name).split()))
        return (
            other.restaurant_id != dish.restaurant_id,
            other.restaurant.cuisine != dish.restaurant.cuisine,
            -shared,
            -other.rating,
        )

    safe = [d for d in candidates if d.id != dish.id and not rules.why_unsafe(d, diet, avoid)]
    return [dish_info(d, user) for d in sorted(safe, key=closeness)[:3]]


def _warnings(avoid: set[str]) -> list[str]:
    unknown = rules.unverifiable(avoid)
    return [rules.allergen_warning(unknown)] if unknown else []
