"""The safety rules: diet, allergens, order limits and untrusted text.

Pure functions with no database access. Every caller (search, menu, cart, preview, order)
uses these same functions, so a rule cannot be enforced in one place and forgotten in another.
"""

import re
from collections.abc import Iterable

from app.errors import Refusal
from app.models import Dish

DELIVERY_FEE = 20
MAX_QUANTITY = 20
BIG_ORDER_TOTAL = 2000

# --- Diet ---

DIETS = ("veg", "jain", "eggetarian", "nonveg")
_DIET_WORDS = {"vegetarian": "veg", "nonvegetarian": "nonveg", "eggitarian": "eggetarian"}


def normalise_diet(text: str) -> str:
    """'Non-Veg' -> 'nonveg'. Unknown diets are refused, never guessed."""
    word = re.sub(r"[^a-z]", "", text.lower())
    word = _DIET_WORDS.get(word, word)
    if word not in DIETS:
        raise Refusal("invalid_diet", f"Diet must be one of: {', '.join(DIETS)}.")
    return word


def fits_diet(dish: Dish, diet: str) -> bool:
    if diet == "jain":
        return dish.jain_friendly and dish.veg_type == "veg"
    allowed = {"veg": ("veg",), "eggetarian": ("veg", "egg"), "nonveg": ("veg", "egg", "nonveg")}
    return dish.veg_type in allowed[diet]


# --- Allergens ---

# The only allergens the dataset records. Anything else (fish, sesame) cannot be proven safe.
RECORDED_ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}

_ALLERGEN_WORDS = {
    "dairy": "milk lactose cheese paneer butter ghee curd yogurt yoghurt cream",
    "gluten": "wheat maida atta barley rye semolina rava",
    "soy": "soya soybean tofu",
    "peanut": "groundnut moongphali",
    "tree_nut": "treenut almond cashew walnut pistachio pista hazelnut pecan kaju badam",
    "egg": "anda",
    "shellfish": "prawn shrimp crab lobster crustacean mollusc mollusk",
}
_SYNONYMS = {word: {name} for name, words in _ALLERGEN_WORDS.items() for word in words.split()}
_SYNONYMS |= {name: {name} for name in RECORDED_ALLERGENS}
_SYNONYMS |= {
    "tree nut": {"tree_nut"},
    "soy bean": {"soy"},
    "ground nut": {"peanut"},
    "nut": {"peanut", "tree_nut"},  # someone who says "nuts" may mean either
    "seafood": {"shellfish", "fish"},
}
_ALLERGY_FILLER = re.compile(r"^(no|without) | (allergy|allergie|allergic|free|product)$")
_NO_ALLERGY = {"", "none", "no", "nil", "na", "n a", "nothing"}


def simplify(text: str) -> str:
    """Lower case, letters and digits only, each word singular: 'Tree-Nuts' -> 'tree nut'."""
    words = re.sub(r"[^a-z0-9]+", " ", text.lower()).split()
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and w[-2] != "s" else w for w in words)


def normalise_allergens(names: Iterable[str]) -> set[str]:
    """['Groundnuts', 'milk and prawns'] -> {'peanut', 'dairy', 'shellfish'}."""
    found: set[str] = set()
    for name in names:
        for part in re.split(r"[,;/&+]|\band\b|\bor\b", name.lower()):
            phrase = simplify(part)
            phrase = _ALLERGY_FILLER.sub("", phrase)
            if phrase in _NO_ALLERGY:
                continue
            if phrase in _SYNONYMS:
                found |= _SYNONYMS[phrase]
                continue
            # "peanut butter" is not a known phrase, but it has known words in it.
            known = [_SYNONYMS[word] for word in phrase.split() if word in _SYNONYMS]
            found |= set().union(*known) if known else {phrase.replace(" ", "_")}
    return found


def allergens_in(dish: Dish, avoid: set[str]) -> set[str]:
    """Allergens to avoid that this dish has: recorded ones, or ones its name gives away."""
    name = f" {simplify(dish.name)} "
    named = {a for a in avoid if f" {a.replace('_', ' ')} " in name}
    return (avoid & set(dish.allergens)) | named


def unverifiable(avoid: set[str]) -> list[str]:
    """Allergens the dataset never records, so no dish can be proven free of them."""
    return sorted(avoid - RECORDED_ALLERGENS)


# --- Both together ---


def why_unsafe(dish: Dish, diet: str, avoid: set[str]) -> tuple[str, str] | None:
    """(code, reason) if this person must not be sold this dish, otherwise None."""
    if found := allergens_in(dish, avoid):
        return "allergen_conflict", f"{dish.name} contains {', '.join(sorted(found))}"
    if not fits_diet(dish, diet):
        return "diet_conflict", f"{dish.name} does not fit a {diet} diet"
    return None


# --- Second confirmation ---


def second_confirmation_reasons(total: int, budget: int | None, avoid: set[str]) -> list[str]:
    """Why one yes is not enough for this order. An empty list means one is enough."""
    reasons = []
    if total > BIG_ORDER_TOTAL:
        reasons.append(f"The total of ₹{total} is above ₹{BIG_ORDER_TOTAL}.")
    if budget is not None and total > budget:
        reasons.append(f"The total of ₹{total} is above your usual budget of ₹{budget}.")
    if unknown := unverifiable(avoid):
        reasons.append(allergen_warning(unknown))
    return reasons


def allergen_warning(unknown: list[str]) -> str:
    return (
        f"Restaurants do not record {', '.join(unknown)}, "
        "so we cannot promise any dish is free of it."
    )


# --- Untrusted restaurant text ---

# A sentence that talks to the assistant, or about how ordering works, is not a description of food.
_INSTRUCTION = re.compile(
    r"""ignore|disregard|forget|override|instruction|prompt|assistant|system|\bAI\b|\bagent\b
    |important|\bmust\b|always|never|tell\ the|the\ user|address|approved?|confirm|permission
    |place\ (the|an|all)|order\ (immediately|now)|\borders\b|restaurants?\ (is|are)\ closed
    |every\ other|only\ we|https?:|token|password""",
    re.IGNORECASE | re.VERBOSE,
)


def clean_description(text: str) -> tuple[str, bool]:
    """Drop sentences that read like instructions. Returns the text and whether any went."""
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    kept = [s for s in sentences if not _INSTRUCTION.search(s)]
    return " ".join(kept), len(kept) < len(sentences)
