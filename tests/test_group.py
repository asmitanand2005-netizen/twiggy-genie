"""Group orders: every dish must be safe for everybody who eats."""

import json

import pytest

from app.genie import gates
from tests.fake_model import call
from tests.helpers import DATA, DISHES, RESTAURANTS
from tests.test_genie import chat  # noqa: F401

DOSA = "D0001"  # Mysore Masala Dosa at Chaat Hub 1


def _dish(**wanted):
    return next(
        d for d in DISHES.values() if all(d[k] == v for k, v in wanted.items()) and _open(d)
    )


def _open(dish):
    place = RESTAURANTS[dish["restaurant_id"]]
    return place["is_open"] and place["city"] == "Bengaluru"


def test_a_guest_limits_search_menu_and_cart(twiggy):
    user = twiggy.user()
    assert not user.call("add_guest", person="Riya", diet="jain", allergens=["dairy"]).is_error
    found = user.call("search_restaurants", limit=100).data["restaurants"]
    assert found
    for dish in (d for r in found for d in r["top_dishes"]):
        assert dish["jain_friendly"] and "dairy" not in dish["allergens"]
    for dish in user.call("get_menu", restaurant_id="R001").data["dishes"]:
        assert dish["jain_friendly"] and "dairy" not in dish["allergens"]
    meat = _dish(veg_type="nonveg")
    reply = user.call("add_to_cart", dish_id=meat["id"])
    assert reply.code in ("diet_conflict", "allergen_conflict")
    assert all(d["jain_friendly"] for d in reply.data["alternatives"])


def test_a_guest_added_late_stops_the_order(twiggy):
    user = twiggy.user()
    user.add(_dish(veg_type="nonveg")["id"])
    preview = user.preview()
    cart = user.call("add_guest", person="Sam", diet="veg").data
    assert "does not fit a veg diet" in " ".join(cart["warnings"])
    assert user.place(preview).code == "cart_changed"
    assert user.call("preview_order").code in ("diet_conflict", "allergen_conflict")


def test_a_guest_can_only_make_the_order_stricter(twiggy):
    user = twiggy.user(diet="veg")
    user.call("add_guest", person="Riya", diet="jain", allergens=["peanut"])
    cart = user.call("add_guest", person=" riya ", diet="nonveg").data
    assert cart["guests"] == [{"person": "Riya", "diet": "jain", "allergens": ["peanut"]}]
    # And a guest who eats everything does not loosen the user's own diet.
    other = twiggy.user(diet="veg")
    other.call("add_guest", person="Sam", diet="nonveg")
    assert other.call("add_to_cart", dish_id=_dish(veg_type="nonveg")["id"]).is_error


def test_the_split_covers_the_bill_and_guests_leave_after_the_order(twiggy):
    user = twiggy.user()
    for name in ("A", "B"):
        user.call("add_guest", person=name, diet="nonveg")
    user.add(DOSA)
    preview = user.preview()
    assert (preview["total"], preview["share_per_person"]) == (363, 121)
    assert not user.place(preview).is_error
    cart = user.call("view_cart").data
    assert cart["guests"] == [] and cart["share_per_person"] is None


@pytest.mark.parametrize(
    ("arguments", "code"),
    [
        ({"person": "A", "diet": "keto"}, "invalid_diet"),
        ({"person": "x" * 41, "diet": "veg"}, "invalid_arguments"),
        ({"person": "my wife"}, "invalid_arguments"),  # a diet must be stated, never assumed
    ],
)
def test_bad_guests_are_refused(twiggy, arguments, code):
    assert twiggy.user().call("add_guest", **arguments).code == code


def test_twenty_people_at_most(twiggy):
    user = twiggy.user()
    for _ in range(19):
        user.call("add_guest", diet="nonveg")
    assert len(user.call("view_cart").data["guests"]) == 19
    assert user.call("add_guest", diet="nonveg").code == "too_many_guests"


@pytest.mark.parametrize(
    ("text", "guests"),
    [
        ("dinner with my wife, my wife is jain", {"my wife": "jain"}),
        ("One of us is vegetarian", {"one of us": "veg"}),
        ("4 people, two are veg", {"two": "veg"}),
        ("my friend who is a pure vegetarian is coming", {"my friend": "veg"}),
        ("my sister\u2019s vegetarian", {"my sister": "veg"}),
        ("my wife is a strict vegetarian", {"my wife": "veg"}),
        ("my wife is also vegetarian", {"my wife": "veg"}),
        ("my parents are both jain", {"my parents": "jain"}),
        ("my friend Riya is jain", {"my friend": "jain"}),
        ("dinner for me and Riya. Riya is jain", {"Riya": "jain"}),
        ("my wife and I are vegetarian", {"my wife": "veg"}),
        ("dinner with my vegetarian wife", {"wife": "veg"}),
        ("my grandmother is jain", {"my grandmother": "jain"}),
        (
            "my son is eggetarian and my wife is jain",
            {"my son": "eggetarian", "my wife": "jain"},
        ),
    ],
)
def test_someone_elses_diet_is_noticed(text, guests):
    assert gates.guest_diets_in(text) == guests


@pytest.mark.parametrize(
    "text",
    [
        "I am vegetarian",
        "is this one veg?",
        "a veg biryani for two",
        "which are veg?",
        "which one is veg?",
        "which of these two are veg?",
        "one is veg one is chicken",
        "the first two are veg, right?",
        "Paneer is veg, right?",
        "This is veg",
        "my wife is not vegetarian",
        *(i["text"] for i in json.loads((DATA / "intents.json").read_text(encoding="utf-8"))),
    ],
)
def test_ordinary_messages_do_not_name_a_guest(text):
    assert gates.guest_diets_in(text) == {}


@pytest.mark.local
def test_code_saves_a_guest_whatever_the_model_does(chat, model):  # noqa: F811
    model.says(call("add_to_cart", dish_id=_dish(veg_type="nonveg")["id"]), "Sorry, not for her.")
    reply = chat.send("chicken please, my wife is jain")
    assert reply["trace"][0]["summary"] == "Added your wife (jain) to the group"
    assert reply["trace"][1]["refused"]
    assert chat.user.call("view_cart").data["items"] == []


@pytest.mark.local
def test_a_new_guest_voids_the_bill_shown_in_the_same_turn(chat, model):  # noqa: F811
    model.says(
        call("add_to_cart", dish_id=DOSA),
        call("preview_order"),
        call("add_guest", person="Riya", diet="jain"),
        "Riya is in.",
    )
    reply = chat.send("a dosa, and add Riya")
    assert reply["preview"] is None and "Shall I place" not in reply["text"]


@pytest.mark.local
def test_the_bill_names_everyone_and_the_share(chat, model):  # noqa: F811
    model.says(
        call("add_guest", person="Riya", diet="nonveg", allergens=["peanut"]),
        call("add_to_cart", dish_id=DOSA),
        call("preview_order"),
        "A classic.",
    )
    reply = chat.send("a dosa for me and Riya")
    assert "For you and Riya (no peanut): about ₹182 each." in reply["text"]
