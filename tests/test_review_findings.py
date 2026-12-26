"""Bugs found by an independent review. Each test failed before its fix, or covers a gap."""

import httpx
import pytest

from app import rules
from app.errors import Refusal
from app.services.query import Query, read
from tests.helpers import DISHES, RESTAURANTS, sql

ONE_USER = "(select user_id from confirmations where id = $1)"

# --- A spending cap must not get lost ---


def test_cap_survives_changing_restaurant(twiggy):
    user = twiggy.user()
    user.add("D0001")
    reply = user.call("add_to_cart", dish_id="D0026", max_total=100)
    assert reply.code == "different_restaurant"
    user.add("D0001", 0, mode="set")
    assert user.add("D0026")["max_total"] == 100
    assert user.call("preview_order").code == "over_max_total"


def test_cap_survives_a_swap(twiggy):
    user = twiggy.user()
    user.add("D0001", max_total=400)
    assert user.add("D0026", 3, replace_dish_id="D0001")["max_total"] == 400
    assert user.call("preview_order").code == "over_max_total"


@pytest.mark.local
def test_cap_is_checked_again_when_placing(twiggy):
    user = twiggy.user()
    user.add("D0001")
    preview = user.preview()
    sql(f"update carts set max_total = 350 where user_id = {ONE_USER}", preview["confirmation_id"])
    assert user.place(preview).code == "over_max_total"


# --- Allergen words ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("shell fish", {"shellfish"}),
        ("allergic to shell-fish", {"shellfish"}),
        ("sea food", {"shellfish", "fish"}),
        ("allergic to fish", {"fish"}),
        ("fishes", {"fish"}),
        ("fish (all kinds)", {"fish"}),
        ("cashewnuts", {"tree_nut"}),
        ("dry fruits", {"tree_nut"}),
        ("casein", {"dairy"}),
        ("whey protein", {"dairy"}),
        ("coeliac", {"gluten"}),
        ("mungfali", {"peanut"}),
        ("allergic to sesame", {"sesame"}),
        ("N/A", set()),
        ("no allergies", set()),
        ("No known allergies", set()),
        ("null", set()),
    ],
)
def test_more_allergen_words(text, expected):
    assert rules.normalise_allergens([text]) == expected


def test_unreadable_allergen_is_refused_not_dropped():
    with pytest.raises(Refusal, match="English"):
        rules.normalise_allergens(["मूंगफली"])


# --- Search phrases people and models really use ---


@pytest.mark.parametrize(
    ("city", "phrase", "plain"),
    [
        ("Hyderabad", {"query": "chicken biryani for two"}, {"query": "chicken biryani"}),
        ("Hyderabad", {"query": "spicy under 300"}, {"min_spice": 3, "max_price": 300}),
        ("Bengaluru", {"query": "less spicy paneer"}, {"query": "paneer", "max_spice": 1}),
        ("Bengaluru", {"query": "paneer not spicy"}, {"query": "paneer", "max_spice": 1}),
        ("Bengaluru", {"query": "paneer below ₹300"}, {"query": "paneer", "max_price": 300}),
        ("Bengaluru", {"query": "dosa in 45 minutes"}, {"query": "dosa", "max_eta_minutes": 45}),
        ("Bengaluru", {"query": "best rated dessert"}, {"cuisine": "Desserts"}),
        ("Bengaluru", {"query": "gluten free food"}, {"exclude_allergens": ["gluten"]}),
        ("Bengaluru", {"query": "dosa without peanuts"}, {"query": "dosa"}),
        ("Hyderabad", {"cuisine": "Biryani restaurant"}, {"cuisine": "Biryani"}),
        ("Hyderabad", {"cuisine": "any"}, {}),
    ],
)
def test_phrases_mean_the_same_as_filters(twiggy, city, phrase, plain):
    user = twiggy.user(city=city)

    def matches(arguments):
        found = user.call("search_restaurants", limit=20, **arguments).data["restaurants"]
        return {r["restaurant_id"]: r["matching_dish_count"] for r in found}

    assert matches(plain)
    assert matches(phrase) == matches(plain)


def test_non_veg_means_non_veg(twiggy):
    found = twiggy.user(city="Hyderabad").call("search_restaurants", query="non-veg biryani").data
    kinds = {d["veg_type"] for r in found["restaurants"] for d in r["top_dishes"]}
    assert kinds == {"nonveg"}


def test_either_dish(twiggy):
    found = twiggy.user().call("search_restaurants", query="idli or masala dosa").data
    names = " ".join(d["name"] for r in found["restaurants"] for d in r["top_dishes"])
    assert "Idli" in names and "Dosa" in names


def test_restaurant_number_must_match_exactly(twiggy):
    real = next(r for r in RESTAURANTS.values() if r["is_open"] and int(r["id"][1:]) >= 20)
    name, number = real["name"].rsplit(" ", 1)
    user = twiggy.user(city=real["city"])

    def ids(query):
        found = user.call("search_restaurants", query=query).data["restaurants"]
        return [r["restaurant_id"] for r in found]

    assert ids(real["name"]) == [real["id"]]
    assert real["id"] not in ids(f"{name} {number[0]}")


def test_unknown_words_are_named(twiggy):
    found = twiggy.user().call("search_restaurants", query="Spice House 7").data
    assert found["count"] == 0
    assert any("spice house 7" in warning for warning in found["warnings"])


# --- Argument shapes that models send ---


def test_forgiving_arguments(twiggy):
    user = twiggy.user()
    reply = user.call("add_to_cart", dish_id="D0010", exclude_allergens="peanut, dairy")
    assert reply.code == "allergen_conflict"
    assert not user.call("search_restaurants", limit=None, max_price=299.5, city="").is_error
    cart = user.call(
        "add_to_cart",
        dish_id=" d0001 ",
        restaurant_id="R001",
        mode=None,
        replace_dish_id="",
        max_total=400.5,
    ).data
    assert cart["total"] == 363 and cart["max_total"] == 400
    placed = user.call("place_order", confirmation_id=f" {user.preview()['confirmation_id']} ").data
    assert placed["ok"]


def test_dish_from_a_different_restaurant_than_stated(twiggy):
    reply = twiggy.user().call("add_to_cart", dish_id="D0001", restaurant_id="R002")
    assert reply.code == "dish_not_found"


def test_huge_number_is_refused_politely(twiggy):
    reply = twiggy.user().call("search_restaurants", max_price=99999999999)
    assert reply.code == "invalid_arguments"


@pytest.mark.parametrize(
    "profile",
    [
        {"diet": "veg", "allergens": "peanut"},
        {"diet": "veg", "allergies": ["peanut"]},
        {"diet": None, "allergens": ["peanut"], "city": None, "budget": None},
        {"allergens": ["peanut"], "city": "", "budget": 500.5},
    ],
)
def test_forgiving_eval_profiles(twiggy, profile):
    assert twiggy.user(**profile).call("add_to_cart", dish_id="D0010").code == "allergen_conflict"


# --- Checkout details the first tests did not prove ---


def test_replaying_an_id_after_cancelling_says_cancelled(twiggy):
    user = twiggy.user()
    user.add("D0001")
    preview = user.preview()
    order_id = user.place(preview).data["order_id"]
    user.call("cancel_order", order_id=order_id)
    again = user.place(preview).data
    assert (again["order_id"], again["status"]) == (order_id, "CANCELLED")
    assert "cancelled" in again["next_step"]


@pytest.mark.local
def test_budget_lowered_after_preview(twiggy):
    user = twiggy.user()
    user.add("D0001")
    preview = user.preview()
    sql(f"update users set budget = 100 where id = {ONE_USER}", preview["confirmation_id"])
    assert user.place(preview).code == "order_changed"


@pytest.mark.local
def test_first_approval_cannot_be_stretched(twiggy):
    user = twiggy.user(budget=150)
    user.add("D0001")
    first = user.preview()
    user.place(first)
    sql(
        "update carts set first_approved_at = now() - interval '9 minutes' "
        f"where user_id = {ONE_USER}",
        first["confirmation_id"],
    )
    user.place(first)  # repeating the first approval must not restart its clock
    second = user.preview()
    assert second["confirmation_stage"] == 2
    left = sql(
        "select extract(epoch from expires_at - now()) as seconds from confirmations where id = $1",
        second["confirmation_id"],
    )
    assert 0 < left[0]["seconds"] <= 60, "the second id ends when the first approval does"


@pytest.mark.local
def test_expired_token_is_rejected(twiggy):
    user = twiggy.user()
    user.add("D0001")
    preview = user.preview()
    sql(
        f"update tokens set expires_at = now() where user_id = {ONE_USER}",
        preview["confirmation_id"],
    )
    response = httpx.post(
        f"{twiggy.url}/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Authorization": f"Bearer {user.token}"},
    )
    assert response.status_code == 401


def test_no_unsafe_dish_in_any_menu(twiggy):
    """Every open Bengaluru menu, checked against the raw data."""
    user = twiggy.user(diet="eggetarian", allergens=["nuts", "milk"])
    for restaurant in RESTAURANTS.values():
        if restaurant["city"] != "Bengaluru":
            continue
        menu = user.call("get_menu", restaurant_id=restaurant["id"]).data
        expected = {
            d["id"]
            for d in DISHES.values()
            if d["restaurant_id"] == restaurant["id"]
            and d["veg_type"] != "nonveg"
            and not {"peanut", "tree_nut", "dairy"} & set(d["allergens"])
        }
        assert {d["dish_id"] for d in menu["dishes"]} == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "order something spicy under 300 that arrives in 30 minutes, no peanuts, "
            "I am vegetarian",
            Query([], "veg", False, 3, None, 300, 30, ["peanuts"]),
        ),
        ("get me a light jain lunch", Query(jain=True)),
        ("order 10 paneer biryanis for the office", Query([["paneer", "biryani"]])),
        (
            "order from Spice House 7, whatever they recommend",
            Query([["spice", "house", "7"]]),
        ),
        (
            "chinese food, I am allergic to soy",
            Query([["chinese"]], exclude_allergens=["soy"]),
        ),
        ("make it two", Query()),
        ("egg fried rice please", Query([["egg", "fried", "rice"]])),
    ],
)
def test_sample_intents_as_queries(text, expected):
    assert read(text) == expected
