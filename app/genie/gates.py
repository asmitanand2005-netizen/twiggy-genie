"""What the user's own words allow. Plain code, so the model cannot talk its way past it."""

import re

from app import rules
from app.errors import Refusal

# --- A clear yes ---

_YES = set(
    "yes yeah yep yup ok okay sure confirm confirmed approve approved proceed haan ji".split()
)
_AROUND_YES = set(
    "please go ahead do it that this place the my order now and with looks good".split()
)
_YES_PHRASES = ("go ahead", "place it", "place the order", "place my order", "order it", "do it")


def is_yes(text: str) -> bool:
    """True only if the whole message is a yes. 'Yes, but no dairy' and 'yes?' are not."""
    if "?" in text:
        return False
    words = re.sub(r"[^a-z]+", " ", text.lower()).split()
    if not words or not set(words) <= _YES | _AROUND_YES:
        return False
    return bool(set(words) & _YES) or any(p in " ".join(words) for p in _YES_PHRASES)


# --- Cancelling ---

_CANCEL = re.compile(r"\bcancel\b|\bcall (?:it |the order )?off\b", re.IGNORECASE)
_KEEP = re.compile(r"\b(?:don'?t|do not|never|not|without)\b[^.!?]*\bcancel", re.IGNORECASE)


def asks_to_cancel(text: str) -> bool:
    return bool(_CANCEL.search(text)) and not _KEEP.search(text)


# --- Allergies mentioned in the chat ---

_ALLERGIC_TO = re.compile(r"\b(?:allerg(?:ic|y|ies)|intoleran(?:t|ce)) (?:to|of) ([^.!?;:\n]+)")
_X_ALLERGY = re.compile(
    r"\b((?:tree |shell )?[a-z]+)[ -](?:allerg(?:y|ies|ic)|intoleran(?:t|ce))\b"
)
_WITHOUT = re.compile(r"\b(?:no|without|avoid|skip) ([^.!?;:\n]+)|\b((?:tree )?[a-z]+)[ -]free\b")
_NOT_ALLERGIC = re.compile(
    r"\b(?:not|never|isn'?t|aren'?t|no longer|n't) (?:\w+ )?(?:allerg|intoleran)\w*[^.!?;,\n]*"
)
_LIST = re.compile(r",|/|&|\band\b|\bor\b|\bnor\b")
_LIST_ENDS = re.compile(
    r"\b(?:but|so|please|today|tonight|this|that|can|could|what|which|for|i|im|we|my|he|she|"
    r"under|below|in|with|is|are|too|also|though|because|find|show|get|give|"
    r"order|add|keep|make|need|want|only|just|it|thanks?|ok|yes|now|nothing|something)\b"
)
_KNOWN = rules.RECORDED_ALLERGENS | {"fish", "sesame"}
# After a plain "no ..." only these count, or "no problem" would become an allergy and
# "no paneer" would rule out all dairy.
_AFTER_NO = {
    "dairy", "milk", "lactose", "gluten", "wheat", "soy", "soya", "peanut", "groundnut", "nut",
    "tree nut", "egg", "shellfish", "shell fish", "prawn", "shrimp", "fish", "seafood", "sesame",
}  # fmt: skip


def allergens_in(text: str) -> list[str]:
    """Allergens the user asks to avoid: 'allergic to peanuts and sesame', 'no milk today'."""
    text = _NOT_ALLERGIC.sub(" ", text.lower().replace("\u2019", "'"))
    found: set[str] = set()
    for match in _ALLERGIC_TO.finditer(text):
        for part in _items(match[1]):
            read = _read(part)
            # An allergen we do not know ("kiwi") counts, but a longer phrase is just a sentence.
            if len(part.split()) == 1 or read & _KNOWN:
                found |= read
    for match in _X_ALLERGY.finditer(text):
        found |= _read(match[1]) & _KNOWN
    for match in _WITHOUT.finditer(text):
        for part in _items(match[1] or match[2]):
            if rules.simplify(part) not in _AFTER_NO:
                break  # the list of allergens has ended
            found |= _read(part)
    if re.search(r"\bco?eliac\b", text):
        found.add("gluten")
    return sorted(found)


def _items(phrase: str) -> list[str]:
    parts = []
    for part in _LIST.split(phrase):
        kept = _LIST_ENDS.split(part, maxsplit=1)[0].strip()
        if kept:
            parts.append(re.sub(r"^(?:any|all|the|no) ", "", kept))
        if kept != part.strip():
            break
    return parts


def _read(phrase: str) -> set[str]:
    try:
        return rules.normalise_allergens([phrase])
    except Refusal:
        return set()


# --- Spending caps ---


def numbers_in(text: str) -> set[int]:
    """Whole numbers the user wrote: '1,200' -> 1200, '1.5k' -> 1500."""
    found = {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text) if n.strip(",")}
    found |= {round(float(n) * 1000) for n in re.findall(r"(\d+(?:\.\d+)?)\s*k\b", text.lower())}
    return found
