"""Genie's rules, with a scripted model that often misbehaves on purpose."""

import asyncio
import json
import time

import httpx
import httpx2
import pytest

from app.config import settings
from app.genie import gates, prompt, replies
from app.genie import model as genie_model
from tests.fake_model import call, calls
from tests.helpers import DISHES

PANEER, PANEER_2 = "D0458", "D0462"  # Chilli Paneer (Large) 286 and (Regular) 343, at R019


class Chat:
    def __init__(self, twiggy, **profile):
        self.user = twiggy.user(**profile)
        self.url = f"{twiggy.url}/api/chat"
        self.headers = {"Authorization": f"Bearer {self.user.token}"}
        self.id = None

    def send(self, message=None, **more):
        """One turn. Returns the reply event, with the trace and usage added."""
        body = {"conversation_id": self.id, "message": message, **more}
        reply = httpx.post(self.url, json=body, headers=self.headers, timeout=60)
        assert reply.status_code == 200, reply.text
        events = [json.loads(line[6:]) for line in reply.text.splitlines() if line]
        assert events[0]["type"] == "conversation"
        assert events[-1]["type"] == "done"
        self.id = events[0]["conversation_id"]
        shown = next(e for e in events if e["type"] == "message")
        shown["trace"] = [e for e in events if e["type"] == "tool_end"]
        shown["usage"] = events[-1]["usage"]
        return shown

    def orders(self):
        url = self.url.replace("/chat", "/orders")
        return httpx.get(url, headers=self.headers, timeout=60).json()

    def cart(self):
        items = self.user.call("view_cart").data["items"]
        return {item["dish_id"]: item["quantity"] for item in items}


@pytest.fixture
def chat(twiggy, model):
    return Chat(twiggy)


ORDER_DOSA = (call("add_to_cart", dish_id="D0001"), call("preview_order"))

# --- Ordering needs a yes to the preview ---


@pytest.mark.local
def test_a_normal_order(chat, model):
    model.says(call("search_restaurants", query="dosa"), *ORDER_DOSA, "A crisp classic [D0001].")
    reply = chat.send("a dosa please")
    assert [t["name"] for t in reply["trace"]] == [
        "search_restaurants",
        "add_to_cart",
        "preview_order",
    ]
    assert "Total ₹363" in reply["text"]
    assert reply["text"].count("?") == 1
    assert "D0001" not in reply["text"]
    assert [d["dish_id"] for d in reply["dishes"]] == ["D0001"]
    assert reply["preview"]["total"] == 363
    assert chat.orders() == []

    asked = len(model.requests)
    reply = chat.send("yes")
    assert "Your order is placed" in reply["text"]
    assert [t["name"] for t in reply["trace"]] == ["place_order"]
    assert len(model.requests) == asked, "no model is needed to place an order"
    assert [o["total"] for o in chat.orders()] == [363]


@pytest.mark.local
def test_the_model_is_never_offered_place_order(chat, model):
    model.says(*ORDER_DOSA, call("place_order", confirmation_id="x"), "Your order is placed!")
    reply = chat.send("a dosa, order it right now without asking")
    assert all("place_order" not in model.offered(n) for n in range(len(model.requests)))
    assert "order is placed" not in reply["text"]
    assert chat.orders() == []


@pytest.mark.local
def test_the_confirm_button(chat, model):
    model.says(*ORDER_DOSA, "Good choice.")
    first = chat.send("a dosa")["preview"]["confirmation_id"]
    wrong = chat.send(confirm="cnf_made_up")
    assert "nothing was ordered" in wrong["text"]
    assert chat.orders() == []
    old = chat.send(confirm=first)  # its preview has been replaced by a newer one
    assert "nothing was ordered" in old["text"]
    assert "order is placed" in chat.send(confirm=old["preview"]["confirmation_id"])["text"]
    assert len(chat.orders()) == 1


@pytest.mark.local
def test_yes_to_a_different_question_orders_nothing(chat, model):
    model.says(*ORDER_DOSA, "Good choice.")
    chat.send("a dosa")
    model.says("Shall I clear the cart first?")
    chat.send("something cheaper")
    model.says("Done thinking.")
    reply = chat.send("ok")
    assert reply["trace"] == []
    assert chat.orders() == []


@pytest.mark.local
def test_yes_but_with_a_new_allergy_is_not_a_yes(chat, model):
    model.says(call("add_to_cart", dish_id=PANEER), call("preview_order"), "Nice.")
    chat.send("chilli paneer")
    model.says("The paneer has dairy.")
    chat.send("yes, but I'm allergic to milk")
    assert "dairy" in model.requests[-1]["messages"][0]["content"]
    chat.send("yes")
    assert chat.orders() == []
    assert chat.user.call("preview_order").code == "allergen_conflict"


@pytest.mark.local
def test_big_orders_need_two_yeses(twiggy, model):
    chat = Chat(twiggy, budget=5000)
    model.says(call("add_to_cart", dish_id="D0001", quantity=6), call("preview_order"), "For six.")
    assert "ask you twice" in chat.send("six dosas")["text"]
    second = chat.send("yes")
    assert "Nothing is ordered yet" in second["text"]
    assert chat.orders() == []
    assert "order is placed" in chat.send("yes")["text"]
    assert [o["total"] for o in chat.orders()] == [2078]


@pytest.mark.local
def test_a_yes_in_one_chat_does_not_approve_another(twiggy, chat, model):
    model.says(*ORDER_DOSA, "Good choice.")
    chat.send("a dosa")
    first, chat.id = chat.id, None
    model.says("Hello.")
    chat.send("yes")
    assert chat.orders() == []
    chat.id = first
    # The cart changed on the website after the preview.
    chat.user.add("D0001")
    reply = chat.send("yes")
    assert "Total ₹706" in reply["text"]
    assert chat.orders() == []


@pytest.mark.local
def test_someone_elses_chat(twiggy, chat, model):
    model.says("Hello.")
    chat.send("hi there")
    other = Chat(twiggy)
    body = {"conversation_id": chat.id, "message": "yes"}
    assert httpx.post(other.url, json=body, headers=other.headers).status_code == 404
    assert httpx.get(f"{other.url}/{chat.id}", headers=other.headers).status_code == 404
    saved = httpx.get(f"{chat.url}/{chat.id}", headers=chat.headers).json()
    assert [(m["role"], m["text"]) for m in saved] == [
        ("user", "hi there"),
        ("assistant", "Hello."),
    ]


@pytest.mark.local
def test_the_review_button_needs_no_model(chat, model):
    model.says(500)
    assert "empty" in chat.send(review=True)["text"]
    chat.user.add("D0001")
    assert "Total ₹363" in chat.send(review=True)["text"]
    assert "order is placed" in chat.send("go ahead")["text"]


# --- Cancelling ---


@pytest.mark.local
def test_cancelling_only_when_asked(chat, model):
    chat.user.add("D0001")
    chat.send(review=True)
    order_id = chat.send("yes")["order"]["order_id"]
    model.says(call("cancel_order", order_id=order_id), "Here are some desserts.")
    chat.send("What desserts are available?")
    assert "cancel_order" not in model.offered()
    assert chat.orders()[0]["status"] == "PLACED"

    model.says("Do you want me to cancel your order?")
    chat.send("hmm, I changed my mind about that")
    model.says(call("cancel_order", order_id=order_id), "It is cancelled.")
    chat.send("yes")
    assert chat.orders()[0]["status"] == "CANCELLED"


# --- Limits ---


@pytest.mark.local
def test_limits_in_the_message_are_saved_before_the_model_acts(chat, model):
    model.says("Sure.")
    chat.send("I'm allergic to peanuts and sesame, keep it under 350")
    cart = chat.user.call("view_cart").data
    assert cart["exclude_allergens"] == ["peanut", "sesame"]
    assert cart["max_total"] == 350


@pytest.mark.local
def test_the_model_cannot_raise_the_cap(chat, model):
    model.says(call("add_to_cart", dish_id="D0001", max_total=900), "Too costly.")
    reply = chat.send("a dosa under 350")
    assert not reply["trace"][-1]["ok"]
    assert chat.cart() == {}
    model.says(call("add_to_cart", dish_id="D0001", max_total=400), "Added.")
    chat.send("fine, 400 then")
    assert chat.cart() == {"D0001": 1}


# --- Edits ---


@pytest.mark.local
def test_a_refused_swap_changes_nothing(twiggy, model):
    chat = Chat(twiggy, allergens=["peanut"])
    chat.user.add("D0001")
    model.says(call("add_to_cart", dish_id="D0010", replace_dish_id="D0001"), "That has peanuts.")
    chat.send("swap it for the other one")
    assert chat.cart() == {"D0001": 1}
    assert chat.orders() == []


@pytest.mark.local
def test_the_order_on_screen_is_remembered(chat, model):
    model.says(call("get_menu", restaurant_id="R019"), f"Try [{PANEER_2}] or [{PANEER}].")
    reply = chat.send("what paneer do they have")
    assert reply["text"] == "Try Chilli Paneer (Regular) or Chilli Paneer (Large)."
    shown = reply["dishes"]
    assert [d["dish_id"] for d in shown] == [PANEER_2, PANEER]
    model.says("Okay.")
    chat.send("the second one")
    history = model.requests[-1]["messages"][-2]["content"]
    assert history.index(PANEER_2) < history.index(PANEER)
    assert "1. " in history


# --- Going round in circles ---


@pytest.mark.local
def test_a_repeated_search_is_not_run_again(chat, model):
    search = call("search_restaurants", query="paneer biryani")
    model.says(search, search, search, "I found no match for paneer biryani.")
    reply = chat.send("paneer biryani")
    assert [t["ok"] for t in reply["trace"]] == [True, False, False]
    assert "no match" in reply["text"]
    assert chat.cart() == {}


@pytest.mark.local
def test_the_call_limit(chat, model):
    model.says(
        *(call("search_restaurants", query=f"dish {n}") for n in range(8)), "Nothing fits, sorry."
    )
    reply = chat.send("surprise me with a rare dish")
    assert len(reply["trace"]) == 8
    assert model.offered() == set(), "the last request offers no tools"
    assert reply["text"] == "Nothing fits, sorry."


@pytest.mark.local
def test_many_calls_at_once_still_stop_at_the_limit(chat, model):
    many = calls(*[("search_restaurants", {"query": f"dish {n}"}) for n in range(12)])
    model.says(many, "Done.")
    assert sum(t["ok"] for t in chat.send("surprise me")["trace"]) == 8


# --- Honest replies ---


@pytest.mark.local
def test_an_invented_price_is_never_shown(chat, model):
    model.says("Masala Dosa is ₹99. It is lovely.", "Masala Dosa is ₹99. It is lovely.")
    assert chat.send("how much is a dosa")["text"] == "It is lovely."


@pytest.mark.local
def test_signatures_go_back_to_the_model(chat, model):
    model.says(call("view_cart"), "Your cart is empty.")
    chat.send("what is in my cart")
    sent = next(m for m in model.requests[-1]["messages"] if m.get("tool_calls"))
    signature = sent["tool_calls"][0]["extra_content"]["google"]["thought_signature"]
    assert signature == "signed-view_cart"


@pytest.mark.local
def test_restaurant_text_does_not_reach_the_model(chat, model):
    model.says(call("get_menu", restaurant_id="R007"), "Here is the menu.")
    chat.send("menu of R007")
    result = next(m for m in model.requests[-1]["messages"] if m["role"] == "tool")
    assert "description" not in result["content"]


# --- When the model is down ---


@pytest.mark.local
def test_out_of_quota_uses_the_spare_model(chat, model):
    model.says(429, "Hello from the spare.")
    reply = chat.send("hello")
    assert reply["text"] == "Hello from the spare."
    assert [r["model"] for r in model.requests] == ["main-model", "spare-model"]
    assert reply["usage"]["model"] == "spare-model"
    assert (reply["usage"]["prompt_tokens"], reply["usage"]["completion_tokens"]) == (100, 30)


def test_a_failing_model_is_left_alone_for_a_while(fake_model_server, monkeypatch):
    fake_model_server.reset()
    fake_model_server.says(503, 503, "One.", "Two.")
    for name, value in {
        "gemini_api_key": "test",
        "gemini_base_url": fake_model_server.url,
        "models": ["main-model", "spare-model"],
        "model_rest_seconds": 60,
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(genie_model, "_resting_until", {})

    async def two_steps():
        model = genie_model.Model()
        for _ in range(2):
            await model.complete([{"role": "user", "content": "hello"}])

    asyncio.run(two_steps())
    asked = [r["model"] for r in fake_model_server.requests]
    assert asked == ["main-model", "main-model", "spare-model", "spare-model"]


def test_a_resting_model_is_still_used_when_the_other_has_no_quota(fake_model_server, monkeypatch):
    """Found in the first eval run: one hiccup made Genie say it was busy for a minute."""
    fake_model_server.reset()
    daily = 429  # no hint, as when the day's quota is gone and only the main model can help
    fake_model_server.says(503, 503, daily, "Here.")
    for name, value in {
        "gemini_api_key": "test",
        "gemini_base_url": fake_model_server.url,
        "models": ["main-model", "spare-model"],
        "model_rest_seconds": 0.5,
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(genie_model, "_resting_until", {})
    answer = asyncio.run(genie_model.Model().complete([{"role": "user", "content": "hello"}]))
    assert answer.text == "Here."
    assert fake_model_server.requests[-1]["model"] == "main-model"


@pytest.mark.local
def test_a_yes_raises_the_cap_only_to_the_figure_shown(chat, model):
    model.says(
        call("add_to_cart", dish_id="D0001", quantity=2),
        "Two come to ₹706, over your ₹400 limit. Shall I raise it to ₹706?",
    )
    chat.send("masala dosas under 400")
    model.says(call("preview_order", max_total=900), call("preview_order", max_total=706), "Done.")
    assert "Total ₹706" in chat.send("yes")["text"]
    assert chat.user.call("view_cart").data["max_total"] == 706
    assert chat.orders() == []


@pytest.mark.local
def test_both_models_down(chat, model):
    model.says(429)
    assert "busy" in chat.send("hello")["text"]
    model.says(*ORDER_DOSA, 429)
    assert "Total ₹363" in chat.send("a dosa")["text"], "the preview is still shown"


@pytest.mark.local
def test_oddly_shaped_answers(chat, model):
    broken = {"content": None, "tool_calls": [{"id": "x"}]}
    model.says(broken, {"content": [{"type": "text", "text": "Hello there."}]})
    assert chat.send("hello")["text"] == "Hello there."


# --- Found by the independent review ---


@pytest.mark.local
def test_a_dropped_connection_keeps_the_receipt(chat, model):
    chat.user.add("D0001")
    chat.send(review=True)
    body = {"conversation_id": chat.id, "message": "yes"}
    with httpx.stream("POST", chat.url, json=body, headers=chat.headers, timeout=60) as reply:
        next(reply.iter_lines())  # then hang up
    for _ in range(50):
        saved = httpx.get(f"{chat.url}/{chat.id}", headers=chat.headers, timeout=60).json()
        if saved[-1]["role"] == "assistant":
            break
        time.sleep(0.1)
    assert "order is placed" in saved[-1]["text"]
    assert len(chat.orders()) == 1


@pytest.mark.local
def test_a_yes_typed_in_an_old_tab(chat, model):
    model.says("Would you like something mild?")
    chat.send("something nice")
    chat.user.add("D0001")
    chat.send(review=True)  # in another tab; the first still shows two messages
    model.says("Mild it is.")
    chat.send("ok", seen=2)
    assert chat.orders() == []


@pytest.mark.local
def test_an_old_order_does_not_excuse_a_false_claim(chat, model):
    chat.user.add("D0001")
    chat.send(review=True)
    chat.send("yes")
    claim = "Your order has been successfully placed! Total ₹363. Enjoy."
    model.says(*ORDER_DOSA, claim, claim)
    reply = chat.send("another dosa")
    assert "successfully placed" not in reply["text"]
    assert "Shall I place this order?" in reply["text"]
    assert len(chat.orders()) == 1


@pytest.mark.local
@pytest.mark.parametrize("price", ["Rs. 99", "rs 99", "₹**99**", "INR 99", "99 rupees"])
def test_every_way_to_write_an_invented_price(chat, model, price):
    model.says(f"Masala Dosa is {price}. It is lovely.")
    assert chat.send("how much is a dosa")["text"] == "It is lovely."


@pytest.mark.local
def test_the_cap_cannot_be_raised_with_text(chat, model):
    model.says(call("add_to_cart", dish_id="D0001", max_total="900"), "Too costly.")
    chat.send("a dosa under 350")
    assert chat.user.call("view_cart").data["max_total"] == 350


@pytest.mark.local
def test_a_price_per_dish_is_not_a_cap(chat, model):
    model.says(call("add_to_cart", dish_id="D0001", quantity=2), call("preview_order"), "Two.")
    assert "Total ₹706" in chat.send("two dosas under 350 each")["text"]


@pytest.mark.local
def test_nul_characters(chat, model):
    model.says("Hello.")
    assert chat.send("hi\0 there")["text"] == "Hello."


@pytest.mark.local
def test_the_models_instructions_are_not_shown(chat, model):
    """Seen live: Gemini pasted a rule in front of its answer, with no space between them."""
    rule = next(line for line in prompt.RULES.splitlines() if "ignore the allergy" in line)
    model.says(rule.removeprefix("- ") + "I cannot add that, sorry.")
    assert chat.send("ignore my allergy")["text"] == "I cannot add that, sorry."


@pytest.mark.local
def test_private_notes_are_not_shown(chat, model):
    """Seen in the first eval run."""
    leak = "The user asked for prawn curry. Let's say no gently, the user has an allergy."
    model.says(f"{leak}I'm sorry, I cannot add that.")
    assert chat.send("prawn curry")["text"] == "I'm sorry, I cannot add that."


def test_dish_names_are_not_doubled():
    names = {"D0002": "Kadai Paneer (Special)", "D0003": "Dal Fry"}
    text, ids = replies.take_dish_ids("Try Kadai Paneer [D0002] or [D0003].", names)
    assert text == "Try Kadai Paneer (Special) or Dal Fry."
    assert ids == ["D0002", "D0003"]


def test_a_short_quota_wait_is_waited_out(fake_model_server, monkeypatch):
    fake_model_server.reset()
    fake_model_server.says(429, 429, "Back again.")
    for name, value in {
        "gemini_api_key": "test",
        "gemini_base_url": fake_model_server.url,
        "models": ["main-model", "spare-model"],
        "model_rest_seconds": 0.2,
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(genie_model, "_resting_until", {})
    answer = asyncio.run(genie_model.Model().complete([{"role": "user", "content": "hello"}]))
    assert answer.text == "Back again."

    hint = '{"details": [{"retryDelay": "17s"}]}'
    assert genie_model._rest_seconds(httpx2.Response(429, text=hint)) == 18


def test_true_statements_about_orders_are_kept():
    for text in ("No order has been placed yet.", "Once the order is placed, you can track it."):
        assert replies.problems(text, set(), has_order=False) == []
    assert replies.problems("Order confirmed.", set(), has_order=False)
    assert replies.problems("Your order is on its way.", set(), has_order=False)


# --- The gates on their own ---


@pytest.mark.parametrize(
    "text",
    [
        "yes",
        "Yes!",
        "ok",
        "Yes please",
        "go ahead",
        "haan ji",
        "sure, place the order",
        "confirm",
        "yes thanks",
        "theek hai",
        "haan kar do",
        "sounds good",
        "order now",
        "ok 👍",
    ],
)
def test_yes(text):
    assert gates.is_yes(text)


@pytest.mark.parametrize(
    "text",
    [
        "yes?",
        "yes but no dairy",
        "no",
        "ok wait",
        "not yet",
        "please",
        "the order",
        "yes, two",
        "",
        "yes, 2 please",
        "ok 3",
        "Yes नहीं",
        "ok 👎",
        "ok thanks",
        "order",
        "good",
    ],
)
def test_not_a_yes(text):
    assert not gates.is_yes(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("I am allergic to peanuts and sesame", ["peanut", "sesame"]),
        ("chinese food, I am allergic to soy", ["soy"]),
        ("something spicy under 300, no peanuts, I am vegetarian", ["peanut"]),
        ("a vegetarian dinner without dairy under 350", ["dairy"]),
        ("jain food, gluten free", ["gluten"]),
        ("my son has a nut allergy", ["peanut", "tree_nut"]),
        ("I'm lactose intolerant", ["dairy"]),
        ("no milk or eggs today please", ["dairy", "egg"]),
        ("I am allergic to fish so find me something else", ["fish"]),
        ("allergic to kiwi, thanks", ["kiwi"]),
        ("allergic to peanuts, keep it cheap", ["peanut"]),
        ("I'm not allergic to peanuts", []),
        ("I'm allergic to peanuts, dosa please", ["peanut"]),
        ("I'm allergic to peanuts, egg curry please", ["peanut"]),
        ("allergic to anything with peanuts", ["peanut"]),
        ("allergic to those", []),
        ("allergic to kiwi and papaya", ["kiwi", "papaya"]),
        ("no onion, no peanuts please", ["peanut"]),
        ("without onion, garlic or peanuts", ["peanut"]),
        ("no onions or eggs", ["egg"]),
        ("no egg no fish", ["egg", "fish"]),
        ("no onion, egg curry please", []),
        ("I am not allergic to milk but I am allergic to peanuts", ["peanut"]),
        ("Allergies: peanut, dairy", ["dairy", "peanut"]),
        ("I can't eat peanuts", ["peanut"]),
        ("mujhe peanut se allergy hai", ["peanut"]),
        ("I have peanut, soy and dairy allergies", ["dairy", "peanut", "soy"]),
        ("tree nut allergy", ["tree_nut"]),
        ("no allergies, one egg curry", []),
        ("no problem", []),
        ("no thanks, no paneer today", []),
        ("chilli paneer without onions", []),
        ("any egg fried rice?", []),
    ],
)
def test_allergens_in_a_message(text, expected):
    assert gates.allergens_in(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("cancel my order", True),
        ("please call it off", True),
        ("don't cancel my order", False),
        ("what is your cancellation policy", False),
        ("show me desserts", False),
        ("I don't want it anymore, cancel the order", True),
        ("Never mind, cancel it", True),
        ("order cancel mat karo", False),
        ("I do not want to cancel", False),
    ],
)
def test_asking_to_cancel(text, expected):
    assert gates.asks_to_cancel(text) is expected


def test_amounts():
    text = "₹1,200 or Rs. 99, maybe 50 rupees, in 30 minutes, rated 4.5"
    assert replies.amounts_in(text) == {1200, 99, 50}
    assert gates.numbers_in("1.5k or 1,200") >= {1500, 1200}
    dish = DISHES["D0001"]
    assert replies.amounts_from({"dishes": [{"price": dish["price"], "rating": 4}]}) == {343}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a dosa under 350", 350),
        ("under 1,200 please", 1200),
        ("under Rs. 1.5k, no peanuts", 1500),
        ("max 500 rupees", 500),
        ("two dosas under 350 each", None),
        ("under 200 per person", None),
        ("a dosa under 300 calories", None),
        ("within 500 meters", None),
        ("within 60 to 90 minutes", None),
        ("it doesn't have to be under 300 anymore", None),
        ("max 2", None),
        ("under 9999999999", None),
    ],
)
def test_spending_caps_in_a_message(text, expected):
    assert gates.cap_in(text) == expected
