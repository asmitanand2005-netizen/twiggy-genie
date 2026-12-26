"""Conversations in the database, and the one thing a 'yes' may answer."""

import secrets
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select

from app.db import transaction
from app.errors import Refusal
from app.models import ChatMessage, Conversation

REMEMBERED_MESSAGES = 16  # sent to the model; older ones stay in the database


@dataclass
class Past:
    """Everything known when a turn starts."""

    conversation_id: str
    user_id: int
    # {"kind": "order", "confirmation_id": ...} if Genie's last message was an order preview,
    # {"kind": "cancel"} if it asked about cancelling, otherwise None.
    pending: dict[str, Any] | None
    messages: list[ChatMessage]  # oldest first, without the new one
    # False if the user typed this in a tab that does not show Genie's latest message.
    up_to_date: bool


async def start_turn(
    user_id: int, conversation_id: str | None, text: str, seen: int | None = None
) -> Past:
    """Save the user's message and take the pending question. `seen` is how many messages the
    user's screen shows.

    Taking it clears it, in the same transaction and with the row locked. So a yes answers only
    Genie's latest message, and two quick yeses cannot both use it.
    """
    async with transaction() as db:
        if conversation_id is None:
            conversation = Conversation(id=f"cht_{secrets.token_urlsafe(12)}", user_id=user_id)
            db.add(conversation)
            await db.flush()
        else:
            conversation = await _own(db, user_id, conversation_id, lock=True)
        newest = await db.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation.id)
            .order_by(ChatMessage.id.desc())
            .limit(REMEMBERED_MESSAGES)
        )
        count = await db.scalar(
            select(func.count()).where(ChatMessage.conversation_id == conversation.id)
        )
        past = Past(
            conversation_id=conversation.id,
            user_id=user_id,
            pending=conversation.pending,
            messages=newest.all()[::-1],
            up_to_date=seen is None or seen == count,
        )
        conversation.pending = None
        db.add(ChatMessage(conversation_id=conversation.id, role="user", text=text, data={}))
        return past


async def finish_turn(
    past: Past, text: str, data: dict[str, Any], pending: dict[str, Any] | None
) -> None:
    async with transaction() as db:
        conversation = await db.get_one(Conversation, past.conversation_id, with_for_update=True)
        conversation.pending = pending
        db.add(ChatMessage(conversation_id=conversation.id, role="assistant", text=text, data=data))


async def read_conversation(user_id: int, conversation_id: str) -> list[ChatMessage]:
    async with transaction() as db:
        await _own(db, user_id, conversation_id)
        found = await db.scalars(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation_id)
            .order_by(ChatMessage.id)
        )
        return list(found.all())


async def _own(db: Any, user_id: int, conversation_id: str, lock: bool = False) -> Conversation:
    conversation = await db.get(Conversation, conversation_id, with_for_update=lock)
    if conversation is None or conversation.user_id != user_id:
        raise Refusal("conversation_not_found", "You have no conversation with that id.")
    return conversation


def for_model(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    """Past turns as plain text. Dishes are listed in the order they were on screen, so that
    'the second one' can be understood."""
    lines = []
    for message in messages:
        text = message.text
        if dishes := message.data.get("dishes"):
            listed = "; ".join(
                f"{n}. {d['name']} [{d['dish_id']}] ₹{d['price']} at {d['restaurant_name']}"
                for n, d in enumerate(dishes, start=1)
            )
            text += f"\n(Shown on screen, in this order: {listed})"
        lines.append({"role": message.role, "content": text})
    return lines
