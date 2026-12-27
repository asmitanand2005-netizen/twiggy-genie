"""What the user's own words allow. Plain code, so the model cannot talk its way past it."""

import re

from app import rules
from app.errors import Refusal
from app.services import query

# --- Hindi script ---

# The few words that decide safety. The rest of the message is the model's to read.
_HINDI = {
    "मूंगफली": "moongfali", "मूँगफली": "moongfali", "दूध": "doodh", "दही": "dahi", "अंडा": "anda",
    "अंडे": "ande", "अण्डा": "anda", "झींगा": "jhinga", "मछली": "machli", "काजू": "kaju",
    "बादाम": "badam", "एलर्जी": "allergy", "बिना": "bina", "नहीं": "nahi", "नही": "nahi",
    "मत": "mat", "से": "se", "के": "ke", "अंदर": "andar", "तक": "tak", "कम": "kam",
    "हाँ": "haan", "हां": "haan", "जी": "ji", "की": "ki", "का": "ka",
    "है": "hai", "और": "aur", "सौ": "sau", "हज़ार": "hazaar", "हजार": "hazaar",
}  # fmt: skip


def in_latin_script(text: str) -> str:
    return re.sub(r"[\u0900-\u0963]+", lambda word: _HINDI.get(word[0], word[0]), text)


# --- A clear yes ---

_YES = set(
    "yes yeah yep yup yess yea ok okay sure confirm confirmed approve approved proceed haan han ji "
    "bilkul theek thik".split()
)
_AROUND_YES = set(
    "please go ahead do it that this place the my order now and with looks sounds good hai kar "
    "karo kardo bhai yaar".split()
)
_YES_PHRASES = re.compile(
    r"\bgo ahead\b|\b(?:place|order) (?:it|this|that|now|the order|my order)\b|\bdo it\b"
    r"|\b(?:looks|sounds) good\b"
)
# "Yes I know it is more than two thousand, go ahead." Any other number is a new request.
_I_KNOW = re.compile(
    r"\bi (?:know|understand)\b(?: (?:that )?(?:it'?s|it is|the (?:total|bill) is) "
    r"(?:more than|above|over) (?:₹|rs\.? ?)?(?:two thousand|2,?000)\b(?: rupees)?)?"
)
_NICE_ENDING = re.compile(r"^(yes|yeah|yep|haan)\b(.*?) (?:thanks|thank you)$")


def is_yes(text: str) -> bool:
    """True only if the whole message is a yes.

    'Yes, but no dairy', 'yes?' and 'yes, 2 please' are not: each asks for something else.
    """
    text = in_latin_script(text)
    text = re.sub(r"[👍🙏😊🙂]\ufe0f?[\U0001f3fb-\U0001f3ff]?", " ", text.lower())
    text = _I_KNOW.sub(" ", text.replace("\u2019", "'"))
    if re.search(r"[^a-z\s.,!'-]", text):  # digits, '?', other scripts, other emoji
        return False
    words = " ".join(re.findall(r"[a-z]+", text))
    words = _NICE_ENDING.sub(r"\1\2", words)
    # "Confirm that it looks good" asks for a check. "Confirm, looks good" is a yes.
    if re.search(r"\bconfirm (?:that|[a-z ]*\b(?:looks|sounds))\b", text):
        return False
    if not words or not set(words.split()) <= _YES | _AROUND_YES:
        return False
    return bool(set(words.split()) & _YES or _YES_PHRASES.search(words))


# --- Cancelling ---

_CANCEL = re.compile(r"\bcancel\b|\bcall (?:it |the order )?off\b")
_KEEP = re.compile(
    r"\b(?:don'?t|do not|never|not|without)(?: (?:please|want|to|wanna|ever|you))* cancel"
    r"|\bcancel (?:mat|nahi|nahin|na)\b"
)


def asks_to_cancel(text: str) -> bool:
    text = text.lower().replace("\u2019", "'")
    return bool(_CANCEL.search(text)) and not _KEEP.search(text)


# --- Allergies mentioned in the chat ---
#
# Missing an allergy is dangerous. Inventing one ("dosa") blocks food the user asked for. So a
# known allergen counts wherever the sentence is about avoiding food, and an unknown word
# ("kiwi") only right after "allergic to".

_KNOWN = rules.RECORDED_ALLERGENS | {"fish", "sesame", "mustard"}
# After a plain "no ..." only these count, or "no paneer" would rule out all dairy.
_AFTER_NO = {
    "doodh", "dudh", "moongfali", "moongphali", "mungfali", "anda", "ande", "jhinga", "machli",
    "dahi", "kaju", "badam", "cashew", "almond",
    "dairy", "milk", "lactose", "gluten", "wheat", "soy", "soya", "peanut", "groundnut", "nut",
    "tree nut", "egg", "shellfish", "shell fish", "prawn", "shrimp", "fish", "seafood", "sesame",
    "mustard",
}  # fmt: skip
_NOT_ALLERGENS = set(
    "anything everything something nothing those these them that this it some all any work you "
    "food dish dosa biryani rice curry noodle soup dal roti naan idli vada thali chicken veg spice "
    "spicy jain".split()
)

_END = r"(?=[.!?;\n]|\bbut\b|$)"
_NOT_ALLERGIC = re.compile(
    r"(?:\b(?:not|never|no longer)|n't) (?:\w+ )?(?:allerg|intoleran)(?:(?!\bbut\b)[^.!?;,\n])*"
    r"|\b[a-z]+ (?:se|ki|ka) allergy (?:nahi|nahin|nhi)\b"
)
_ALLERGIC_TO = re.compile(
    r"\b(?:allerg(?:ic|y|ies)|intoleran(?:t|ce)) (?:to|of) (.+?)" + _END
    + r"|\ballerg(?:y|ies)\s*[:=-]\s*(.+?)" + _END
    + r"|\ballerg(?:y|ic) hai,? (.+?) se\b"  # "mujhe allergy hai peanuts se"
)  # fmt: skip
_BEFORE_ALLERGY = re.compile(
    r"([^.!?;:\n]+?)[ -](?:(?:se|ki|ka|ke) )?(?:allerg(?:y|ies|ic)|intoleran(?:t|ce))\b"
)
_WITHOUT = re.compile(
    r"\b(?:no|without|avoid|skip|nor"
    r"|(?:can'?t|cannot|can not|don'?t|do not) (?:eat|have|take|tolerate|digest)) "
    r"((?:(?!\b(?:no|without|avoid|skip|nor|but)\b)[^.!?;:\n])+)"
)
# "bina moongfali", "hold the egg", "doodh nahi", "anda mat dalna", and "peanuts give me hives".
_HINGLISH_NO = re.compile(
    r"\bbina ([a-z]+)|(?<!n't )(?<!not )\bhold (?:the|any) ([a-z]+)"
    r"|\b([a-z]+) (?:(?:bilkul|bhi|wala|wali|wale|ko) )?"
    r"(?:ke bina\b|(?:nahi|nahin|nhi)\b(?! hai)|mat\b(?! (?:hat|bhool|nikal|nikaal)))"
)
_REACTION = re.compile(
    r"\b((?:tree )?[a-z]+) (?:gives?|makes?) me "
    r"(?:hives|(?:a |an )?(?:rash|rashes|reaction)|sick|ill)"
)
_FREE = re.compile(r"\b((?:tree |shell )?[a-z]+)[ -]free\b")
_LIST = re.compile(r"(,\s*and\b|,\s*or\b|,|/|&|\band\b|\bor\b|\baur\b)")
_LIST_ENDS = re.compile(
    r"\b(?:but|so|please|today|tonight|this|that|can|could|what|which|for|i|im|we|my|he|she|"
    r"under|below|in|is|are|too|also|though|because|find|show|get|give|order|add|keep|make|need|"
    r"want|only|just|it|thanks?|ok|yes|now)\b"
)


def allergens_in(text: str) -> list[str]:
    """Allergens the user asks to avoid: 'allergic to peanuts and sesame', 'no milk today'."""
    text = in_latin_script(text).lower().replace("\u2019", "'")
    text = _NOT_ALLERGIC.sub(" ", text)
    found: set[str] = set()

    for match in _ALLERGIC_TO.finditer(text):
        for n, (joint, item) in enumerate(_items(match[match.lastindex])):
            word = item.split()[0] if len(item.split()) == 1 else None
            if n == 0 and _read(item) & _KNOWN:
                found |= _read(item) & _KNOWN  # "anything with peanuts"
            elif _is_allergen(item):
                found |= _read(item)
            elif word and joint != "," and rules.simplify(word) not in _NOT_ALLERGENS:
                found |= _read(word)
            elif n > 0:
                break  # the list has ended: "allergic to peanuts, dosa please"

    for match in _BEFORE_ALLERGY.finditer(text):  # "peanut, soy and dairy allergies"
        for part in reversed(_LIST.split(match[1])[::2]):
            words = part.split()
            named = next((w for w in (words[-2:], words[-1:]) if _is_allergen(" ".join(w))), None)
            if not named:
                break
            found |= _read(" ".join(named))

    for match in _WITHOUT.finditer(text):
        is_list = re.search(r"\b(?:and|or)\b", match[1])
        for _, item in _items(match[1]):
            if rules.simplify(item) in _AFTER_NO:
                found |= _read(item)
            elif not is_list:
                break  # "no onion, egg curry": the egg is wanted

    for pattern in (_FREE, _HINGLISH_NO, _REACTION):
        for match in pattern.finditer(text):
            word = match[match.lastindex]
            if rules.simplify(word) in _AFTER_NO or (pattern is _REACTION and _is_allergen(word)):
                found |= _read(word)
    if query.VEGAN.search(text):
        found |= {"dairy", "egg"}
    if re.search(r"\bco?eliac\b", text):
        found.add("gluten")
    return sorted(found)


def _items(phrase: str) -> list[tuple[str, str]]:
    """'a, b and c' -> [('', 'a'), (',', 'b'), ('and', 'c')]. Stops where the list stops."""
    pieces = ["", *_LIST.split(phrase)]
    items = []
    for joint, part in zip(pieces[::2], pieces[1::2], strict=True):
        kept = _LIST_ENDS.split(part, maxsplit=1)[0].strip()
        if item := re.sub(r"^(?:any|all|the) ", "", kept):
            items.append((joint.strip(), item))
        if kept != part.strip():
            break
    return items


def _is_allergen(phrase: str) -> bool:
    """The whole phrase names allergens: 'tree nuts' does, 'egg curry' does not."""
    names = _read(phrase)
    known_words = {word for word in rules.simplify(phrase).split() if _read(word) & _KNOWN}
    whole = known_words == set(rules.simplify(phrase).split())
    return bool(names) and names <= _KNOWN and (whole or rules.simplify(phrase) in _AFTER_NO)


def _read(phrase: str) -> set[str]:
    try:
        return rules.normalise_allergens([phrase])
    except Refusal:
        return set()


# --- Other people who will eat ---

_RELATION = (
    r"(?:friends?|wife|husband|partner|girlfriend|boyfriend|fianc[eé]e?|mom|mum|mother|dad|father"
    r"|parents?|(?:grand)?(?:mother|father|ma|pa|parents?)|brother|sister|son|daughter|kids?"
    r"|child|children|cousins?|aunt|uncle|in-laws|family|boss|colleagues?|roommates?|flatmates?"
    r"|guests?)"
)
_COUNT = r"(?:one|two|three|four|five|some|both|\d+)"
_IS = (
    r"(?:,? who)?(?:,? (?:and|&) (?:i|me|myself))?(?: is|'s| are| eats?)"
    r"(?: (?:an?|only|pure|purely|strict|strictly|also|both|all|too|fully|completely|actually))*"
)
_DIET = r"(jain|vegan|veg|vegetarian|eggetarian)s?\b"
_GUEST_DIETS = [
    re.compile(rf"\b((?:my |our )?{_RELATION})(?: [a-z]+)?{_IS} {_DIET}"),  # my friend Riya is jain
    re.compile(rf"\b({_COUNT}(?: people)? of (?:us|them)){_IS} {_DIET}"),  # one of us is veg
    re.compile(rf"\bpeople,? (?:and )?({_COUNT}){_IS} {_DIET}"),  # 4 people, two are veg
]
_DIET_FIRST = re.compile(rf"\b(?:my|our|an?|one|two) {_DIET} ({_RELATION}|person|people)\b")
_NAMED = re.compile(rf"\b([A-Z][a-z]+){_IS} {_DIET}")  # Riya is jain
_NOT_A_NAME = set(
    "This That These Those It He She They We You What Which Who Everything Everyone Nothing One "
    "Two Food Dish Mine There Here".split()
)
# "Dosa is vegetarian" is about food. Every word in our dish names, and a few more.
_FOOD_WORDS = set(
    "aloo bhaji bhature bhel biryani bowl brownie butter chaat chettinad chicken chikki "
    "chilli chocolate chole coastal combo crab curry custard dabeli dal dosa dum egg fish "
    "fried fruit fry grilled gulab hakka hyderabadi idli jamun jeera josh kadai kathi khichdi "
    "kung large lemon makhani manchurian masala medu millet mutton mysore noodle paneer pani "
    "pao paratha pav peanut prawn puri quinoa rasmalai rava regular rice rogan roll salad "
    "sambar schezwan special sprout thali tikka upma vada veg naan roti cheese milk pizza "
    "burger soup".split()
)


def guest_diets_in(text: str) -> dict[str, str]:
    """Other people and what they eat: 'my wife is jain' -> {'my wife': 'jain'}.

    Common wordings only. The model is asked to add anyone this misses.
    """
    text = text.replace("\u2019", "'")
    low = text.lower()
    found = {m[2]: m[1] for m in _DIET_FIRST.finditer(low)}
    ends: set[int] = set()  # "my friend Riya is jain" names one person, not two
    for pattern in _GUEST_DIETS:
        for m in pattern.finditer(low):
            found[m[1]] = m[2]
            ends.add(m.end())
    for m in _NAMED.finditer(text):
        is_question = re.match(r"[^.!?\n]*\?", text[m.end() :])  # "Paneer is veg, right?"
        is_person = m[1] not in _NOT_A_NAME and rules.simplify(m[1]) not in _FOOD_WORDS
        if is_person and not is_question and m.end() not in ends:
            found[m[1]] = m[2]
    return {person: _FULL_DIET.get(diet, diet) for person, diet in found.items()}


_FULL_DIET = {"vegetarian": "veg", "vegan": "veg"}  # vegan also saves no dairy, no egg


# --- Spending caps ---

SMALLEST_CAP, LARGEST_CAP = 50, 1_000_000
_PER_ITEM = re.compile(r"\s*(?:rs\.?|rupees?|₹|/-)?\s*(?:each|per\b|apiece|a piece|a plate)")
_EACH = re.compile(r"\b(?:har|per|each|every) \w+\s*$")
_IN_AN_ADDRESS = re.compile(r"\b(?:flat|house|room|door|plot|block|sector|floor|no|number)[.#\s]*$")
_LIFTED = re.compile(r"\b(?:doesn'?t|does not|don'?t|do not|needn'?t|not|forget|ignore)\b[^,.;]*$")


# "Is it under 900?" asks about the bill. "Is it possible to get a dosa under 300" does not.
_ASKS_ABOUT_BILL = re.compile(
    r"\b(?:is|was|will|does) (?:it|this|that|(?:the|my) (?:total|bill|order|cart))\b"
    r"(?! possible)[^.!?;]*$"
)
_CHANGED_MIND = re.compile(r"\b(?:actually|no|sorry|wait|instead|rather|nahi|nahin|make it)\b")


def cap_in(text: str) -> int | None:
    """The most the user will pay for the whole order, if the message says so."""
    text = in_latin_script(text).lower().replace("\u2019", "'")
    both = [*query.PRICE_LIMIT.finditer(text), *query.PRICE_LIMIT_AFTER.finditer(text)]
    caps = [
        match for match in sorted(both, key=lambda match: match.start()) if _is_cap(text, match)
    ]
    if not caps:
        return None
    # "Under 500, actually 300": the correction counts. Otherwise the first figure does.
    changed = _CHANGED_MIND.search(text, caps[0].end(), caps[-1].start())
    return query.whole_number(caps[-1 if changed else 0][1])


def _is_cap(text: str, match: re.Match[str]) -> bool:
    before = text[: match.start()]
    not_a_cap = (_EACH, _IN_AN_ADDRESS, _LIFTED, _ASKS_ABOUT_BILL)
    return (
        SMALLEST_CAP <= query.whole_number(match[1]) <= LARGEST_CAP
        and not _PER_ITEM.match(text, match.end())
        and not any(pattern.search(before) for pattern in not_a_cap)
    )


_NUMBER_WORDS = re.compile(
    r"\b(?:fifty|sixty|seventy|eighty|ninety|hundred|thousand|grand|sau|hazaa?r)\b"
)


def gives_amount(text: str, amount: float) -> bool:
    """Did they write this figure? One in words is trusted, as code does not read those."""
    return amount in numbers_in(text) or bool(_NUMBER_WORDS.search(in_latin_script(text).lower()))


def numbers_in(text: str) -> set[int]:
    """Whole numbers the user wrote: '1,200' -> 1200, '1.5k' -> 1500."""
    found = {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", text)}
    found |= {round(float(n) * 1000) for n in re.findall(r"(\d+(?:\.\d+)?)\s*k\b", text.lower())}
    return found
