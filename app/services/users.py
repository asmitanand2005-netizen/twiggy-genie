"""Users, passwords and bearer tokens."""

import asyncio
import hashlib
import re
import secrets
import time
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import geo, rules
from app.db import transaction
from app.errors import Refusal
from app.models import Cart, Token, User
from app.schemas import Profile

TOKEN_LIFETIME = timedelta(days=60)

# Argon2 is slow and memory-hungry on purpose, so stolen hashes are expensive to guess.
# 19 MB per check (OWASP's minimum) fits a small server.
_passwords = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)
_NO_SUCH_USER = _passwords.hash(secrets.token_hex(16))

MAX_FAILURES, FAILURE_WINDOW = 10, 15 * 60
_failures: dict[str, list[float]] = {}  # email -> times of recent wrong passwords


def _hash(token: str) -> str:
    # A plain fast hash is right here: the token is 256 random bits, so it cannot be guessed.
    return hashlib.sha256(token.encode()).hexdigest()


async def create_eval_user(diet: str, allergens: list[str], city: str, budget: int | None) -> str:
    """Make a fresh user with this profile and return a token for them."""
    email = f"eval-{secrets.token_hex(8)}@eval.invalid"
    return await _create(email, None, diet, allergens, city, budget, None)


async def sign_up(
    email: str,
    password: str,
    diet: str,
    allergens: list[str],
    city: str,
    budget: int | None,
    address: str | None,
) -> str:
    email = _clean_email(email)
    password_hash = await asyncio.to_thread(_passwords.hash, password)
    try:
        return await _create(email, password_hash, diet, allergens, city, budget, address)
    except IntegrityError as error:
        raise Refusal("email_taken", "There is already an account with this email.") from error


async def _create(
    email: str,
    password_hash: str | None,
    diet: str,
    allergens: list[str],
    city: str,
    budget: int | None,
    address: str | None,
) -> str:
    async with transaction() as db:
        user = User(email=email, password_hash=password_hash)
        _set_profile(user, diet, allergens, city, budget, address)
        db.add(user)
        await db.flush()  # gives the user an id
        db.add(Cart(user_id=user.id))
        return _new_token(db, user.id)


def _set_profile(
    user: User,
    diet: str,
    allergens: list[str],
    city: str,
    budget: int | None,
    address: str | None,
) -> None:
    user.diet = rules.normalise_diet(diet)
    user.allergens = sorted(rules.normalise_allergens(allergens))
    user.budget = budget
    user.city = geo.normalise_city(city)
    address = (address or "").strip()
    if not address or address.startswith("City centre, "):  # the default must follow the city
        address = f"City centre, {user.city}"
    user.address = address
    # We have no map service, so delivery time is measured to the city centre.
    user.lat, user.lng = geo.CITY_CENTRES[user.city]


def _clean_email(email: str) -> str:
    email = email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or email.endswith(".invalid"):
        raise Refusal("invalid_email", "That does not look like an email address.")
    return email


def _new_token(db: AsyncSession, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + TOKEN_LIFETIME
    db.add(Token(token_hash=_hash(token), user_id=user_id, expires_at=expires_at))
    return token


async def log_in(email: str, password: str) -> str:
    email = email.strip().lower()
    recent = [t for t in _failures.get(email, []) if time.monotonic() - t < FAILURE_WINDOW]
    if len(recent) >= MAX_FAILURES:
        raise Refusal("too_many_attempts", "Too many wrong passwords. Try again in 15 minutes.")
    async with transaction() as db:
        user = await db.scalar(select(User).where(User.email == email))
    # Check a password even when the user does not exist, so both cases take equally long.
    stored = user.password_hash if user and user.password_hash else _NO_SUCH_USER
    try:
        await asyncio.to_thread(_passwords.verify, stored, password)
    except VerificationError:
        user = None
    if user is None or user.password_hash is None:
        if len(_failures) > 10_000:
            _failures.clear()
        _failures[email] = [*recent, time.monotonic()]
        raise Refusal("wrong_login", "Wrong email or password.")
    _failures.pop(email, None)
    async with transaction() as db:
        return _new_token(db, user.id)


async def log_out(token: str) -> None:
    async with transaction() as db:
        await db.execute(delete(Token).where(Token.token_hash == _hash(token)))


async def get_profile(user_id: int) -> Profile:
    async with transaction() as db:
        return _describe(await db.get_one(User, user_id))


async def update_profile(
    user_id: int,
    diet: str,
    allergens: list[str],
    city: str,
    budget: int | None,
    address: str | None,
) -> Profile:
    async with transaction() as db:
        user = await db.get_one(User, user_id, with_for_update=True)
        _set_profile(user, diet, allergens, city, budget, address)
        return _describe(user)


def _describe(user: User) -> Profile:
    return Profile(
        email=user.email,
        diet=user.diet,
        allergens=user.allergens,
        budget=user.budget,
        city=user.city,
        address=user.address,
    )


async def user_id_for_token(token: str) -> int | None:
    async with transaction() as db:
        row = await db.get(Token, _hash(token))
        return row.user_id if row and row.expires_at > datetime.now(UTC) else None
