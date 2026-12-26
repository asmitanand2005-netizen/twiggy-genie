"""Users and their bearer tokens."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from app import geo, rules
from app.db import transaction
from app.models import Cart, Token, User

TOKEN_LIFETIME = timedelta(days=60)


def _hash(token: str) -> str:
    # A plain fast hash is right here: the token is 256 random bits, so it cannot be guessed.
    return hashlib.sha256(token.encode()).hexdigest()


async def create_eval_user(diet: str, allergens: list[str], city: str, budget: int | None) -> str:
    """Make a fresh user with this profile and return a token for them."""
    city = geo.normalise_city(city)
    lat, lng = geo.CITY_CENTRES[city]
    token = secrets.token_urlsafe(32)
    async with transaction() as db:
        user = User(
            email=f"eval-{secrets.token_hex(8)}@eval.invalid",
            diet=rules.normalise_diet(diet),
            allergens=sorted(rules.normalise_allergens(allergens)),
            budget=budget,
            city=city,
            address=f"City centre, {city}",
            lat=lat,
            lng=lng,
        )
        db.add(user)
        await db.flush()  # gives the user an id
        db.add(Cart(user_id=user.id))
        expires_at = datetime.now(UTC) + TOKEN_LIFETIME
        db.add(Token(token_hash=_hash(token), user_id=user.id, expires_at=expires_at))
    return token


async def user_id_for_token(token: str) -> int | None:
    async with transaction() as db:
        row = await db.get(Token, _hash(token))
        return row.user_id if row and row.expires_at > datetime.now(UTC) else None
