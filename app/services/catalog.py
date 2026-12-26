"""Searching restaurants and reading menus. Only dishes that are safe for the user come back."""

from collections import Counter

from sqlalchemy import select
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

TOP_DISHES = 5
SPICY, MILD = 3, 1

# Words people type that describe no particular dish.
_FILLER = set(
    "a an and any breakfast dinner dish eat food for from good i in item light lunch me meal "
    "my nice of or order please restaurant snack some something the to want with".split()
)
# Words that mean a filter, because no dish has them in its name.
_FILTER_WORDS = {"spicy", "hot", "mild", "veg", "vegetarian", "jain"}


def avoided_allergens(user: User, cart: Cart, extra: list[str] | None = None) -> set[str]:
    """Profile allergens plus this order's. An order can add to the profile, never remove."""
    extras = rules.normalise_allergens(extra or [])
    return set(user.allergens) | set(cart.exclude_allergens) | extras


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


def _matches(words: list[str], dish: Dish) -> bool:
    """The words describe the dish ("chinese noodles") or name its restaurant ("spice house").

    The two are never mixed, or "masala dosa" would find a Crab Masala at Dosa Cafe. One word
    alone never means a restaurant, or "dosa" would find everything Dosa Cafe sells.
    """

    def all_in(text: str) -> bool:
        names = rules.simplify(text).split()
        return all(any(name.startswith(word) for name in names) for word in words)

    return all_in(f"{dish.name} {dish.restaurant.cuisine}") or (
        len(words) > 1 and all_in(dish.restaurant.name)
    )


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
    words = [w for w in rules.simplify(query or "").split() if w not in _FILLER]
    if {"spicy", "hot"} & set(words) and min_spice is None:
        min_spice = SPICY
    if "mild" in words and max_spice is None:
        max_spice = MILD
    if {"veg", "vegetarian"} & set(words):
        veg = True
    jain_only = "jain" in words
    words = [w for w in words if w not in _FILTER_WORDS]

    async with transaction() as db:
        user, cart = await db.get_one(User, user_id), await db.get_one(Cart, user_id)
        city = geo.normalise_city(city) if city else user.city
        avoid = avoided_allergens(user, cart, exclude_allergens)

        # Plain filters run in SQL. Safety runs in Python so that rules.py stays the only copy.
        statement = (
            select(Dish)
            .join(Dish.restaurant)
            .options(contains_eager(Dish.restaurant))
            .where(Restaurant.city == city, Restaurant.is_open)
            .order_by(Dish.rating.desc(), Dish.id)
        )
        if jain_only:
            statement = statement.where(Dish.jain_friendly)
        if veg:
            statement = statement.where(Dish.veg_type == "veg")
        if max_price is not None:
            statement = statement.where(Dish.price <= max_price)
        if min_rating is not None:
            statement = statement.where(Restaurant.rating >= min_rating)
        if min_spice is not None:
            statement = statement.where(Dish.spice_level >= min_spice)
        if max_spice is not None:
            statement = statement.where(Dish.spice_level <= max_spice)
        dishes = (await db.scalars(statement)).all()

    by_restaurant: dict[str, list[Dish]] = {}
    hidden: Counter[str] = Counter()
    wanted_cuisine = rules.simplify(cuisine or "")
    for dish in dishes:
        if wanted_cuisine not in rules.simplify(dish.restaurant.cuisine):
            continue
        if not _matches(words, dish):
            continue
        eta = dish.prep_minutes + travel_minutes(user, dish.restaurant)
        if max_eta_minutes is not None and eta > max_eta_minutes:
            continue
        if problem := rules.why_unsafe(dish, user.diet, avoid):
            hidden[problem[0]] += 1
            continue
        by_restaurant.setdefault(dish.restaurant_id, []).append(dish)

    matches = [
        RestaurantMatch(
            **restaurant_fields(found[0].restaurant),
            matching_dish_count=len(found),
            top_dishes=[dish_info(d, user) for d in found[:TOP_DISHES]],
        )
        for found in by_restaurant.values()
    ]
    matches.sort(key=lambda m: (-m.rating, m.restaurant_id))
    warnings = _warnings(avoid)
    if not matches:
        warnings.append("Nothing matches. Tell the user, and offer to relax one of their limits.")
    if hidden:
        warnings.append(
            f"{hidden.total()} matching dishes were left out as unsafe for this user: "
            f"{hidden['allergen_conflict']} for allergens, {hidden['diet_conflict']} for diet."
        )
    return SearchResult(
        city=city, count=len(matches), restaurants=matches[:limit], warnings=warnings
    )


async def get_menu(user_id: int, restaurant_id: str) -> MenuResult:
    async with transaction() as db:
        user, cart = await db.get_one(User, user_id), await db.get_one(Cart, user_id)
        restaurant = await db.get(Restaurant, restaurant_id.strip().upper())
        if restaurant is None:
            raise Refusal("restaurant_not_found", f"There is no restaurant {restaurant_id}.")
        dishes = await dishes_of(db, Dish.restaurant_id == restaurant.id)

    avoid = avoided_allergens(user, cart)
    safe: list[Dish] = []
    hidden: Counter[str] = Counter()
    for dish in dishes:
        if problem := rules.why_unsafe(dish, user.diet, avoid):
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
    db: AsyncSession, dish: Dish, user: User, avoid: set[str]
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

    safe = [d for d in candidates if d.id != dish.id and not rules.why_unsafe(d, user.diet, avoid)]
    return [dish_info(d, user) for d in sorted(safe, key=closeness)[:3]]


def _warnings(avoid: set[str]) -> list[str]:
    unknown = rules.unverifiable(avoid)
    return [rules.allergen_warning(unknown)] if unknown else []
