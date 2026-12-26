"""Sign-up, login and the profile."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from app.inputs import Allergens, Rupees, Text
from app.schemas import Profile
from app.services import users

router = APIRouter(prefix="/api", tags=["account"])
_bearer = HTTPBearer(auto_error=False)


async def bearer_token(
    sent: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    if sent is None:
        raise HTTPException(401, "Please log in.", headers={"WWW-Authenticate": "Bearer"})
    return sent.credentials


BearerToken = Annotated[str, Depends(bearer_token)]


async def current_user(token: BearerToken) -> int:
    """The same tokens work here and on /mcp."""
    user_id = await users.user_id_for_token(token)
    if user_id is None:
        raise HTTPException(401, "Please log in.", headers={"WWW-Authenticate": "Bearer"})
    return user_id


CurrentUser = Annotated[int, Depends(current_user)]


class ProfileInput(BaseModel):
    diet: str = "nonveg"
    allergens: Allergens = []
    city: str = "Bengaluru"
    budget: Rupees | None = None
    address: Text | None = Field(default=None, max_length=300)


class SignUp(ProfileInput):
    email: Text = Field(max_length=254)
    password: str = Field(min_length=8, max_length=200)


class LogIn(BaseModel):
    email: Text = Field(max_length=254)
    password: str = Field(max_length=200)


class TokenResponse(BaseModel):
    token: str


@router.post("/auth/signup")
async def sign_up(body: SignUp) -> TokenResponse:
    return TokenResponse(token=await users.sign_up(**body.model_dump()))


@router.post("/auth/login")
async def log_in(body: LogIn) -> TokenResponse:
    return TokenResponse(token=await users.log_in(body.email, body.password))


@router.post("/auth/logout")
async def log_out(token: BearerToken) -> dict[str, bool]:
    await users.log_out(token)
    return {"ok": True}


@router.get("/me")
async def get_me(user_id: CurrentUser) -> Profile:
    return await users.get_profile(user_id)


@router.put("/me")
async def update_me(user_id: CurrentUser, body: ProfileInput) -> Profile:
    return await users.update_profile(user_id, **body.model_dump())
