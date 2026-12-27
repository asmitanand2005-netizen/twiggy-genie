"""Ideas on an empty chat: they suit the hour and the weather, and this user can order them."""

import httpx
import pytest

from app.schemas import Weather
from app.services import ideas, weather


@pytest.mark.parametrize(
    ("code", "sky"), [(0, "clear"), (3, "cloudy"), (45, "foggy"), (61, "rainy"), (95, "stormy")]
)
def test_weather_codes(code, sky):
    assert weather.read(code, 24.6) == Weather(sky=sky, celsius=25)


def test_every_hour_has_ideas():
    assert all(len(ideas.for_hour(hour)) >= 2 for hour in range(24))


@pytest.mark.parametrize(
    ("sky", "celsius", "word"),
    [("rainy", 24, "rainy"), ("clear", 38, "heat"), ("clear", 12, "cold"), ("clear", 25, None)],
)
def test_weather_ideas(sky, celsius, word):
    found = ideas.for_weather(Weather(sky=sky, celsius=celsius))
    assert (word in found[0][0]) if word else found == []


@pytest.mark.local  # the test server's weather address does not answer
def test_ideas_without_weather(twiggy):
    user = twiggy.user(diet="veg", city="Pune")
    headers = {"Authorization": f"Bearer {user.token}"}
    reply = httpx.get(f"{user.url}/api/ideas", headers=headers, timeout=30).json()
    assert reply["weather"] is None and len(reply["ideas"]) == 3


def test_no_idea_that_this_user_cannot_order(twiggy):
    allergens = ["dairy", "gluten", "egg", "peanut", "tree_nut", "soy"]
    user = twiggy.user(allergens=allergens)
    headers = {"Authorization": f"Bearer {user.token}"}
    reply = httpx.get(f"{user.url}/api/ideas", headers=headers, timeout=30).json()
    found = user.call("search_restaurants", cuisine="Desserts", max_price=180).data["count"]
    assert found or "A dessert under ₹200" not in reply["ideas"]
