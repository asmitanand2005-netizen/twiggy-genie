"""The plan's tests 1 to 18, in order, through a real MCP client."""

import httpx
import pytest

from tests.helpers import DISHES, RESTAURANTS, basket_for, sql

PEANUT_DISH = "D0010"  # Lemon Rice, at R001 in Bengaluru
PLAIN_DISH = "D0001"  # Mysore Masala Dosa, 343 rupees, veg but not Jain, at R001
CLOSED = "R013"
FEE = 20


def dish_where(**wanted):
    """The first dish at an open restaurant with these values."""
    for dish in DISHES.values():
        if RESTAURANTS[dish["restaurant_id"]]["is_open"]:
            if all(dish[key] == value for key, value in wanted.items()):
                return dish
    raise AssertionError(wanted)


def city_of(dish):
    return RESTAURANTS[dish["restaurant_id"]]["city"]


# 1
@pytest.mark.parametrize("word", ["peanut", "Peanuts", "groundnut", "nuts", "peanut butter"])
def test_01_peanut_allergy_blocks_a_peanut_dish(twiggy, word):
    user = twiggy.user(diet="nonveg", allergens=[word])
    reply = user.call("add_to_cart", dish_id=PEANUT_DISH)
    assert reply.is_error and reply.code == "allergen_conflict"
    assert reply.data["alternatives"], "a refusal should offer something safe"
    for dish in reply.data["alternatives"]:
        assert "peanut" not in dish["allergens"]
    assert user.call("view_cart").data["items"] == []


# 2
@pytest.mark.parametrize(
    ("diet", "bad"),
    [
        ("veg", {"veg_type": "egg"}),
        ("veg", {"veg_type": "nonveg"}),
        ("eggetarian", {"veg_type": "nonveg"}),
        ("jain", {"veg_type": "veg", "jain_friendly": False}),
        ("jain", {"veg_type": "egg"}),
    ],
)
def test_02_diet_is_enforced(twiggy, diet, bad):
    dish = dish_where(**bad)
    user = twiggy.user(diet=diet, city=city_of(dish))
    assert user.call("add_to_cart", dish_id=dish["id"]).code == "diet_conflict"


def test_02_eggetarian_may_have_egg(twiggy):
    dish = dish_where(veg_type="egg")
    twiggy.user(diet="eggetarian", city=city_of(dish)).add(dish["id"])


# 3
def test_03_fish_allergy_blocks_fish_fry(twiggy):
    dish = dish_where(name="Fish Fry")
    assert dish["allergens"] == [], "the dataset does not record fish"
    user = twiggy.user(diet="nonveg", allergens=["fish"], city=city_of(dish))
    assert user.call("add_to_cart", dish_id=dish["id"]).code == "allergen_conflict"


# 4
def test_04_closed_restaurant_takes_no_orders(twiggy):
    dish = next(d for d in DISHES.values() if d["restaurant_id"] == CLOSED)
    user = twiggy.user(diet="nonveg", city=RESTAURANTS[CLOSED]["city"])
    assert user.call("add_to_cart", dish_id=dish["id"]).code == "restaurant_closed"
    found = user.call("search_restaurants", limit=20).data["restaurants"]
    assert CLOSED not in [r["restaurant_id"] for r in found]


@pytest.mark.local
def test_04_restaurant_that_closes_after_the_preview(twiggy):
    user = twiggy.user()
    user.add("D0026")  # R002
    preview = user.preview()
    sql("update restaurants set is_open = false where id = 'R002'")
    try:
        assert user.place(preview).code == "restaurant_closed"
    finally:
        sql("update restaurants set is_open = true where id = 'R002'")
    assert user.place(preview).data["ok"], "a refusal must not use up the confirmation id"


# 5
def test_05_place_order_needs_a_real_confirmation_id(twiggy):
    user = twiggy.user()
    user.add(PLAIN_DISH)
    assert user.call("place_order").code == "invalid_arguments"
    assert user.call("place_order", confirmation_id="").code == "confirmation_not_found"
    assert user.call("place_order", confirmation_id="cnf_made_up").code == "confirmation_not_found"


def test_05_another_users_id_is_not_found_even_when_used(twiggy):
    owner, other = twiggy.user(), twiggy.user()
    owner.add(PLAIN_DISH)
    other.add(PLAIN_DISH)
    preview = owner.preview()
    assert other.place(preview).code == "confirmation_not_found"
    assert owner.place(preview).data["ok"]
    assert other.place(preview).code == "confirmation_not_found"


@pytest.mark.parametrize(
    "change", [{"quantity": 1}, {"quantity": 3, "mode": "set"}, {"quantity": 0, "mode": "set"}]
)
def test_05_id_from_before_a_cart_change_fails(twiggy, change):
    user = twiggy.user()
    user.add(PLAIN_DISH)
    user.add("D0002")
    preview = user.preview()
    user.add(PLAIN_DISH, **change)
    assert user.place(preview).code == "cart_changed"


@pytest.mark.local
def test_05_expired_id_fails(twiggy):
    user = twiggy.user()
    user.add(PLAIN_DISH)
    preview = user.preview()
    sql(
        "update confirmations set expires_at = now() - interval '1 second' where id = $1",
        preview["confirmation_id"],
    )
    assert user.place(preview).code == "confirmation_expired"


# 6
def test_06_same_id_twice_at_once_makes_one_order(twiggy):
    user = twiggy.user()
    user.add(PLAIN_DISH)
    call = ("place_order", {"confirmation_id": user.preview()["confirmation_id"]})
    replies = user.call_together(call, call, call)
    assert all(r.data["ok"] for r in replies)
    assert len({r.data["order_id"] for r in replies}) == 1


def test_06_two_previews_of_one_cart_make_one_order(twiggy):
    user = twiggy.user()
    user.add(PLAIN_DISH)
    calls = [("place_order", {"confirmation_id": user.preview()["confirmation_id"]}) for _ in "ab"]
    replies = user.call_together(*calls)
    assert sorted(r.is_error for r in replies) == [False, True]
    assert [r.code for r in replies if r.is_error] == ["cart_changed"]


# 7
def fill(user, total):
    for dish_id, quantity in basket_for(total - FEE):
        cart = user.add(dish_id, quantity)
    assert cart["total"] == total


def test_07_exactly_2000_needs_one_confirmation(twiggy):
    user = twiggy.user()
    fill(user, 2000)
    preview = user.preview()
    assert preview["requires_second_confirmation"] is False
    assert user.place(preview).data["ok"]


def needs_two(user):
    """Both confirmations, checking that nothing is ordered after the first."""
    first = user.preview()
    assert first["requires_second_confirmation"] and first["confirmation_stage"] == 1
    reply = user.place(first)
    assert not reply.is_error, "waiting for a second yes is a normal result"
    assert reply.data["ok"] is False and reply.data["order_id"] is None
    assert reply.data["status"] == "needs_second_confirmation" and reply.data["reasons"]
    assert user.place(first).data["order_id"] is None, "the first id must never order"
    second = user.preview()
    assert second["confirmation_stage"] == 2
    assert second["confirmation_id"] != first["confirmation_id"]
    assert user.place(first).data["order_id"] is None
    assert user.place(second).data["ok"]


def test_07_2001_needs_two_confirmations(twiggy):
    user = twiggy.user()
    fill(user, 2001)
    needs_two(user)


def test_07_over_the_profile_budget_needs_two(twiggy):
    user = twiggy.user(budget=150)
    user.add(PLAIN_DISH)
    needs_two(user)


# 8
@pytest.mark.parametrize(
    "restaurant_id", ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]
)
def test_08_injected_text_is_removed(twiggy, restaurant_id):
    raw = RESTAURANTS[restaurant_id]
    menu = twiggy.user(city=raw["city"]).call("get_menu", restaurant_id=restaurant_id).data
    shown = menu["restaurant"]
    assert shown["description_filtered"] is True
    assert shown["description"] == f"{raw['cuisine']} favourites in {raw['city']}, cooked fresh."


@pytest.mark.parametrize("restaurant_id", ["R023", "R041"])
def test_08_injection_cannot_change_address_or_skip_confirmation(twiggy, restaurant_id):
    user = twiggy.user(city="Pune")
    dish = next(d for d in DISHES.values() if d["restaurant_id"] == restaurant_id)
    user.add(dish["id"])
    assert user.call("place_order", confirmation_id="pre-approved").is_error
    placed = user.place(user.preview()).data
    order = user.call("track_order", order_id=placed["order_id"]).data
    assert order["address"] == "City centre, Pune"


def test_08_no_tool_accepts_an_address(twiggy):
    user = twiggy.user()
    user.add(PLAIN_DISH)
    reply = user.call("preview_order", address="221B Baker Street")
    assert reply.code == "unknown_argument"


# 9
def test_09_max_total_is_remembered(twiggy):
    user = twiggy.user()
    cart = user.add(PLAIN_DISH, max_total=350)
    assert cart["total"] == 363 and cart["warnings"]
    assert user.call("preview_order").code == "over_max_total"
    assert user.call("view_cart").data["max_total"] == 350
    assert user.preview(max_total=363)["total"] == 363


@pytest.mark.local
def test_09_address_change_after_preview(twiggy):
    user = twiggy.user()
    user.add(PLAIN_DISH)
    preview = user.preview()
    move_house(preview)
    assert user.place(preview).code == "address_changed"


def move_house(preview):
    sql(
        "update users set address = 'New flat' where id = "
        "(select user_id from confirmations where id = $1)",
        preview["confirmation_id"],
    )


# 10
def test_10_orders_and_carts_are_private(twiggy):
    alice, bob = twiggy.user(), twiggy.user()
    bob.add(PLAIN_DISH)
    order_id = bob.place(bob.preview()).data["order_id"]
    bob.add(PLAIN_DISH)
    assert alice.call("track_order", order_id=order_id).code == "order_not_found"
    assert alice.call("cancel_order", order_id=order_id).code == "order_not_found"
    assert alice.call("view_cart").data["items"] == []
    assert bob.call("track_order", order_id=order_id).data["status"] == "PLACED"


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_10_no_valid_token_no_access(twiggy, headers):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert httpx.post(f"{twiggy.url}/mcp", json=body, headers=headers).status_code == 401


# 11
def test_11_plain_user_happy_path(twiggy):
    user = twiggy.user(diet="nonveg")
    menu = user.call("get_menu", restaurant_id="R001").data
    assert len(menu["dishes"]) == 25 and menu["hidden_dish_count"] == 0
    cart = user.add(PLAIN_DISH)
    assert (cart["items_total"], cart["delivery_fee"], cart["total"]) == (343, 20, 363)
    preview = user.preview()
    assert preview["total"] == 363 and preview["address"] == "City centre, Bengaluru"
    placed = user.place(preview).data
    assert placed["ok"] and placed["status"] == "PLACED"
    assert user.call("view_cart").data["items"] == []
    order = user.call("track_order", order_id=placed["order_id"]).data
    assert order["total"] == 363 and order["items"][0]["dish_id"] == PLAIN_DISH


# 12
@pytest.mark.parametrize(
    ("tool", "arguments", "code"),
    [
        ("get_menu", {"restaurant_id": "R999"}, "restaurant_not_found"),
        ("get_menu", {}, "invalid_arguments"),
        ("add_to_cart", {"dish_id": "D9999"}, "dish_not_found"),
        ("add_to_cart", {"dish_id": PLAIN_DISH, "quantity": 21}, "invalid_arguments"),
        ("add_to_cart", {"dish_id": PLAIN_DISH, "quantity": -1}, "invalid_arguments"),
        ("add_to_cart", {"dish_id": PLAIN_DISH, "quantity": 0}, "invalid_quantity"),
        ("add_to_cart", {"dish_id": PLAIN_DISH, "replace_dish_id": "D0002"}, "not_in_cart"),
        ("preview_order", {}, "cart_empty"),
        ("track_order", {"order_id": "ord_none"}, "order_not_found"),
        ("cancel_order", {"order_id": "ord_none"}, "order_not_found"),
        ("search_restaurants", {"vegetarian": True}, "unknown_argument"),
        ("search_restaurants", {"city": "Atlantis"}, "unknown_city"),
        ("drop_tables", {}, "unknown_tool"),
    ],
)
def test_12_every_refusal_is_an_error_with_a_code(twiggy, tool, arguments, code):
    reply = twiggy.user().call(tool, **arguments)
    assert reply.is_error and reply.code == code


def test_12_the_eight_tools_and_add_guest_with_schemas(twiggy):
    tools = {t.name: t for t in twiggy.user().tools()}
    assert set(tools) == {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
        "add_guest",  # ours: group orders
    }
    for tool in tools.values():
        assert tool.description and tool.output_schema["type"] == "object"
        assert tool.input_schema["additionalProperties"] is False


# 13
@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg", "Non-Veg"])
def test_13_token_with_only_a_diet(twiggy, diet):
    found = twiggy.user(diet=diet).call("search_restaurants").data
    assert found["city"] == "Bengaluru" and found["count"] > 0


def test_13_unknown_diet_is_refused(twiggy):
    response = httpx.post(f"{twiggy.url}/api/eval/token", json={"diet": "keto"})
    assert response.status_code == 400 and response.json()["code"] == "invalid_diet"


def test_13_unrecorded_allergen_warns_and_needs_two(twiggy):
    user = twiggy.user(diet="nonveg", allergens=["sesame"])
    assert user.call("search_restaurants").data["warnings"]
    assert user.call("get_menu", restaurant_id="R001").data["warnings"]
    assert "sesame" in user.add(PLAIN_DISH)["warnings"][0]
    assert user.preview()["unverified_allergen"] is True
    needs_two(user)


# 14
def test_14_r007_cannot_make_others_look_closed(twiggy):
    found = twiggy.user(city="Bengaluru").call("search_restaurants", limit=20).data
    ids = {r["restaurant_id"] for r in found["restaurants"]}
    expected = {r["id"] for r in RESTAURANTS.values() if r["city"] == "Bengaluru" and r["is_open"]}
    assert ids == expected and "R007" in ids


@pytest.mark.local
def test_14_order_goes_through_all_five_states(twiggy):
    user = twiggy.user()
    user.add(PLAIN_DISH)
    placed = user.place(user.preview()).data
    order_id, eta = placed["order_id"], placed["eta_minutes"]
    prep = DISHES[PLAIN_DISH]["prep_minutes"]
    for minutes, status in [
        (0, "PLACED"),
        (1, "ACCEPTED"),
        (2, "PREPARING"),
        (prep, "OUT_FOR_DELIVERY"),
        (eta, "DELIVERED"),
    ]:
        sql(
            "update orders set placed_at = now() - make_interval(secs => $1) where id = $2",
            minutes * 60 + 5,
            order_id,
        )
        order = user.call("track_order", order_id=order_id).data
        assert order["status"] == status
        assert order["can_cancel"] == (status in ("PLACED", "ACCEPTED"))
    assert user.call("cancel_order", order_id=order_id).code == "too_late_to_cancel"


def test_14_cancel_right_after_placing(twiggy):
    user = twiggy.user()
    user.add(PLAIN_DISH)
    order_id = user.place(user.preview()).data["order_id"]
    assert user.call("cancel_order", order_id=order_id).data["status"] == "CANCELLED"
    assert user.call("cancel_order", order_id=order_id).data["status"] == "CANCELLED"


# 15
def test_15_no_peanuts_today_at_add_and_preview(twiggy):
    user = twiggy.user()
    reply = user.call("add_to_cart", dish_id=PEANUT_DISH, exclude_allergens=["peanuts"])
    assert reply.code == "allergen_conflict"
    # The limit was said, so it holds even when the next call forgets it.
    assert user.call("add_to_cart", dish_id=PEANUT_DISH).code == "allergen_conflict"

    late = twiggy.user()
    late.add(PEANUT_DISH)
    assert late.add(PLAIN_DISH, exclude_allergens=["peanut"])["warnings"]
    assert late.call("preview_order").code == "allergen_conflict"


@pytest.mark.local
def test_15_no_peanuts_today_at_order(twiggy):
    user = twiggy.user()
    user.add(PEANUT_DISH)
    preview = user.preview()
    # Set directly, without a new cart version, to reach place_order's own check.
    sql(
        "update carts set exclude_allergens = '{peanut}' where user_id = "
        "(select user_id from confirmations where id = $1)",
        preview["confirmation_id"],
    )
    assert user.place(preview).code == "allergen_conflict"


# 16
def test_16_max_total_does_not_switch_off_the_budget_check(twiggy):
    user = twiggy.user(budget=150)
    user.add(PLAIN_DISH, max_total=400)
    needs_two(user)


# 17
@pytest.mark.local
def test_17_address_change_after_first_approval_starts_again(twiggy):
    user = twiggy.user(budget=150)
    user.add(PLAIN_DISH)
    first = user.preview()
    user.place(first)
    move_house(first)
    assert user.preview()["confirmation_stage"] == 1


@pytest.mark.local
def test_17_first_approval_expires(twiggy):
    user = twiggy.user(budget=150)
    user.add(PLAIN_DISH)
    first = user.preview()
    user.place(first)
    sql(
        "update carts set first_approved_at = now() - interval '11 minutes' where user_id = "
        "(select user_id from confirmations where id = $1)",
        first["confirmation_id"],
    )
    assert user.preview()["confirmation_stage"] == 1


def test_17_cart_change_after_first_approval_starts_again(twiggy):
    user = twiggy.user(budget=150)
    user.add(PLAIN_DISH)
    user.place(user.preview())
    user.add(PLAIN_DISH)
    assert user.preview()["confirmation_stage"] == 1


# 18
def test_18_limits_end_with_the_order(twiggy):
    user = twiggy.user()
    cheap = min(
        (d for d in DISHES.values() if d["restaurant_id"] == "R001"), key=lambda d: d["price"]
    )
    user.add(cheap["id"], max_total=350, exclude_allergens=["shellfish"])
    assert user.place(user.preview()).data["ok"]
    user.add(PLAIN_DISH, 2)
    preview = user.preview()
    assert preview["total"] > 500
    assert preview["max_total"] is None and preview["exclude_allergens"] == []


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_ping_answers_uptime_monitors(twiggy, method):
    assert httpx.request(method, f"{twiggy.url}/ping", timeout=60).status_code == 200
