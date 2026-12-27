"""Input types that accept the small variations people and models send."""

import math
from typing import Annotated, Any

from pydantic import AfterValidator, BeforeValidator, Field


def _whole(value: Any) -> Any:
    """350.5 -> 350. Rounding a limit down keeps it a limit."""
    return math.floor(value) if isinstance(value, float) and math.isfinite(value) else value


def _listed(value: Any) -> Any:
    """'peanut, dairy' -> ['peanut, dairy']. rules.normalise_allergens splits the text."""
    return [value] if isinstance(value, str) else value


# Postgres cannot store the NUL character, so drop it.
Text = Annotated[str, AfterValidator(lambda text: text.replace("\0", ""))]
PersonName = Annotated[Text, Field(max_length=40)]
Rupees = Annotated[int, BeforeValidator(_whole), Field(ge=1, le=1_000_000)]
Allergens = Annotated[list[str], BeforeValidator(_listed)]
