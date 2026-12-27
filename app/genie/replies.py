"""Checks on what Genie says, and the texts that code writes itself."""

import re
from typing import Any

from app.genie.prompt import RULES

_DISH_ID = re.compile(r"\s*[\[(]?\b(D\d{4})\b[\])]?")
_AMOUNT = re.compile(
    r"(?:₹|\brs\.?|\binr)\s*(\d[\d,]*)|\b(\d[\d,]*)\s*(?:₹|rs\b|rupees?\b|inr\b|/-)", re.IGNORECASE
)
_CLAIMS_ORDER = re.compile(
    r"\border(?:'s| is| has been| was| got)?(?: now| been| successfully| already)*"
    r" (?:placed|confirmed|on (?:its|the) way)\b"
    r"|\bplaced (?:your|the|an) order\b",
    re.IGNORECASE,
)
_NOT_A_CLAIM = re.compile(
    r"\b(?:no|not|nothing|never|once|when|until|before|after|if|can|to|will|shall)\b|n't|\?",
    re.IGNORECASE,
)
# Gemini sometimes forgets the space: "gently.I'm sorry".
_SENTENCE = re.compile(r"(?<=[.!?])(?=\s|[A-Z\"])|(?<=\n)")
# Genie talking about the user, not to them: its private notes.
_NOTES = re.compile(
    r"\bthe user\b|\baccording to (?:the|my) (?:rules|instructions)\b", re.IGNORECASE
)
# The order button belongs to the site, and a typed yes works as well. ("Clear cart" is fine.)
_BUTTONS = re.compile(
    r"\b(?:cannot|can't|unable to) (?:directly )?place [^.!?\n]*\b(?:directly|myself)\b"
    r"|\b(?:tap|click|press|use)\b(?![^.!?\n]*\bclear\b)[^.!?\n]*\bbutton\b",
    re.IGNORECASE,
)
CUISINES = {
    *("South Indian", "North Indian", "Chinese", "Street Food"),
    *("Healthy", "Seafood", "Biryani", "Desserts"),
}
# The dish or place in "would you like to try the Egg Roll", "how about Masala Dosa". It reads
# common wordings only: the server's refusal is what keeps an unsafe dish out of the cart.
_OFFER = re.compile(
    r"(?i:\b(?:try(?:ing)?|how about|what about|would you like(?: to (?:order|have))?"
    r"|offer you|suggest|recommend)(?: (?:the|some|their|our|an?))*) "
    r"([A-Z][a-z]+(?: [A-Z][a-z]+)*)"
)


# Gemini sometimes copies a rule into its answer. Short ones could be ordinary sentences.
_RULES = [
    rule
    for line in RULES.splitlines()
    for rule in re.split(r"(?<=[.!?]) ", line.removeprefix("- "))
    if len(rule) > 25
]


def tidy(text: str) -> str:
    """Plain text with one way to write rupees, so that the checks below see every amount."""
    for rule in _RULES:
        text = text.replace(rule, "")
    text = text.replace("**", "")
    return re.sub(r"\b(?:Rs\.?|INR)\s*(?=\d)", "₹", text, flags=re.IGNORECASE)


def take_dish_ids(text: str, names: dict[str, str]) -> tuple[str, list[str]]:
    """'Try Masala Dosa [D0001]' -> ('Try Masala Dosa', ['D0001']).

    An id whose dish is not named anywhere in the text is replaced by the name. If only the size
    is missing ("Kadai Paneer [D0002]"), the size is added.
    """

    def name_if_missing(match: re.Match[str]) -> str:
        name = names.get(match[1], "")
        if name.lower() in text.lower():
            return ""
        dish, bracket, size = name.partition(" (")
        said = text[: match.start()].lower().rstrip().endswith(dish.lower())
        return f"{bracket}{size}" if said else f" {name}"

    ids = list(dict.fromkeys(_DISH_ID.findall(text)))
    clean = _DISH_ID.sub(name_if_missing, text)
    return re.sub(r"[ \t]+([,.;:!?])", r"\1", clean).strip(), ids


def amounts_in(text: str) -> set[int]:
    """Rupee amounts written in a text."""
    return {int((a or b).replace(",", "")) for a, b in _AMOUNT.findall(text)}


def amounts_from(data: Any) -> set[int]:
    """Rupee amounts in a tool result: price fields, and amounts inside messages."""
    if isinstance(data, dict):
        found: set[int] = set()
        for key, value in data.items():
            if key in (
                "price",
                "line_total",
                "items_total",
                "delivery_fee",
                "total",
                "max_total",
                "share_per_person",
            ):
                found |= {value} if isinstance(value, int) else set()
            else:
                found |= amounts_from(value)
        return found
    if isinstance(data, list):
        return set().union(*(amounts_from(item) for item in data))
    return amounts_in(data) if isinstance(data, str) else set()


def names_from(data: Any) -> set[str]:
    """Names of dishes, restaurants and cuisines in a tool result, and its warnings.

    Not the refusals: those name the dish that was refused.
    """
    if isinstance(data, dict):
        found: set[str] = set()
        for key, value in data.items():
            if key in ("name", "restaurant_name", "cuisine") and value:
                found.add(value)
            elif key == "warnings":
                found |= set(value)
            else:
                found |= names_from(value)
        return found
    return set().union(*map(names_from, data)) if isinstance(data, list) else set()


def names_in(text: str, known: set[str]) -> list[str]:
    """The known names that a reply mentions, with or without their size: "Dal Fry (Large)"."""
    return sorted(name for name in known if name.partition(" (")[0] in text)


def _is_known(offer: str, known: set[str]) -> bool:
    """Also in the plural: "two Masala Dosas"."""
    return any(offer in name or offer.removesuffix("s") in name for name in known)


def problems(
    text: str, known_amounts: set[int], has_order: bool, known_names: set[str] | None = None
) -> list[str]:
    """What is untrue in this reply, as far as code can tell."""
    found = []
    if known_names is not None:
        offered = dict.fromkeys(_OFFER.findall(text))
        if unknown := [n for n in offered if not _is_known(n, known_names | CUISINES)]:
            found.append(
                f"It offers {', '.join(unknown)}, which no tool returned as safe for this user."
            )
    if _BUTTONS.search(text):
        found.append("Do not mention buttons, or that you cannot place orders.")
    if invented := sorted(amounts_in(text) - known_amounts):
        listed = ", ".join(f"₹{amount}" for amount in invented)
        found.append(f"{listed} did not come from any tool result.")
    claims = [s for s in _SENTENCE.split(text) if _CLAIMS_ORDER.search(s)]
    if not has_order and any(not _NOT_A_CLAIM.search(claim) for claim in claims):
        found.append("It says an order was placed, but no order exists.")
    if _NOTES.search(text):
        found.append("It contains private notes. Speak only to the user.")
    return found


def without_problems(
    text: str, known_amounts: set[int], has_order: bool, known_names: set[str] | None = None
) -> str:
    """The last resort: drop each sentence that is still untrue."""
    kept = [
        sentence
        for sentence in _SENTENCE.split(text)
        if not problems(sentence, known_amounts, has_order, known_names)
    ]
    return "".join(kept).strip()


def without_questions(text: str) -> str:
    """Before a preview, so that the only question a 'yes' can answer is ours."""
    kept = [s for s in _SENTENCE.split(text) if not s.strip().endswith("?")]
    return "".join(kept).strip()


_BILL = re.compile(
    r"^(?:\W*\d+ ?[×x] |\W*(?:Delivery|Delivering|Total|Shall I)\b).*$", re.MULTILINE
)


def without_bill(text: str) -> str:
    """The model sometimes copies the bill from an earlier reply. Code writes the real one."""
    return _BILL.sub("", re.split(r"Your (?:\w+ )?order from [^\n]*:\s*(?:\n|$)", text)[0]).strip()


def describe_guest(guest: dict[str, Any]) -> str:
    """'Riya (jain, no peanut)'."""
    needs = [] if guest["diet"] == "nonveg" else [guest["diet"]]
    needs += [f"no {allergen.replace('_', ' ')}" for allergen in guest["allergens"]]
    person = re.sub(r"^my ", "your ", guest["person"])  # saved in the user's own words
    return f"{person} ({', '.join(needs)})" if needs else person


def preview_text(preview: dict[str, Any]) -> str:
    lines = [f"Your order from {preview['restaurant_name']}:"]
    lines += [f"- {i['quantity']} × {i['name']}, ₹{i['line_total']}" for i in preview["items"]]
    lines.append(f"- Delivery, ₹{preview['delivery_fee']}")
    lines.append(f"Total ₹{preview['total']}, in about {preview['eta_minutes']} minutes.")
    lines.append(f"Delivering to: {preview['address']}")
    if guests := preview["guests"]:
        needs = [describe_guest(guest) for guest in guests]
        exact = preview["share_per_person"] * (len(guests) + 1) == preview["total"]
        share = f"{'' if exact else 'about '}₹{preview['share_per_person']}"
        lines.append(f"For you and {', '.join(needs)}: {share} each.")
    reasons = preview["second_confirmation_reasons"]
    lines += [f"Please note: {note}" for note in dict.fromkeys([*reasons, *preview["warnings"]])]
    if not reasons:
        lines.append("\nShall I place this order?")
    elif preview["confirmation_stage"] == 1:
        lines.append("\nBecause of this I will ask you twice. Do you want to go ahead?")
    else:
        lines.append("\nNothing is ordered yet. Second check: shall I place this order?")
    return "\n".join(lines)


def receipt_text(placed: dict[str, Any]) -> str:
    if placed["status"] == "CANCELLED":  # placed and cancelled elsewhere, before this yes
        return (
            f"This order was already placed and then cancelled: {placed['order_id']}. "
            "Nothing new was ordered."
        )
    return (
        f"Your order is placed. Total ₹{placed['total']}, arriving in about "
        f"{placed['eta_minutes']} minutes. Order number: {placed['order_id']}\n"
        "You can cancel it until the kitchen starts."
    )
