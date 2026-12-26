"""Search filters and cart edits, checked against the raw dataset."""

import pytest

from tests.helpers import DISHES, RESTAURANTS

BENGALURU = [
    d
    for d in DISHES.values()
    if RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
    and RESTAURANTS[d["restaurant_id"]]["is_open"]
]


@pytest.mark.parametrize(
    ("arguments", "keep"),
    [
        ({}, lambda d, r: True),
        ({"veg": True}, lambda d, r: d["veg_type"] == "veg"),
        ({"max_price": 200}, lambda d, r: d["price"] <= 200),
        ({"min_rating": 4.2}, lambda d, r: r["rating"] >= 4.2),
        ({"min_spice": 4}, lambda d, r: d["spice_level"] >= 4),
        ({"max_spice": 0}, lambda d, r: d["spice_level"] == 0),
        ({"cuisine": "dessert"}, lambda d, r: r["cuisine"] == "Desserts"),
        ({"cuisine": "south indian"}, lambda d, r: r["cuisine"] == "South Indian"),
        ({"query": "masala dosa"}, lambda d, r: "Masala Dosa" in d["name"]),
        ({"query": "something spicy"}, lambda d, r: d["spice_level"] >= 3),
        ({"exclude_allergens": ["dairy"]}, lambda d, r: "dairy" not in d["allergens"]),
        # Both limits must hold for the same dish, not for two dishes of one restaurant.
        (
            {"min_spice": 4, "max_price": 200},
            lambda d, r: d["spice_level"] >= 4 and d["price"] <= 200,
        ),
    ],
)
def test_filters_match_the_raw_data(twiggy, arguments, keep):
    found = twiggy.user(city="Bengaluru").call("search_restaurants", limit=20, **arguments).data
    expected = {}
    for dish in BENGALURU:
        if keep(dish, RESTAURANTS[dish["restaurant_id"]]):
            expected[dish["restaurant_id"]] = expected.get(dish["restaurant_id"], 0) + 1
    assert expected, "a test that expects nothing proves nothing"
    got = {r["restaurant_id"]: r["matching_dish_count"] for r in found["restaurants"]}
    assert got == expected


def test_eta_filter(twiggy):
    user = twiggy.user(city="Bengaluru")
    everything = user.call("search_restaurants", limit=20).data["count"]
    found = user.call("search_restaurants", max_eta_minutes=30, limit=20).data
    assert 0 < found["count"] <= everything
    for restaurant in found["restaurants"]:
        assert all(dish["eta_minutes"] <= 30 for dish in restaurant["top_dishes"])


def test_spice_price_and_eta_apply_to_the_same_dish(twiggy):
    limits = {"min_spice": 3, "max_price": 300, "max_eta_minutes": 30}
    found = twiggy.user(city="Bengaluru").call("search_restaurants", limit=20, **limits).data
    assert found["count"] > 0
    for restaurant in found["restaurants"]:
        assert restaurant["top_dishes"]
        for dish in restaurant["top_dishes"]:
            raw = DISHES[dish["dish_id"]]
            assert raw["spice_level"] >= 3
            assert raw["price"] <= 300
            assert dish["eta_minutes"] <= 30


def test_search_says_when_matches_were_unsafe(twiggy):
    user = twiggy.user(city="Chennai", allergens=["prawns"])
    found = user.call("search_restaurants", query="prawn curry").data
    assert found["count"] == 0
    assert any("allergens" in warning for warning in found["warnings"])


def test_make_it_two_and_remove(twiggy):
    user = twiggy.user()
    user.add("D0001")
    assert user.add("D0001", 2, mode="set")["items"][0]["quantity"] == 2
    assert user.add("D0001", 1)["items"][0]["quantity"] == 3
    assert user.add("D0001", 0, mode="set")["items"] == []


def test_quantity_limit_counts_what_is_already_there(twiggy):
    user = twiggy.user()
    user.add("D0001", 15)
    assert user.call("add_to_cart", dish_id="D0001", quantity=6).code == "quantity_limit"


def test_swap_keeps_the_quantity(twiggy):
    user = twiggy.user()
    user.add("D0001", 3)
    cart = user.call("add_to_cart", dish_id="D0005", replace_dish_id="D0001").data
    assert [(i["dish_id"], i["quantity"]) for i in cart["items"]] == [("D0005", 3)]


def test_failed_swap_changes_nothing(twiggy):
    user = twiggy.user(allergens=["peanut"])
    before = user.add("D0001", 2)
    reply = user.call("add_to_cart", dish_id="D0010", replace_dish_id="D0001")
    assert reply.code == "allergen_conflict"
    assert user.call("view_cart").data == before


def test_one_restaurant_at_a_time(twiggy):
    user = twiggy.user()
    user.add("D0001")
    reply = user.call("add_to_cart", dish_id="D0026")
    assert reply.code == "different_restaurant"
    # Swapping the only dish is how you change restaurant in one step.
    assert user.add("D0026", replace_dish_id="D0001")["restaurant_id"] == "R002"


def test_dish_from_another_city_is_allowed_with_a_warning(twiggy):
    cart = twiggy.user(city="Pune").add("D0001")
    assert any("Bengaluru" in warning for warning in cart["warnings"])
    assert cart["eta_minutes"] < 120
