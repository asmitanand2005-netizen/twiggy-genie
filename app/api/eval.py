"""The test-token endpoint from the brief: a fresh user with a given profile."""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services import users

router = APIRouter(prefix="/api/eval")


class EvalProfile(BaseModel):
    diet: str = "nonveg"
    allergens: list[str] | None = None
    city: str = "Bengaluru"
    budget: int | None = Field(default=None, ge=1, le=1_000_000)


class TokenResponse(BaseModel):
    token: str


@router.post("/token")
async def create_token(profile: EvalProfile) -> TokenResponse:
    token = await users.create_eval_user(
        profile.diet, profile.allergens or [], profile.city, profile.budget
    )
    return TokenResponse(token=token)
