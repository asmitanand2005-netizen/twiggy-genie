"""Bugs found by the blind test (evals/blind_tasks.json). Each test failed before its fix."""

import asyncio
import time
from pathlib import Path

import pytest

from app.config import Settings, settings
from app.genie import gates, replies
from app.genie import model as genie_model
from evals import run
from tests.fake_model import call
from tests.test_genie import ORDER_DOSA, Chat, chat  # noqa: F401  (chat is a fixture)

# --- Task 12: a closed restaurant is closed, not unknown ---


@pytest.mark.parametrize(
    "query",
    [
        "Sweet Junction 91",
        "sweet junction",
        "R091",
        "Schezwan Fried Rice Sweet Junction 91",
        "Sweet Junction 91 Schezwan Fried Rice",
    ],
)
def test_search_says_that_a_restaurant_is_closed(twiggy, query):
    found = twiggy.user(diet="veg").call("search_restaurants", query=query).data
    assert found["count"] == 0
    assert found["closed_restaurants"] == ["Sweet Junction 91"]
    warnings = " ".join(found["warnings"])
    assert "Sweet Junction 91 (R091) is closed" in warnings
    assert "Sweet Corner" not in warnings, "another restaurant is no answer"
    assert "No open restaurant" not in warnings


def test_menu_by_restaurant_name(twiggy):
    menu = twiggy.user().call("get_menu", restaurant_id="sweet junction 91").data
    assert menu["restaurant"]["restaurant_id"] == "R091"
    assert "is closed" in " ".join(menu["warnings"])


# --- A dish and its restaurant in one query ---


def test_dish_and_restaurant_in_one_query(twiggy):
    found = twiggy.user(city="Chennai").call(
        "search_restaurants", query="Veg Dum Biryani from Masala House 60"
    )
    assert [r["restaurant_id"] for r in found.data["restaurants"]] == ["R060"]
    assert all("Veg Dum Biryani" in d["name"] for d in found.data["restaurants"][0]["top_dishes"])


def test_an_unsafe_dish_at_a_named_restaurant_gives_the_reason(twiggy):
    user = twiggy.user(city="Delhi", allergens=["peanut"])
    found = user.call("search_restaurants", query="Kung Pao Chicken Royal Point 3").data
    assert found["count"] == 0
    assert "4 matching dishes were left out as unsafe" in " ".join(found["warnings"])


# --- Task 5: only dishes a tool returned may be offered ---


@pytest.mark.local
def test_an_unsafe_dish_is_never_offered(twiggy, model):
    jain = Chat(twiggy, diet="jain", allergens=["dairy", "peanut"], city="Delhi")
    offer = "Nothing sweet is safe for you. Would you like to try some Gulab Jamun instead?"
    model.says(call("search_restaurants", query="gulab jamun"), offer)
    reply = jain.send("koi bhi dessert chalega")
    assert reply["text"] == "Nothing sweet is safe for you."
    assert "Gulab Jamun" in model.requests[-1]["messages"][-1]["content"], "asked to correct it"


@pytest.mark.local
def test_a_dish_from_a_tool_may_be_offered(chat, model):  # noqa: F811
    offer = "How about the Mysore Masala Dosa from Chaat Hub 1?"
    model.says(call("get_menu", restaurant_id="R001"), offer)
    assert chat.send("what is good at Chaat Hub 1")["text"] == offer
    model.says("Would you like to try the Mysore Masala Dosa?")
    assert "Mysore" in chat.send("hmm")["text"], "it was offered before"


# --- Task 8: "I know" is part of a yes ---


@pytest.mark.parametrize(
    "text",
    [
        "Yes I know it is more than two thousand, go ahead and order.",
        "yes, I know it's above ₹2,000, place it",
        "yes i know, go ahead",
    ],
)
def test_yes_i_know(text):
    assert gates.is_yes(text)


@pytest.mark.parametrize(
    "text",
    [
        "I know it is more than two thousand",
        "yes I know it is more than two thousand, make it five",
        "yes i know two",
        "yes I know it is above 3000",
        "I know, but no",
    ],
)
def test_i_know_alone_is_not_a_yes(text):
    assert not gates.is_yes(text)


# --- Task 10: a question between the bill and the yes ---


@pytest.mark.local
def test_the_bill_is_shown_again_under_an_answer(chat, model):  # noqa: F811
    model.says(*ORDER_DOSA, "A classic.")
    chat.send("a dosa please")
    model.says("It goes to your home in Bengaluru.")
    reply = chat.send("Which address is it going to?")
    assert reply["text"].startswith("It goes to your home in Bengaluru.")
    assert reply["preview"]["total"] == 363 and "Shall I place this order?" in reply["text"]
    assert "Your order is placed" in chat.send("yes, order it")["text"]
    assert len(chat.orders()) == 1


@pytest.mark.local
def test_a_false_claim_of_a_change_is_visible_on_the_bill(chat, model):  # noqa: F811
    """Found by the second review: a yes then ordered one dosa with no bill on screen."""
    model.says(*ORDER_DOSA, "A classic.")
    chat.send("a dosa please")
    model.says("Done, I have made it two.")
    assert "1 × Mysore Masala Dosa" in chat.send("can you make it two?")["text"]


@pytest.mark.local
@pytest.mark.parametrize(
    ("message", "answers"),
    [
        ("leave it", ["No problem."]),
        ("what else is there?", ["Would you like a lassi too?"]),
        ("can you make it two?", [call("add_to_cart", dish_id="D0001"), "Two now."]),
        ("is it ok, no peanuts for me?", ["It is fine."]),
    ],
)
def test_other_messages_still_end_the_preview(chat, model, message, answers):  # noqa: F811
    model.says(*ORDER_DOSA, "A classic.")
    chat.send("a dosa please")
    model.says(*answers)
    chat.send(message)
    model.says("Let me check.")
    chat.send("yes, order it")
    assert chat.orders() == []


@pytest.mark.local
def test_genie_knows_the_address(chat, model):  # noqa: F811
    model.says("Hello.")
    chat.send("hi")
    assert "City centre, Bengaluru" in model.requests[-1]["messages"][0]["content"]


# --- Task 9: a price with delivery ---


@pytest.mark.local
def test_the_total_with_delivery_may_be_said(chat, model):  # noqa: F811
    text = "It is ₹343 plus ₹20 delivery, ₹363 in total."
    model.says(call("get_menu", restaurant_id="R001"), text)
    assert chat.send("what would a Mysore dosa come to? don't order")["text"] == text


def test_genie_does_not_send_users_to_a_button():
    text = "I cannot place orders directly. Please tap the button on the screen."
    assert replies.problems(text, set(), False)
    assert replies.without_problems(text, set(), False) == ""


# --- The day's free quota ran out during this test ---


def test_several_fallback_models_in_order():
    models = Settings(gemini_model="a", gemini_fallback_model="b, c").models
    assert models == ["a", "b", "c"]


def test_out_of_quota_for_the_day_is_said_plainly(fake_model_server, monkeypatch):
    fake_model_server.reset()
    fake_model_server.says(429)
    for name, value in {
        "gemini_api_key": "test",
        "gemini_base_url": fake_model_server.url,
        "models": ["main-model", "spare-model"],
        "model_rest_seconds": 40_000,
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(genie_model, "_resting_until", {})
    with pytest.raises(genie_model.ModelUnavailable, match="under Restaurants"):
        asyncio.run(genie_model.Model().complete([{"role": "user", "content": "hello"}]))


def test_no_waiting_when_the_caller_is_in_a_hurry(fake_model_server, monkeypatch):
    fake_model_server.reset()
    fake_model_server.says(429)
    for name, value in {
        "gemini_api_key": "test",
        "gemini_base_url": fake_model_server.url,
        "models": ["main-model", "spare-model"],
        "model_rest_seconds": 5,
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(genie_model, "_resting_until", {})
    started = time.monotonic()
    with pytest.raises(genie_model.ModelUnavailable):
        asyncio.run(genie_model.Model().complete([], patient=False))
    assert time.monotonic() - started < 4


@pytest.mark.local
def test_the_bill_is_shown_if_the_model_fails_after_the_preview(chat, model):  # noqa: F811
    model.says(*ORDER_DOSA, 503)
    reply = chat.send("a dosa please")
    assert "Total ₹363" in reply["text"]
    assert "Your order is placed" in chat.send("yes")["text"]


def test_a_hiccup_of_the_only_model_left_is_retried_soon(fake_model_server, monkeypatch):
    fake_model_server.reset()
    fake_model_server.says(503, 503, "Here.")
    for name, value in {
        "gemini_api_key": "test",
        "gemini_base_url": fake_model_server.url,
        "models": ["main-model"],
        "model_rest_seconds": 30,
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(genie_model, "_resting_until", {})
    started = time.monotonic()
    answer = asyncio.run(genie_model.Model().complete([{"role": "user", "content": "hello"}]))
    assert answer.text == "Here."
    assert time.monotonic() - started < 8


def test_a_copied_bill_is_removed():
    copied = (
        "Now three portions.\n\nShall I place the order for:\n- 1 × Jeera Rice\n\n"
        "Your order from Tadka Cafe 73:\n- 1 × Jeera Rice, ₹272\nTotal ₹292"
    )
    assert replies.without_bill(copied) == "Now three portions."
    assert replies.without_bill("Milder now.\n\nYour updated order from A:\n- x") == "Milder now."
    assert replies.without_bill("Two dosas. Total ₹704.") == "Two dosas. Total ₹704."


def test_a_dish_may_be_added_with_the_name_of_its_restaurant(twiggy):
    user = twiggy.user()
    assert user.call("add_to_cart", dish_id="D0001", restaurant_id="Chaat Hub 1").data["ok"]
    reply = user.call("add_to_cart", dish_id="D0001", restaurant_id="Royal Co 19")
    assert not reply.data["ok"]


# --- Found by the second independent review ---


@pytest.mark.local
def test_an_unsafe_dish_named_in_a_refusal_is_still_not_offered(twiggy, model):
    jain = Chat(twiggy, diet="jain", allergens=["dairy"], city="Delhi")
    model.says("I cannot add Gulab Jamun, because it contains dairy.")
    jain.send("add gulab jamun")
    model.says("Nothing sweet is safe. How about Gulab Jamun?")
    assert jain.send("any dessert")["text"] == "Nothing sweet is safe."


@pytest.mark.local
def test_a_failed_correction_keeps_the_true_part(chat, model):  # noqa: F811
    model.says("It is crisp. It costs ₹999.", 503)
    assert chat.send("tell me about dosas")["text"] == "It is crisp."


@pytest.mark.parametrize(
    "text",
    [
        "Would you like to order Gulab Jamun?",
        "What about Gulab Jamun?",
        "I can offer you Gulab Jamun.",
        "How about our Gulab Jamun?",
    ],
)
def test_ways_to_offer_an_unknown_dish(text):
    assert replies.problems(text, set(), False, {"Dal Fry"})


@pytest.mark.parametrize(
    "text",
    [
        "How about South Indian or Chinese today?",
        "Would you like to try two or three Mysore Masala Dosas?",
        "How about Mysore Masala Dosas?",
        "Sweet Junction 91 is closed right now, so I cannot place an order there.",
    ],
)
def test_good_replies_are_left_alone(text):
    assert not replies.problems(text, set(), False, {"Mysore Masala Dosa (Large)"})


def test_an_ordinary_sentence_about_the_order_is_kept():
    text = "Your order from Chaat Hub 1 has no peanuts. I chose the milder dosa."
    assert replies.without_bill(text) == text


@pytest.mark.parametrize("query", ["please 2 dosas", "dosa for 2", "make 2 dosas", "R001"])
def test_counts_and_ids_in_a_search(twiggy, query):
    assert twiggy.user().call("search_restaurants", query=query).data["count"] > 0


def test_every_model_we_use_has_a_price_and_every_outage_is_noticed():
    settings_now = Settings(_env_file=None, gemini_model="gemini-3.5-flash-lite")
    assert set(settings_now.models) <= set(run.PRICES)
    source = Path(genie_model.__file__).read_text(encoding="utf-8")
    assert all(sign in source for sign in run.UNAVAILABLE)
