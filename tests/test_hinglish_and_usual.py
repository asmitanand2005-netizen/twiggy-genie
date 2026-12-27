"""Hinglish and other everyday wordings, your usual, pushed order status, and prices just above."""

import asyncio
import json

import httpx
import pytest

from app import rules
from app.genie import gates
from app.schemas import OrderLine, OrderResult
from app.services import orders, usual
from app.services.query import read
from tests.fake_model import call
from tests.helpers import DISHES
from tests.test_genie import Chat


@pytest.mark.parametrize(
    ("word", "allergen"),
    [("doodh", "dairy"), ("dahi", "dairy"), ("malai", "dairy"), ("jhinga", "shellfish"),
     ("akhrot", "tree_nut"), ("ande", "egg"), ("machli", "fish"), ("gehu", "gluten")],
)  # fmt: skip
def test_hindi_names_of_allergens(word, allergen):
    assert rules.normalise_allergens([word]) == {allergen}


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("peanut nahi chahiye", ["peanut"]),
        ("bina moongfali ke kuch do", ["peanut"]),
        ("mujhe doodh se allergy hai", ["dairy"]),
        ("anda mat dalna", ["egg"]),
        ("मुझे मूंगफली से एलर्जी है", ["peanut"]),
        ("बिना दूध के कुछ दो", ["dairy"]),
        ("hold the peanuts please", ["peanut"]),
        ("peanuts give me hives", ["peanut"]),
        ("I can't tolerate milk", ["dairy"]),
        ("I'm vegan", ["dairy", "egg"]),
        ("I'm not vegan", []),
        ("koi baat nahi", []),
        ("paneer nahi, chicken do", []),
        ("anda curry do", []),
        # Found by the review.
        ("mujhe peanut ki allergy hai", ["peanut"]),
        ("मुझे मूंगफली की एलर्जी है", ["peanut"]),
        ("mujhe allergy hai peanuts se", ["peanut"]),
        ("peanut aur doodh se allergy hai", ["dairy", "peanut"]),
        ("kaju nahi", ["tree_nut"]),
        ("bina dahi ke", ["dairy"]),
        ("cashews give me hives", ["tree_nut"]),
        ("doodh bilkul nahi", ["dairy"]),
        ("doodh nhi", ["dairy"]),
        ("moongfali wala mat dena", ["peanut"]),
        ("mujhe peanut se allergy nahi hai", []),
        ("egg nahi hai kya?", []),
        ("egg mat hatana", []),
        ("don't hold the egg", []),
        ("hold on, fish and chips", []),
        ("I'm not a vegan", []),
        ("main vegan nahi hoon", []),
    ],
)
def test_allergies_in_everyday_words(text, found):
    assert gates.allergens_in(text) == found


@pytest.mark.parametrize(
    ("text", "cap"),
    [
        ("biryani 300 ke andar", 300),
        ("₹250 tak kuch meetha", 250),
        ("300 se kam mein dosa", 300),
        ("at most 300", 300),
        ("no more than 400 please", 400),
        ("not more than ₹400", 400),
        ("300 max", 300),
        ("budget 300", 300),
        ("my budget is 1,200", 1200),
        ("₹300 or less", 300),
        ("300 रुपये", None),
        ("more than 300", None),
        ("30 minute ke andar", None),
        ("300 max each", None),
        ("my budget is not a problem", None),
        ("from Dosa Express 2 tak", None),
        ("500 se kam nahi", None),
        ("budget 500 se zyada hai", None),
        ("deliver to flat 302 Max Towers", None),
        ("har dish 300 tak", None),
        ("per person 300 max", None),
        ("ek biryani 300 ke andar", 300),
        ("at most 2 dosas", None),
        ("300 max please", 300),
        ("300 or more", None),
    ],
)
def test_caps_in_everyday_words(text, cap):
    assert gates.cap_in(text) == cap


@pytest.mark.parametrize("text", ["haan bhai kar do", "bilkul", "हाँ", "जी हाँ", "haan ji"])
def test_hindi_yes(text):
    assert gates.is_yes(text)


@pytest.mark.parametrize("text", ["bilkul nahi", "haan par bina pyaaz", "नहीं", "हाँ लेकिन", "bhai"])
def test_not_a_hindi_yes(text):
    assert not gates.is_yes(text)


def test_searches_that_are_not_limits():
    assert read("at most 2 dosas").max_price is None
    assert read("non-vegan pizza").exclude_allergens == []


def test_vegan_is_veg_without_dairy_and_egg():
    query = read("vegan dinner 300 ke andar")
    assert (query.veg_type, query.exclude_allergens, query.max_price) == (
        "veg",
        ["dairy", "egg"],
        300,
    )
    assert gates.guest_diets_in("my wife is vegan") == {"my wife": "veg"}


# --- The model may not invent a spending cap ---


@pytest.mark.local
def test_a_cap_nobody_gave_is_refused(twiggy, model):
    chat = Chat(twiggy)
    model.says(call("preview_order", max_total=300), "What would you like?")
    reply = chat.send("dosa for two")
    assert reply["trace"][-1]["refused"]
    assert chat.user.call("view_cart").data["max_total"] is None


@pytest.mark.local
@pytest.mark.parametrize("words", ["keep it to five hundred", "500 is all I have"])
def test_a_cap_in_other_words_is_allowed(twiggy, model, words):
    chat = Chat(twiggy)
    model.says(call("preview_order", max_total=500), "What would you like?")
    chat.send(words)
    assert chat.user.call("view_cart").data["max_total"] == 500


@pytest.mark.parametrize(
    ("text", "amount", "given"),
    [
        ("dosa for two", 300, False),
        ("deliver to flat 302", 300, False),
        ("I have 1.2k", 1200, True),
        ("keep it under ninety rupees", 90, True),
        ("मेरे पास पाँच सौ हैं", 500, True),
        ("Shall I raise your limit to ₹564?", 564, True),
    ],
)
def test_who_gave_the_figure(text, amount, given):
    assert gates.gives_amount(text, amount) == given


# --- Nothing is cheap enough ---


def test_the_nearest_dish_above_the_price_is_safe(twiggy):
    user = twiggy.user(diet="veg", allergens=["peanut"], city="Bengaluru")
    found = user.call("search_restaurants", max_price=1).data
    near = found["nearest_above_price"]
    assert found["count"] == 0 and near
    dish = DISHES[near["dish_id"]]
    assert dish["veg_type"] == "veg" and "peanut" not in dish["allergens"]
    assert user.call("search_restaurants", max_price=near["price"]).data["count"] >= 1
    assert user.call("search_restaurants", max_price=near["price"] - 1).data["count"] == 0


# --- Your usual ---


def _order(n, dishes, status="DELIVERED"):
    items = [OrderLine(dish_id=d, name=d, price=1, quantity=q) for d, q in dishes]
    return OrderResult(
        order_id=str(n), status=status, restaurant_name=f"Place {n}", items=items, total=1,
        address="", placed_at="2026-12-27T00:00:00Z", minutes_left=0, can_cancel=False,
    )  # fmt: skip


def test_usual_is_the_basket_ordered_most():
    dosa, idli = [("D1", 1)], [("D2", 2)]
    assert usual.most_repeated([]) is None
    assert usual.most_repeated([_order(1, dosa), _order(2, idli)]) is None
    assert usual.most_repeated([_order(1, dosa), _order(2, dosa, "CANCELLED")]) is None
    found = usual.most_repeated([_order(1, idli), _order(2, dosa), _order(3, dosa)])
    assert (found.times, found.items[0].dish_id) == (2, "D1")


def _order_twice(user, dish_id):
    for _ in range(2):
        user.call("add_to_cart", dish_id=dish_id)
        bill = user.call("preview_order").data
        placed = user.call("place_order", confirmation_id=bill["confirmation_id"]).data
        assert placed["order_id"]


@pytest.mark.local
def test_usual_reaches_the_model_and_the_ideas(twiggy, model):
    chat = Chat(twiggy)
    headers = {"Authorization": f"Bearer {chat.user.token}"}
    _order_twice(chat.user, "D0001")
    assert (
        httpx.get(f"{twiggy.url}/api/ideas", headers=headers)
        .json()["ideas"][0]
        .startswith("My usual from ")
    )
    model.says(call("add_to_cart", dish_id="D0001"), call("preview_order"), "Your usual.")
    assert chat.send("my usual please")["preview"]["items"][0]["dish_id"] == "D0001"
    assert "Their usual, ordered 2 times" in json.dumps(model.requests[0], ensure_ascii=False)


@pytest.mark.local
def test_usual_is_not_offered_once_it_is_unsafe(twiggy):
    user = twiggy.user()
    _order_twice(user, "D0458")
    assert DISHES["D0458"]["allergens"]
    user.call("preview_order", exclude_allergens=DISHES["D0458"]["allergens"])
    headers = {"Authorization": f"Bearer {user.token}"}
    ideas = httpx.get(f"{twiggy.url}/api/ideas", headers=headers).json()["ideas"]
    assert not any("usual" in idea for idea in ideas)


# --- Status is pushed ---


def test_follow_sends_changes_only_and_ends(monkeypatch):
    seen = iter(["PLACED", "PLACED", "ACCEPTED", "CANCELLED"])

    async def track(user_id, order_id):
        return _order(1, [], next(seen))

    async def run():
        return [order.status async for order in orders.follow(1, "1")]

    monkeypatch.setattr(orders, "track_order", track)
    monkeypatch.setattr(orders, "LOOK_EVERY", 0)
    assert asyncio.run(run()) == ["PLACED", "ACCEPTED", "CANCELLED"]


def test_cancelling_is_pushed(twiggy):
    user, other = twiggy.user(), twiggy.user()
    user.call("add_to_cart", dish_id="D0001")
    bill = user.call("preview_order").data
    order_id = user.call("place_order", confirmation_id=bill["confirmation_id"]).data["order_id"]
    url = f"{twiggy.url}/api/orders/{order_id}/events"
    theirs = {"Authorization": f"Bearer {other.token}"}
    assert httpx.get(url, headers=theirs, timeout=30).status_code == 404
    mine = {"Authorization": f"Bearer {user.token}"}
    with httpx.stream("GET", url, headers=mine, timeout=30) as reply:
        events = (json.loads(line[6:]) for line in reply.iter_lines() if line)
        assert next(events)["status"] == "PLACED"
        user.call("cancel_order", order_id=order_id)
        assert [event["status"] for event in events][-1] == "CANCELLED"
