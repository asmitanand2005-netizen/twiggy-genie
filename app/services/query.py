"""Reads a free-text search such as "less spicy paneer under 300" into words and filters.

An assistant should use the filters directly, but many put everything in the query. Taken
literally those searches find nothing, and the user is told the food does not exist.
"""

import re
from dataclasses import dataclass, field

from app import rules

SPICY, MILD = 3, 1

# Words that describe no particular dish.
_FILLER = set(
    "a am an and any arrive best breakfast cheap deliver delivery dinner dish eat fast favourite "
    "food for from get give good great i in it item light lunch make me meal my near nearby nice "
    "of office order people person please quick rated recommend restaurant snack some something "
    "tasty that the they to top want whatever with one two three four five six rupee".split()
)

_MINUTES = re.compile(r"\b(?:in|under|within|below)\s+(\d+)\s*min\w*")
# "under 1,200" and "under 1.5k", but not "under 300 calories" or "within 60 to 90 minutes".
PRICE_LIMIT = re.compile(
    r"\b(?:under|below|within|upto|up to|less than|(?:at most|(?:no|not) more than)(?!\s+\d\b)"
    r"|max(?:imum)?|(?:budget|limit)(?: is| of)?(?: still)?)\s*(?:₹|rs\.?|inr)?\s*"
    r"((?>\d+(?:,\d+)*(?:\.\d+)?(?:\s*k\b)?))"
    r"(?!\s*(?:(?:k?cal|g|gms?|gram|kg|m|km|met(?:er|re)|kilomet|min|hour|hr|sec|star)s?\w*\b"
    r"|(?:to|-)\s*\d|(?:rs\.?|rupees?|rupaye)?\s*(?:se (?:zyada|jyada|upar)|or more)\b))"
)
# "300 max", "₹300 or less" and Hinglish: "300 ke andar", "300 tak", "300 se kam".
PRICE_LIMIT_AFTER = re.compile(
    r"\b(\d[\d,]{2,}|\d+(?:\.\d+)?\s*k)\s*(?:₹|rs\.?|rupees?|rupaye|/-)?\s*"
    r"(?:ke andar|ke under|tak\b|se kam|max(?:imum)?\b|or less|or under)"
    r"(?!\s+(?:nahi|nahin|nhi|towers?|road|street|nagar|building|apartments?|heights|plaza)\b)"
)
_NOT_SPICY = re.compile(r"\b(?:non|not|less|no)[\s-]+(?:too |very |so )?spicy\b|\bmild\b")
_SPICY = re.compile(r"\b(?:spicy|hot)\b")
_NON_VEG = re.compile(r"\bnon[\s-]*veg(?:etarian)?\b")
_VEG = re.compile(r"\b(?:pure[\s-]+)?veg(?:etarian)?\b(?!\s+(?:thali|dum|hakka|manchurian))")
VEGAN = re.compile(
    r"(?<!\bno )(?<!\bnon )(?<!\bnon-)(?<!\bnot )(?<!\bnot a )(?<!n't )"
    r"\bvegan\b(?! (?:nahi|nahin|nhi)\b)"
)
_JAIN = re.compile(r"\bjain\b")
_WITHOUT = re.compile(
    r"\b(?:no|without|allergic to)\s+((?:tree\s+)?\w+)|\b((?:tree\s+)?\w+)[\s-]+free\b"
)
# "10 paneer biryanis" and "get me 2 dosas", but not "Spice House 7 brownie".
_COUNT = re.compile(
    r"(?:^\s*|[,/&]\s*|\b(?:please|make|deliver|me|us|get|give|order|add|send|want|need|for|of|and|or|with)\s+)"
    r"\d+\s+(?=[a-z])|\bfor\s+\d+\s*$"
)


@dataclass
class Query:
    choices: list[list[str]] = field(default_factory=list)  # "idli or dosa" -> [[idli], [dosa]]
    veg_type: str | None = None
    jain: bool = False
    min_spice: int | None = None
    max_spice: int | None = None
    max_price: int | None = None
    max_eta_minutes: int | None = None
    exclude_allergens: list[str] = field(default_factory=list)


def whole_number(text: str) -> int:
    """'1,200' -> 1200 and '1.5k' -> 1500."""
    number = float(text.replace(",", "").rstrip("k "))
    return int(number * 1000) if text.endswith("k") else int(number)


def content_words(text: str) -> list[str]:
    return [word for word in rules.simplify(text).split() if word not in _FILLER]


def read(text: str) -> Query:
    query = Query()
    text = text.lower()

    def take(pattern: re.Pattern[str]) -> re.Match[str] | None:
        """Find a phrase and cut it out, so that it is not also searched for as a name."""
        nonlocal text
        match = pattern.search(text)
        if match:
            text = text[: match.start()] + " " + text[match.end() :]
        return match

    if match := take(_MINUTES):
        query.max_eta_minutes = int(match[1])
    if match := take(PRICE_LIMIT) or take(PRICE_LIMIT_AFTER):
        query.max_price = whole_number(match[1])
    # The negative form comes first, or "not spicy" would be read as "spicy".
    if take(_NOT_SPICY):
        query.max_spice = MILD
    elif take(_SPICY):
        query.min_spice = SPICY
    if take(_NON_VEG):
        query.veg_type = "nonveg"
    elif take(_VEG):
        query.veg_type = "veg"
    if take(VEGAN):
        query.veg_type = "veg"
        query.exclude_allergens += ["dairy", "egg"]
    query.jain = take(_JAIN) is not None
    while match := take(_WITHOUT):
        query.exclude_allergens.append(match[1] or match[2])

    take(_COUNT)

    parts = re.split(r"[,/&]|\bor\b|\band\b", text)
    query.choices = [words for part in parts if (words := content_words(part))]
    return query


def matches(words: list[str], text: str) -> bool:
    """Every word starts some word of the text. Numbers must be equal: 5 is not 53."""
    names = rules.simplify(text).split()
    return all(
        word in names if word.isdigit() else any(name.startswith(word) for name in names)
        for word in words
    )
