"""What Genie did, in plain words: one sentence for each tool call."""

from typing import Any

from app.genie.replies import describe_guest

STATUS = {
    "PLACED": "placed",
    "ACCEPTED": "accepted",
    "PREPARING": "being cooked",
    "OUT_FOR_DELIVERY": "on the way",
    "DELIVERED": "delivered",
    "CANCELLED": "cancelled",
}


def describe(name: str, arguments: dict[str, Any], data: dict[str, Any]) -> tuple[str, bool]:
    """The sentence, and whether the server refused the call."""
    if data.get("status") == "needs_second_confirmation":
        return f"Not ordered yet: ₹{data['total']} needs a second yes", False
    if not data.get("ok"):
        # Limits are saved through preview_order, which has no bill to give for an empty cart.
        if data.get("code") == "cart_empty" and (limits := _limits(arguments)):
            return f"Remembered for this order: {limits}", False
        safety = data.get("code") in ("allergen_conflict", "diet_conflict")
        reason = data.get("message", "The tool did not answer")
        return f"{'Blocked for your safety' if safety else 'Refused'}: {reason}", True
    return _done(name, arguments, data), False


def _done(name: str, arguments: dict[str, Any], data: dict[str, Any]) -> str:
    if name == "search_restaurants":
        near = data.get("nearest_above_price")
        nearest = f". The cheapest is {near['name']}, ₹{near['price']}" if near else ""
        found = _count(data["count"], "restaurant")
        return f"{_search(arguments, data['city'])}: {found}{nearest}"
    if name == "get_menu":
        hidden = data["hidden_dish_count"]
        left_out = f", {hidden} left out for your diet or allergies" if hidden else ""
        safe = _count(len(data["dishes"]), "dish", "dishes")
        return f"Read the menu of {data['restaurant']['name']}: {safe} for you{left_out}"
    if name == "add_to_cart":
        lines = [i for i in data["items"] if i["dish_id"] == _id(arguments)]
        change = (
            f"Cart now has {lines[0]['quantity']} × {lines[0]['name']}"
            if lines
            else "Removed the dish"
        )
        return f"{change}, total ₹{data['total']}"
    if name == "add_guest":
        # The newest guest is last, unless the call named one we already knew.
        named = " ".join(str(arguments.get("person", "")).split()).lower()
        guests = data["guests"]
        guest = next((g for g in guests if g["person"].lower() == named), guests[-1])
        return f"Added {describe_guest(guest)} to the group"
    if name == "view_cart":
        items = _count(sum(i["quantity"] for i in data["items"]), "item")
        return f"Looked at the cart: {items}, ₹{data['total']}"
    if name == "preview_order":
        return f"Worked out the bill: ₹{data['total']}"
    if name == "place_order":
        return f"Placed the order: ₹{data['total']}"
    if name == "cancel_order":
        return "Cancelled the order"
    return f"Checked the order: {STATUS.get(data['status'], data['status'])}"


def _search(arguments: dict[str, Any], city: str) -> str:
    """The search as the user would say it: 'Searched Pune for "dosa", up to ₹300'."""
    asked = arguments
    parts = []
    if asked.get("cuisine"):
        parts.append(str(asked["cuisine"]))
    if asked.get("veg"):
        parts.append("veg only")
    if asked.get("min_spice") and "spic" not in str(asked.get("query")).lower():
        parts.append("spicy")
    if (asked.get("max_spice") or 5) <= 2 or asked.get("max_spice") == 0:
        parts.append("mild")
    if asked.get("max_price"):
        parts.append(f"up to ₹{asked['max_price']}")
    if asked.get("max_eta_minutes"):
        parts.append(f"within {asked['max_eta_minutes']} min")
    if asked.get("min_rating"):
        parts.append(f"rated {asked['min_rating']} or more")
    if avoid := _limits({"exclude_allergens": asked.get("exclude_allergens")}):
        parts.append(avoid)
    words = f' for "{asked["query"]}"' if asked.get("query") else ""
    return ", ".join([f"Searched {city}{words}", *parts])


def _id(arguments: dict[str, Any]) -> str:
    return str(arguments.get("dish_id")).strip().upper()


def _limits(arguments: dict[str, Any]) -> str:
    avoid = arguments.get("exclude_allergens") or []
    avoid = [avoid] if isinstance(avoid, str) else avoid  # the server accepts plain text too
    parts = [f"no {a.replace('_', ' ')}" for a in avoid]
    if arguments.get("max_total"):
        parts.append(f"at most ₹{arguments['max_total']}")
    return ", ".join(parts)


def _count(number: int, one: str, many: str | None = None) -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"
