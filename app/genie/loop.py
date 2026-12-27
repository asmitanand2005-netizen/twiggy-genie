"""One turn of the chat: the user's message in, a stream of events out.

There are two paths. A clear yes to a preview is handled by code alone: it places the order and
no model is involved. Everything else goes to the model, which calls tools until it has an answer.
"""

import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from app import rules
from app.genie import gates, history, prompt, replies, steps
from app.genie import tools as mcp_tools
from app.genie.model import Model, ModelUnavailable, ToolCall
from app.genie.tools import Toolbox, ToolResult, open_toolbox
from app.services import orders, users, usual, weather

log = logging.getLogger("twiggy.genie")

MAX_TOOL_CALLS = 8
READS = {"search_restaurants", "get_menu", "view_cart", "track_order"}

Event = dict[str, Any]


class Turn:
    def __init__(self, past: history.Past, tools: Toolbox, message: str) -> None:
        self.past = past
        self.tools = tools
        self.message = message
        self.model = Model()
        self.trace: list[Event] = []
        self.calls_made = 0
        self.answered: set[str] = set()  # reads already done since the cart last changed
        self.preview: dict[str, Any] | None = None  # the preview this reply must show
        self.order: dict[str, Any] | None = None  # an order placed or looked up in this turn
        self.dishes: dict[str, dict[str, Any]] = {}  # every dish seen, by id
        self.amounts: set[int] = {20, 2000} | gates.numbers_in(message)
        self.names: set[str] = set()  # dishes, places and cuisines that Genie may offer
        self.cap: int | None = None
        self.changed = False  # did this turn use a tool that can change something?
        for old in past.messages:
            if old.role == "user":
                self.amounts |= gates.numbers_in(old.text)
            else:
                self.names |= set(old.data.get("names", []))
            self.amounts |= set(old.data.get("amounts", []))
            self.dishes |= {d["dish_id"]: d for d in old.data.get("dishes", [])}

    # --- Tools ---

    async def use(self, name: str, arguments: dict[str, Any]) -> AsyncIterator[Event]:
        """Call one tool. Yields the events for the trace, then the result as the last one."""
        call_id = uuid.uuid4().hex[:8]
        yield {"type": "tool_start", "call_id": call_id, "name": name, "arguments": arguments}
        started = time.perf_counter()
        result = await self.tools.call(name, arguments)
        self._remember(name, result)
        summary, refused = steps.describe(name, arguments, result.data)
        entry = {
            "call_id": call_id,
            "name": name,
            "arguments": arguments,
            "ok": result.ok,
            "ms": round((time.perf_counter() - started) * 1000),
            "summary": summary,
            "refused": refused,
        }
        self.trace.append(entry)
        yield {"type": "tool_end", **entry}
        yield {"type": "result", "result": result}

    def _remember(self, name: str, result: ToolResult) -> None:
        self.amounts |= replies.amounts_from(result.data)
        self.names |= replies.names_from(result.data)
        self.dishes |= {d["dish_id"]: d for d in mcp_tools.dishes_in(result.data)}
        if result.ok and name in ("add_to_cart", "preview_order"):
            self.preview = result.data if name == "preview_order" else None
        if name not in READS:
            self.changed = True
        if name == "add_guest" and result.ok:
            # What suited everyone before may not now: the bill, the dishes and the searches.
            self.preview = None
            self.answered.clear()
            self.dishes.clear()
            self.names.clear()
        if name == "add_to_cart" and result.ok:
            self.answered.clear()
        if result.ok and "max_total" in result.data:
            self.cap = result.data["max_total"]
        if result.ok and result.data.get("order_id"):
            self.order = result.data

    # --- Path 1: code only ---

    async def approve(self, confirmation_id: str) -> AsyncIterator[Event]:
        """The user said yes to this preview."""
        placed = None
        async for event in self.use("place_order", {"confirmation_id": confirmation_id}):
            if event["type"] == "result":
                placed = event["result"]
            else:
                yield event
        if placed.ok and placed.data["order_id"]:
            yield self.say(replies.receipt_text(placed.data))
            return
        # Nothing was ordered: a second yes is needed, or something changed since the preview.
        intro = "" if placed.ok else f"Nothing was ordered. {placed.data['message']}"
        async for event in self.show_preview(intro):
            yield event

    async def show_preview(self, intro: str = "") -> AsyncIterator[Event]:
        async for event in self.use("preview_order", {}):
            if event["type"] != "result":
                yield event
            elif event["result"].ok:
                yield self.say(intro)
            else:
                yield self.say(event["result"].data["message"])

    # --- Path 2: the model ---

    async def think(self) -> AsyncIterator[Event]:
        notes = []
        async for event in self._save_limits():
            if event["type"] == "note":
                notes.append(event["text"])
            else:
                yield event

        cart = (await self.tools.call("view_cart", {})).data
        profile = await users.get_profile(self.past.user_id)
        recent = await orders.list_orders(self.past.user_id, limit=3)
        habit = await usual.find(self.past.user_id)
        self.cap = cart["max_total"]
        self.names |= replies.names_from(cart)
        self.amounts |= replies.amounts_from(cart) | {profile.budget or 0}
        self.amounts |= {order.total for order in recent}
        self.names |= {order.restaurant_name for order in recent}

        hidden = {"place_order"}
        asked_about_cancelling = self.past.pending == {"kind": "cancel"}
        if not gates.asks_to_cancel(self.message) and not (
            asked_about_cancelling and gates.is_yes(self.message)
        ):
            hidden.add("cancel_order")
        offered = self.tools.for_model(hidden)

        if habit:
            self.names |= replies.names_from(habit.model_dump())
            self.amounts |= replies.amounts_from(habit.model_dump())

        now = weather.last_known(profile.city)
        system = prompt.system_prompt(profile, cart, recent, habit, now, notes)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system},
            *history.for_model(self.past.messages),
            {"role": "user", "content": self.message},
        ]
        while True:
            may_call = self.calls_made < MAX_TOOL_CALLS
            # With a priced order in hand, code can show the bill without the model's words.
            answer = await self.model.complete(
                messages, offered if may_call else None, patient=self.preview is None
            )
            if not answer.tool_calls or not may_call:
                break
            messages.append(answer.raw)
            for call in answer.tool_calls:
                async for event in self._model_call(call, hidden):
                    if event["type"] == "result":
                        content = json.dumps(event["content"], ensure_ascii=False)
                        messages.append(
                            {"role": "tool", "tool_call_id": call.id, "content": content}
                        )
                    else:
                        yield event

        # Only an order looked up in this turn may be called placed: an old one is no excuse.
        text, has_order = replies.tidy(answer.text), self.order is not None
        # Genie may add the delivery fee to a price itself.
        amounts = self.amounts | {amount + rules.DELIVERY_FEE for amount in self.amounts}
        if wrong := replies.problems(text, amounts, has_order, self.names):
            messages += [
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": f"(From the site, not the user) {' '.join(wrong)} "
                    "Write the same reply again without that.",
                },
            ]
            try:
                again = await self.model.complete(messages, patient=False)
                text = replies.tidy(again.text)
            except ModelUnavailable:
                pass  # keep the first reply, without its untrue sentences
            text = replies.without_problems(text, amounts, has_order, self.names)

        # "Which address?" is about the bill on screen, so show the bill again under the answer.
        # Then a yes still answers Genie's latest message, and the user sees what they agree to.
        if self._is_about_the_bill(text):
            async for event in self.use("preview_order", {}):
                if event["type"] != "result":
                    yield event
        yield self.say(text)

    def _is_about_the_bill(self, text: str) -> bool:
        """The user asked something while a bill was waiting, and nothing has changed since."""
        was_waiting = (self.past.pending or {}).get("kind") == "order"
        untouched = not (self.changed or self.order or self.preview)
        return was_waiting and untouched and "?" in self.message and "?" not in text

    async def _save_limits(self) -> AsyncIterator[Event]:
        """Save an allergy, a cap or a guest's diet in the message before anything else happens."""
        limits: dict[str, Any] = {}
        if avoid := gates.allergens_in(self.message):
            limits["exclude_allergens"] = avoid
        if cap := gates.cap_in(self.message):
            limits["max_total"] = cap
        for person, diet in gates.guest_diets_in(self.message).items():
            async for event in self.use("add_guest", {"person": person, "diet": diet}):
                if event["type"] != "result":
                    yield event
                elif not event["result"].ok:
                    raise RuntimeError(f"a guest was not saved: {event['result'].data}")
            note = f'Already saved as a guest: "{person}", {diet}. Do not add them again.'
            yield {"type": "note", "text": note}
        if not limits:
            return
        async for event in self.use("preview_order", limits):
            if event["type"] != "result":
                yield event
                continue
            self.preview = None  # it was only for saving: the model has not replied yet
            result = event["result"]
            if result.data.get("code") in ("invalid_arguments", "internal_error"):
                raise RuntimeError(f"limits were not saved: {result.data}")
            note = f"Already saved from this message, for the whole order: {json.dumps(limits)}."
            if not result.ok and result.data["code"] != "cart_empty":
                note += f" The cart now has a problem: {result.data['message']}"
            yield {"type": "note", "text": note}

    async def _model_call(self, call: ToolCall, hidden: set[str]) -> AsyncIterator[Event]:
        """Run a call the model asked for, or tell it why not."""
        self.calls_made += 1
        problem = None
        key = f"{call.name} {json.dumps(call.arguments, sort_keys=True)}"
        if self.calls_made > MAX_TOOL_CALLS:
            problem = "No more calls in this turn. Reply with what you have."
        elif call.arguments is None:
            problem = "The arguments were not valid JSON."
        elif call.name in hidden:
            problem = "Not available: the user's latest message did not ask for this."
        elif call.name in READS and key in self.answered:
            problem = "You already have this answer above. Change the search, or reply now."
        elif self._invents_cap(call.arguments):
            problem = "The user gave no spending cap, so do not set one. Call again without it."
        elif self._raises_cap(call.arguments):
            problem = (
                "Only the user can raise their spending cap. State the exact new total and ask, "
                "or mention the 'Clear cart and limits' button next to the cart."
            )
        if problem:
            entry = {
                "call_id": uuid.uuid4().hex[:8],
                "name": call.name,
                "arguments": call.arguments or {},
                "ok": False,
                "ms": 0,
                "summary": "Genie's own checks skipped this step",
                "refused": True,
                "detail": problem,
            }
            self.trace.append(entry)
            yield {"type": "tool_end", **entry}
            yield {"type": "result", "content": {"error": problem}}
            return
        if call.name in READS:
            self.answered.add(key)
        async for event in self.use(call.name, call.arguments):
            if event["type"] == "result":
                content = mcp_tools.for_model(event["result"].data)
                if self.calls_made == MAX_TOOL_CALLS:
                    content |= {"note": "That was your last call. Reply now with what you have."}
                yield {"type": "result", "content": content}
            else:
                yield event

    def _invents_cap(self, arguments: dict[str, Any]) -> bool:
        """A cap must be a figure the user wrote, agreed to, or their own usual budget."""
        wanted = arguments.get("max_total")
        if wanted is None or wanted == self.cap:
            return False
        try:
            wanted = float(wanted)
        except (TypeError, ValueError):
            return False  # the server explains what is wrong with it
        said = [self.message, *(m.text for m in self.past.messages if m.role == "user")]
        if gates.is_yes(self.message) and self.past.messages:
            said.append(self.past.messages[-1].text)
        agreed = any(gates.gives_amount(text, wanted) for text in said)
        return not agreed and "budget" not in self.message.lower()

    def _raises_cap(self, arguments: dict[str, Any]) -> bool:
        wanted = arguments.get("max_total")
        if wanted is None or self.cap is None:
            return False
        try:
            wanted = float(wanted)  # the server accepts "900" too
        except (TypeError, ValueError):
            return True
        said = self.message
        if gates.is_yes(said) and self.past.up_to_date and self.past.messages:
            # "It comes to ₹564, shall I raise your limit?" "yes": they agreed to that figure.
            said = self.past.messages[-1].text
        return wanted > self.cap and wanted not in gates.numbers_in(said)

    # --- The reply ---

    def say(self, text: str) -> Event:
        text, ids = replies.take_dish_ids(
            text, {dish_id: dish["name"] for dish_id, dish in self.dishes.items()}
        )
        if self.preview:
            text = replies.without_questions(replies.without_bill(text))
            text = f"{text}\n\n{replies.preview_text(self.preview)}".strip()
        text = text or "Sorry, I could not find a good answer. Could you put it another way?"
        return {
            "type": "message",
            "text": text,
            "dishes": [self.dishes[i] for i in ids if i in self.dishes],
            "preview": self.preview,
            "order": self.order,
        }

    def pending(self, text: str) -> dict[str, Any] | None:
        """The question this reply asks, if a plain yes would answer it."""
        if self.preview:
            return {"kind": "order", "confirmation_id": self.preview["confirmation_id"]}
        if text.rstrip().endswith("?") and "cancel" in text.lower():
            return {"kind": "cancel"}
        return None


async def run(
    past: history.Past, token: str, message: str, confirm: str | None, review: bool
) -> AsyncIterator[Event]:
    """The whole turn. `confirm` and `review` are the website's buttons."""
    yield {"type": "conversation", "conversation_id": past.conversation_id}
    waiting = (past.pending or {}).get("confirmation_id")
    turn = None
    reply: Event = {"type": "message", "text": "", "dishes": [], "preview": None, "order": None}
    try:
        async with open_toolbox(token) as tools:
            turn = Turn(past, tools, message)
            if confirm and confirm != waiting:
                steps = turn.show_preview("That preview is out of date, so nothing was ordered.")
            elif waiting and (confirm or (gates.is_yes(message) and past.up_to_date)):
                steps = turn.approve(waiting)
            elif review:
                steps = turn.show_preview()
            else:
                steps = turn.think()
            try:
                async for event in steps:
                    if event["type"] == "message":
                        reply = event
                    else:
                        yield event
            except ModelUnavailable as error:
                # If the order was already priced, code can still show it.
                reply = turn.say("") if turn.preview else {**reply, "text": str(error)}
    except Exception:
        log.exception("chat turn failed")
        reply["text"] = "Something went wrong on our side. Please check your cart and try again."
    pending = turn.pending(reply["text"]) if turn and reply["preview"] == turn.preview else None
    data = {key: reply[key] for key in ("dishes", "preview", "order")}
    if turn:
        data |= {
            "trace": turn.trace,
            "amounts": sorted(turn.amounts),
            "names": replies.names_in(reply["text"], turn.names),
            "usage": vars(turn.model.usage),
        }
    await history.finish_turn(past, reply["text"], data, pending)
    yield reply
    yield {"type": "done", "usage": data.get("usage")}
