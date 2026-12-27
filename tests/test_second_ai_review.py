"""What a review by a different AI found. One test, or a few, for each finding."""

import asyncio

import asyncpg
import pytest

from app import rules
from app.genie import gates, replies
from tests.helpers import DISHES, TEST_DB_URL
from tests.test_genie import ORDER_DOSA, Chat


# 1. Half of an allergy phrase was dropped.
@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("chicken as well as dairy", {"chicken", "dairy"}),
        ("dairy chicken", {"chicken", "dairy"}),
        ("peanut butter", {"peanut", "dairy"}),
        ("severe peanut allergy", {"peanut"}),
        ("all dairy products", {"dairy"}),
        ("tree nuts (almonds, cashews)", {"tree_nut"}),
        ("I am lactose intolerant", {"dairy"}),
        ("cow milk", {"dairy"}),
        ("gluten-free", {"gluten"}),
    ],
)
def test_no_part_of_an_allergy_is_dropped(text, found):
    assert rules.normalise_allergens([text]) == found


def test_the_chicken_is_refused(twiggy):
    user = twiggy.user(allergens=["chicken as well as dairy"])
    assert user.call("add_to_cart", dish_id="D0002").code == "allergen_conflict"


# 2. Asking to check the order placed it.
@pytest.mark.parametrize(
    ("text", "yes"),
    [
        ("Please confirm that the order looks good.", False),
        ("please confirm the order looks good", False),
        ("confirm it sounds good", False),
        ("confirm, looks good", True),
        ("looks good, confirm", True),
        ("please confirm my order", True),
        ("yes, confirm it", True),
    ],
)
def test_asking_for_a_check_is_not_a_yes(text, yes):
    assert gates.is_yes(text) == yes


# 3. A question raised the cap, and a correction was missed.
@pytest.mark.parametrize(
    ("text", "cap"),
    [
        ("Is it under 900? My limit is still 400.", 400),
        ("is the total under 900?", None),
        ("Under 500, actually 300 ke andar", 300),
        ("under 500, no wait, under 700", 700),
        ("can you find a biryani under 300?", 300),
        ("is there anything under 300?", 300),
        ("is it possible to get a dosa under 300?", 300),
        ("under 800 in total, with a starter under 200", 800),
        ("my limit is 400", 400),
    ],
)
def test_which_figure_is_the_cap(text, cap):
    assert gates.cap_in(text) == cap


# 4. Two prices changed, the total did not, and the old approval still worked.
async def _set_prices(prices):
    db = await asyncpg.connect(TEST_DB_URL)
    try:
        for dish_id, price in prices.items():
            await db.execute("update dishes set price = $1 where id = $2", price, dish_id)
    finally:
        await db.close()


@pytest.mark.local
def test_the_approval_covers_each_price(twiggy):
    user = twiggy.user()
    old = {dish_id: DISHES[dish_id]["price"] for dish_id in ("D0001", "D0002")}
    for dish_id in old:
        user.call("add_to_cart", dish_id=dish_id)
    bill = user.call("preview_order").data
    try:
        asyncio.run(_set_prices({"D0001": old["D0001"] + 1, "D0002": old["D0002"] - 1}))
        reply = user.call("place_order", confirmation_id=bill["confirmation_id"])
    finally:
        asyncio.run(_set_prices(old))
    assert reply.code == "order_changed"


# 5. A cancelled order was announced as placed.
@pytest.mark.local
def test_a_yes_after_the_order_was_cancelled_elsewhere(twiggy, model):
    chat = Chat(twiggy)
    model.says(*ORDER_DOSA, "Here it is.")
    bill = chat.send("a masala dosa")["preview"]
    placed = chat.user.call("place_order", confirmation_id=bill["confirmation_id"]).data
    chat.user.call("cancel_order", order_id=placed["order_id"])
    text = chat.send("yes")["text"]
    assert "cancelled" in text and "is placed" not in text
    assert len(chat.orders()) == 1


# 6. A dish became a guest.
def test_food_is_not_a_guest():
    assert gates.guest_diets_in("Dosa is vegetarian.") == {}
    assert gates.guest_diets_in("Riya is vegetarian.") == {"Riya": "veg"}
    words = {word for dish in DISHES.values() for word in rules.simplify(dish["name"]).split()}
    assert words <= gates._FOOD_WORDS


# 7. false counted as a quantity of zero.
@pytest.mark.parametrize("quantity", [True, False])
def test_true_and_false_are_not_quantities(twiggy, quantity):
    user = twiggy.user()
    user.call("add_to_cart", dish_id="D0001")
    reply = user.call("add_to_cart", dish_id="D0001", mode="set", quantity=quantity)
    assert reply.code == "invalid_arguments"
    assert user.call("view_cart").data["items"][0]["quantity"] == 1
    assert not user.call("search_restaurants", veg=True).is_error


# 8. Rounded shares looked exact.
def test_a_rounded_share_says_about(twiggy):
    user = twiggy.user()
    user.call("add_to_cart", dish_id="D0001")
    user.call("add_guest", person="Riya", diet="veg")
    assert "about ₹182 each" in replies.preview_text(user.call("preview_order").data)
    user.call("add_guest", person="Asha", diet="veg")
    assert ": ₹121 each" in replies.preview_text(user.call("preview_order").data)
