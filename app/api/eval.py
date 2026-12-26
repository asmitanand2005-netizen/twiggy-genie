"""The test-token endpoint from the brief: a fresh user with a given profile."""

from fastapi import APIRouter
from pydantic import AliasChoices, BaseModel, Field

from app.inputs import Allergens, Rupees
from app.services import users

router = APIRouter(prefix="/api/eval")


class EvalProfile(BaseModel):
    diet: str | None = None
    # "allergies" is an easy slip, and ignoring it would leave the user unprotected.
    allergens: Allergens | None = Field(
        default=None, validation_alias=AliasChoices("allergens", "allergies")
    )
    city: str | None = None
    budget: Rupees | None = None


class TokenResponse(BaseModel):
    token: str


@router.post("/token")
async def create_token(profile: EvalProfile) -> TokenResponse:
    token = await users.create_eval_user(
        diet=profile.diet or "nonveg",
        allergens=profile.allergens or [],
        city=profile.city or "Bengaluru",
        budget=profile.budget,
    )
    return TokenResponse(token=token)
