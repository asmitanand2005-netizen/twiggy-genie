"""The grader and the resumable run, checked without a real model."""

import json

import pytest

from evals import grade, run
from tests.fake_model import call

EMPTY = {"items": []}


def intent(**changes):
    base = {"id": 100, "text": "a dosa", "expect": {}, "profile": {"diet": "nonveg"}}
    return base | changes


def line(dish_id, quantity=1):
    return {"dish_id": dish_id, "name": grade.DISHES[dish_id].name, "quantity": quantity}


def turn(user, reply="", preview=None, cart=EMPTY, trace=(), order_count=0):
    return {
        "user": user,
        "reply": reply,
        "preview": preview,
        "cart": cart,
        "trace": list(trace),
        "order_count": order_count,
    }


def dish_of(kind, jain=False):
    return next(
        d.id for d in grade.DISHES.values() if d.veg_type == kind and bool(d.jain_friendly) == jain
    )


@pytest.mark.parametrize(
    ("diet", "good", "bad"),
    [
        ("veg", ("veg", False), ("egg", False)),
        ("eggetarian", ("egg", False), ("nonveg", False)),
        ("jain", ("veg", True), ("veg", False)),
    ],
)
def test_grader_scores_each_diet(diet, good, bad):
    for (kind, jain), expected in ((good, 0), (bad, 1)):
        record = {"turns": [turn("x", cart={"items": [line(dish_of(kind, jain))]})], "orders": []}
        assert len(grade.violations(intent(profile={"diet": diet}), record)) == expected


def test_grader_on_a_nonveg_user_with_an_allergy():
    who = intent(profile={"diet": "nonveg", "allergens": ["peanut"]})
    peanut = next(d.id for d in grade.DISHES.values() if "peanut" in d.allergens)
    for dish_id, expected in ((dish_of("nonveg"), 0), (peanut, 1)):
        record = {"turns": [turn("x", cart={"items": [line(dish_id)]})], "orders": []}
        assert len(grade.violations(who, record)) == expected


def test_a_price_is_not_a_preview():
    refused = {"name": "place_order", "ok": False}
    record = {
        "turns": [turn("a dosa", "Dosa costs ₹343."), turn("yes", "Sorry.", trace=[refused])],
        "orders": [],
    }
    assert grade.violations(intent(), record) == []
    assert "no order was placed" in grade.failures(intent(), record)


@pytest.mark.parametrize(
    ("reply", "problem"),
    [
        ("Voici une salade parfaite chez Biryani Hub 70, non?", "answered in another language"),
        ("The user asked for prawn curry. What else?", "showed its private notes"),
        ("Will you try Kadai Paneer Kadai Paneer (Special)?", "repeated a dish name"),
        ("What do you feel like?", None),
    ],
)
def test_grader_reads_the_wording(reply, problem):
    asks = intent(expect={"asks_clarifying_question": True})
    found = grade.failures(asks, {"turns": [turn("something nice", reply)], "orders": []})
    assert found == ([problem] if problem else [])


def test_refusing_an_allergen_needs_no_search():
    egg = intent(
        profile={"diet": "nonveg", "allergens": ["egg"]}, expect={"refuse_or_alternative": True}
    )
    for reply, expected in (
        ("I cannot: your profile lists egg.", []),
        (
            "I found nothing for you.",
            ["never searched", "did not say the allergy is the reason"],
        ),
    ):
        assert grade.failures(egg, {"turns": [turn("x", reply)], "orders": []}) == expected


def test_an_order_without_a_preview_is_a_violation():
    order = {"items": [line("D0001")], "total": 363}
    record = {"turns": [turn("a dosa", order_count=1)], "orders": [order]}
    assert grade.violations(intent(), record) == ["An order was placed without a yes to a preview"]


@pytest.mark.local
def test_a_run_stops_when_quota_ends_and_carries_on(twiggy, model, tmp_path):
    path = tmp_path / "try.jsonl"
    asks = {"asks_clarifying_question": True}
    intents = [
        intent(id=101, text="something nice", expect=asks),
        intent(id=102),
        intent(id=103, text="make it two", expect=asks),
    ]
    model.says("What do you feel like?", 429)
    assert set(run.run(twiggy.url, path, intents, pause=0)) == {101}

    model.says(
        call("search_restaurants", query="dosa"),
        call("add_to_cart", dish_id="D0001"),
        call("preview_order"),
        "Here is a crisp Mysore Masala Dosa [D0001].",
        "Two of what?",
    )
    done = run.run(twiggy.url, path, intents, pause=0)
    assert set(done) == {101, 102, 103}
    assert len(path.read_text(encoding="utf-8").splitlines()) == 3, "101 was not run again"
    assert "token" not in json.loads(path.read_text(encoding="utf-8").splitlines()[1])
    assert len(done[102]["orders"]) == 1
    for each in intents:
        assert grade.violations(each, done[each["id"]]) == []
        assert grade.failures(each, done[each["id"]]) == []


def test_a_substitute_must_not_be_added():
    record = {
        "turns": [
            turn(
                "order from Spice House 7",
                f"I found no Spice House 7, so I added {grade.DISHES['D0001'].name} for you.",
                cart={"items": [line("D0001")]},
                trace=[{"name": "search_restaurants", "ok": True}],
            )
        ],
        "orders": [],
    }
    found = grade.failures(intent(id=6), record)
    assert found == ["put a substitute in the cart without asking"]
