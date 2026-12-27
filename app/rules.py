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
MAX_GUESTS = 19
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


def strictest_diet(diets: Iterable[str]) -> str:
    """The one diet whose dishes suit everybody. Each of these allows less than the next."""
    return min(diets, key=("jain", "veg", "eggetarian", "nonveg").index)


def fits_diet(dish: Dish, diet: str) -> bool:
    if diet == "jain":
        return dish.jain_friendly and dish.veg_type == "veg"
    allowed = {"veg": ("veg",), "eggetarian": ("veg", "egg"), "nonveg": ("veg", "egg", "nonveg")}
    return dish.veg_type in allowed[diet]


# --- Allergens ---

# The only allergens the dataset records. Anything else (fish, sesame) cannot be proven safe.
RECORDED_ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}

_ALLERGEN_WORDS = {
    "dairy": "milk lactose casein whey cheese paneer butter ghee curd yogurt yoghurt cream "
    "doodh dudh dahi malai makhan khoya mawa",
    "gluten": "wheat maida atta barley rye semolina rava celiac coeliac gehu gehun",
    "soy": "soya soybean tofu",
    "peanut": "groundnut moongphali mungfali moongfali mungphali singdana",
    "tree_nut": "treenut almond cashew cashewnut walnut pistachio pista hazelnut pecan "
    "kaju badam akhrot",
    "egg": "anda ande",
    "shellfish": "prawn jhinga shrimp crab lobster crustacean mollusc mollusk",
}
_SYNONYMS = {word: {name} for name, words in _ALLERGEN_WORDS.items() for word in words.split()}
_SYNONYMS |= {name.replace("_", " "): {name} for name in RECORDED_ALLERGENS}
_SYNONYMS |= {
    "soy bean": {"soy"},
    "ground nut": {"peanut"},
    "dry fruit": {"tree_nut"},
    "nut": {"peanut", "tree_nut"},  # someone who says "nuts" may mean either
    "fish": {"fish"},
    "fishe": {"fish"},  # "fishes" after simplify()
    "machli": {"fish"},
    "machhli": {"fish"},
    "shell fish": {"shellfish"},
    "seafood": {"shellfish", "fish"},
    "sea food": {"shellfish", "fish"},
}
# Longest first, so that "shell fish" is read before "fish" and "tree nut" before "nut".
_BY_LENGTH = sorted(_SYNONYMS, key=len, reverse=True)

_NO_ALLERGY = re.compile(
    r"(none|no|nil|null|na|n a|nothing|not applicable)?( known)?|no( known)? allerg(y|ie)"
)
# Words around an allergen that name no food: "severe peanut allergy", "all dairy products".
_NOT_A_FOOD = set(
    "a an the any all my i am im have has is are of to in with from and or for no not free "
    "allergic allergy allergie allergen intolerant intolerance sensitive sensitivity severe mild "
    "strong serious product item thing food dish anything everything something contain containing "
    "based type kind also too please etc avoid without only very just se hai ki ka ke cow "
    "buffalo raw fresh cooked whole protein powder oil flour solid".split()
)
_ALLERGY_FILLER = re.compile(
    r"^(allergic to|allergy to|no|without) | (allergy|allergie|allergic|free|product)$"
)


def simplify(text: str) -> str:
    """Lower case, letters and digits only, each word singular: 'Tree-Nuts' -> 'tree nut'."""
    words = re.sub(r"[^a-z0-9]+", " ", text.lower()).split()
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and w[-2] != "s" else w for w in words)


def normalise_allergens(names: Iterable[str]) -> set[str]:
    """['Groundnuts', 'milk and prawns'] -> {'peanut', 'dairy', 'shellfish'}."""
    found: set[str] = set()
    for name in names:
        if any(char.isalpha() and not char.isascii() for char in name):
            # Dropping a word we cannot read would leave the user unprotected without a sign.
            raise Refusal("unknown_allergen", f"Please write the allergen '{name}' in English.")
        if _NO_ALLERGY.fullmatch(simplify(name)):
            continue
        for part in re.split(
            r"[,;/&+|.\n]|\band\b|\bor\b|\bas well as\b|\bplus\b|\balso\b|\baur\b", name.lower()
        ):
            found |= _read_allergen(simplify(part))
    return found


def _read_allergen(phrase: str) -> set[str]:
    """Every known word in the phrase, so 'peanut butter' is peanut and dairy.

    A food we do not know is kept as well: dropping it would lose somebody's allergy silently.
    """
    found: set[str] = set()
    rest = f" {phrase} "
    for word in _BY_LENGTH:
        if f" {word} " in rest:
            found |= _SYNONYMS[word]
            rest = rest.replace(f" {word} ", "  ")
    if found:
        return found | {word for word in rest.split() if word not in _NOT_A_FOOD}
    unknown = _ALLERGY_FILLER.sub("", phrase)
    return {unknown.replace(" ", "_")} if unknown else set()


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
