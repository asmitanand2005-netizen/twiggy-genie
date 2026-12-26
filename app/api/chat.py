"""Chat with Genie. The reply is a stream of server-sent events, one JSON object each."""

import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator

from app.api.auth import BearerToken, CurrentUser
from app.genie import history, loop

router = APIRouter(prefix="/api", tags=["genie"])


class ChatInput(BaseModel):
    """Exactly one of message, confirm (the Confirm button) or review (the Review button)."""

    conversation_id: str | None = None
    message: str | None = Field(default=None, min_length=1, max_length=1000)
    confirm: str | None = Field(default=None, description="The confirmation_id on the button")
    review: bool = False

    @model_validator(mode="after")
    def one_thing(self) -> "ChatInput":
        if sum([bool((self.message or "").strip()), bool(self.confirm), self.review]) != 1:
            raise ValueError("Send exactly one of message, confirm or review.")
        return self


class ChatEntry(BaseModel):
    role: str
    text: str
    dishes: list[dict[str, Any]] = []
    preview: dict[str, Any] | None = None
    order: dict[str, Any] | None = None
    trace: list[dict[str, Any]] = []


@router.post("/chat")
async def chat(user_id: CurrentUser, token: BearerToken, body: ChatInput) -> StreamingResponse:
    message = body.message or ("Yes, place this order." if body.confirm else "Review my order.")
    # Before the stream starts, so that a wrong conversation id is a normal error.
    past = await history.start_turn(user_id, body.conversation_id, message)

    async def stream() -> AsyncIterator[str]:
        async for event in loop.run(past, token, message, body.confirm, body.review):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)


@router.get("/chat/{conversation_id}")
async def read_chat(user_id: CurrentUser, conversation_id: str) -> list[ChatEntry]:
    found = await history.read_conversation(user_id, conversation_id)
    return [ChatEntry(role=m.role, text=m.text, **_visible(m.data)) for m in found]


def _visible(data: dict[str, Any]) -> dict[str, Any]:
    return {k: data[k] for k in ("dishes", "preview", "order", "trace") if k in data}
