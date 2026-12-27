"""The sentence shown for each thing Genie did."""

import pytest

from app.genie.steps import describe


@pytest.mark.parametrize(
    ("arguments", "said"),
    [
        ({}, "Searched Pune: 1 restaurant"),
        (
            {"query": "dosa", "max_price": 300, "max_eta_minutes": 30, "min_spice": 3},
            'Searched Pune for "dosa", spicy, up to ₹300, within 30 min: 1 restaurant',
        ),
        (
            {"veg": True, "exclude_allergens": ["tree_nut"], "min_rating": 4},
            "Searched Pune, veg only, rated 4 or more, no tree nut: 1 restaurant",
        ),
    ],
)
def test_a_search_reads_like_the_request(arguments, said):
    data = {"ok": True, "city": "Pune", "count": 1}
    assert describe("search_restaurants", arguments, data) == (said, False)


@pytest.mark.parametrize(
    ("code", "said"),
    [
        ("allergen_conflict", "Blocked for your safety: No."),
        ("cart_changed", "Refused: No."),
    ],
)
def test_refusals_say_why(code, said):
    refusal = {"ok": False, "code": code, "message": "No."}
    assert describe("add_to_cart", {}, refusal) == (said, True)


def test_a_second_yes_is_never_described_as_an_order():
    data = {"ok": False, "status": "needs_second_confirmation", "total": 2078}
    said, refused = describe("place_order", {}, data)
    assert said == "Not ordered yet: ₹2078 needs a second yes" and not refused


def test_saving_a_limit_is_not_shown_as_a_failure():
    empty = {"ok": False, "code": "cart_empty", "message": "The cart is empty."}
    limits = {"exclude_allergens": ["peanut"], "max_total": 300}
    said = "Remembered for this order: no peanut, at most ₹300"
    assert describe("preview_order", limits, empty) == (said, False)
    assert describe("preview_order", {}, empty) == ("Refused: The cart is empty.", True)


def test_every_real_tool_result_has_a_sentence(twiggy):
    """Real results from the server, so a renamed field cannot break the chat."""
    user = twiggy.user()

    def say(tool, **arguments):
        return describe(tool, arguments, user.call(tool, **arguments).data)[0]

    assert say("add_to_cart", dish_id="D0001") == "Cart now has 1 × Mysore Masala Dosa, total ₹363"
    assert say("view_cart") == "Looked at the cart: 1 item, ₹363"
    assert say("get_menu", restaurant_id="R001").startswith("Read the menu of Chaat Hub 1: ")
    preview = user.call("preview_order").data
    assert describe("preview_order", {}, preview)[0] == "Worked out the bill: ₹363"
    placed = user.call("place_order", confirmation_id=preview["confirmation_id"]).data
    assert describe("place_order", {}, placed)[0] == "Placed the order: ₹363"
    assert say("track_order", order_id=placed["order_id"]) == "Checked the order: placed"
    assert say("cancel_order", order_id=placed["order_id"]) == "Cancelled the order"
    user.call("add_to_cart", dish_id="D0001")
    assert (
        say("add_to_cart", dish_id="D0001", quantity=0, mode="set") == "Removed the dish, total ₹0"
    )


def test_untidy_arguments_still_read_well():
    cart = {
        "ok": True,
        "total": 363,
        "items": [{"dish_id": "D0001", "name": "Dosa", "quantity": 1}],
    }
    assert describe("add_to_cart", {"dish_id": " d0001"}, cart)[0].startswith(
        "Cart now has 1 × Dosa"
    )
    found = {"ok": True, "city": "Pune", "count": 2}
    said = describe("search_restaurants", {"exclude_allergens": "peanut", "max_spice": 5}, found)[0]
    assert said == "Searched Pune, no peanut: 2 restaurants"
