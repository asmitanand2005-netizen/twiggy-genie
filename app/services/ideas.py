"""What to suggest on an empty chat: ideas that suit the hour and the weather."""

from datetime import datetime, timedelta, timezone
from typing import Any

from app.schemas import Ideas, Weather
from app.services import catalog, users, usual, weather

INDIA = timezone(timedelta(hours=5, minutes=30))
SHOWN = 3

# What the button says, and the search that proves this user can order it.
Idea = tuple[str, dict[str, Any]]
# For any time. The last two fill in where a city lacks a cuisine.
ALWAYS: list[Idea] = [
    ("A dessert under ₹200", {"cuisine": "Desserts", "max_price": 180}),
    ("Something spicy under ₹300", {"min_spice": 3, "max_price": 280}),
    ("Something mild under ₹300", {"max_spice": 1, "max_price": 280}),
]


def for_hour(hour: int) -> list[Idea]:
    """Several, because no city has every cuisine."""
    if 5 <= hour < 11:
        return [
            ("A South Indian breakfast", {"cuisine": "South Indian"}),
            ("A healthy breakfast", {"cuisine": "Healthy"}),
            ("North Indian breakfast under ₹300", {"cuisine": "North Indian", "max_price": 280}),
        ]
    if 11 <= hour < 16:
        return [
            ("A biryani for lunch", {"cuisine": "Biryani"}),
            ("A healthy lunch", {"cuisine": "Healthy"}),
            ("A North Indian lunch", {"cuisine": "North Indian"}),
        ]
    if 16 <= hour < 19:
        return [
            ("Street food for the evening", {"cuisine": "Street Food"}),
            ("A South Indian snack", {"cuisine": "South Indian"}),
        ]
    return [
        ("A North Indian dinner", {"cuisine": "North Indian"}),
        ("A Chinese dinner, nice and spicy", {"cuisine": "Chinese", "min_spice": 3}),
        ("A biryani for dinner", {"cuisine": "Biryani"}),
    ]


def for_weather(now: Weather) -> list[Idea]:
    if now.sky in ("rainy", "stormy"):
        return [("Spicy street food for a rainy day", {"cuisine": "Street Food", "min_spice": 3})]
    if now.celsius >= 32:
        light = {"cuisine": "Healthy", "max_spice": 1}
        return [("Something healthy and mild for the heat", light)]
    if now.celsius <= 18:
        return [("A spicy biryani for the cold", {"cuisine": "Biryani", "min_spice": 3})]
    return []


async def suggest(user_id: int) -> Ideas:
    """Only ideas with a match that is open and safe for this user."""
    city = (await users.get_profile(user_id)).city
    now = await weather.now_in(city)
    wanted = [*(for_weather(now) if now else []), *for_hour(datetime.now(INDIA).hour), *ALWAYS]
    habit = await usual.find(user_id)
    good = [f"My usual from {habit.restaurant_name}"] if habit else []
    for text, filters in wanted:
        if len(good) < SHOWN:
            found = await catalog.search_restaurants(user_id, **filters, limit=1)
            if found.count:
                good.append(text)
    return Ideas(weather=now, ideas=good)
