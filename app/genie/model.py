"""The language model. One function: send messages and tools, get text or tool calls back.

This is the OpenAI chat format, which Gemini and most other providers accept, so changing
provider means changing settings and not code.
"""

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx2

from app.config import settings

log = logging.getLogger("twiggy.genie")

TIMEOUT = httpx2.Timeout(12, connect=10)  # an answer normally takes 1 to 4 seconds
RETRY_AFTER_SECONDS = 1.5
# The free tier also limits requests per minute. Waiting a little beats "Genie is busy".
LONGEST_WAIT_SECONDS = 35
OUT_FOR_THE_DAY_SECONDS = 600


# When each failing model may be tried again. Shared by every chat on this server.
_resting_until: dict[str, float] = {}
_out_of_quota: set[str] = set()  # those that said when to come back. The rest only had a hiccup.


class ModelUnavailable(Exception):
    """No model could answer. The message is safe to show the user."""


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] | None  # None if the model wrote broken JSON


@dataclass
class Answer:
    text: str
    tool_calls: list[ToolCall]
    # The model's message exactly as it came. It must go back unchanged: Gemini attaches a
    # signature to tool calls and rejects a conversation where it is missing.
    raw: dict[str, Any]


@dataclass
class Usage:
    """Tokens spent in one turn, for the cost figure in the evals."""

    model: str = ""
    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0


@dataclass
class Model:
    usage: Usage = field(default_factory=Usage)

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        patient: bool = True,
    ) -> Answer:
        """Try the main model, then the fallbacks, which have their own free quotas.

        If all fail, wait for a short quota to return, unless the caller is not `patient`.
        """
        if not settings.gemini_api_key:
            raise ModelUnavailable("Genie is not switched on yet: the site has no model key.")
        for may_wait in (True, False):
            # A resting model goes last, not out: another may be out of quota for the day.
            for name in sorted(settings.models, key=lambda name: _rest_left(name) > 0):
                if _rest_left(name) > LONGEST_WAIT_SECONDS:
                    continue
                if answer := await self._ask(name, messages, tools):
                    return answer
            next_up = min(settings.models, key=_rest_left)
            wait = _rest_left(next_up)
            if not (may_wait and patient) or not 0 < wait <= LONGEST_WAIT_SECONDS:
                break
            await asyncio.sleep(wait if next_up in _out_of_quota else RETRY_AFTER_SECONDS)
        if wait > OUT_FOR_THE_DAY_SECONDS:
            raise ModelUnavailable(
                "Genie has used up its free AI quota for today. You can still find dishes under "
                "Restaurants, add them to your cart and order from there."
            )
        raise ModelUnavailable("Genie is busy right now. Please try again in a minute.")

    async def _ask(
        self, name: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> Answer | None:
        """One model. A server error or an odd answer is tried once more, because most pass."""
        for attempt in (1, 2):
            reply = await self._send(name, messages, tools)
            if reply is None:
                break  # it timed out, and the user has waited long enough
            if reply.status_code == 200 and (answer := self._read(name, reply)):
                return answer
            if 400 <= reply.status_code < 500:
                break  # out of quota, or a bad request: the same call will not work again
            if attempt == 1:
                await asyncio.sleep(RETRY_AFTER_SECONDS)
        told = _told_to_wait(reply)
        (_out_of_quota.add if told else _out_of_quota.discard)(name)
        _resting_until[name] = time.monotonic() + (told or settings.model_rest_seconds)
        return None

    async def _send(
        self, name: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
    ) -> httpx2.Response | None:
        body: dict[str, Any] = {"model": name, "messages": messages, "reasoning_effort": "low"}
        if tools:
            body["tools"] = tools
        try:
            async with httpx2.AsyncClient(timeout=TIMEOUT) as http:
                reply = await http.post(
                    f"{settings.gemini_base_url.rstrip('/')}/chat/completions",
                    json=body,
                    headers={"Authorization": f"Bearer {settings.gemini_api_key}"},
                )
        except httpx2.HTTPError as error:
            log.warning("model=%s failed: %s", name, type(error).__name__)
            return None
        if reply.status_code != 200:
            # A quota error ends with the exact limit, so keep all of it.
            log.warning("model=%s status=%d %s", name, reply.status_code, reply.text[:2000])
        return reply

    def _read(self, name: str, reply: httpx2.Response) -> Answer | None:
        try:
            data = reply.json()
            message = data["choices"][0]["message"]
            calls = [_tool_call(call) for call in message.get("tool_calls") or []]
            text = _text(message.get("content"))
        except (ValueError, LookupError, TypeError, AttributeError):
            log.warning("model=%s sent an unreadable answer", name)
            return None
        usage = data.get("usage") or {}
        self.usage.model = name
        self.usage.requests += 1
        self.usage.prompt_tokens += usage.get("prompt_tokens") or 0
        # total - prompt, because thinking tokens are billed but not always listed.
        total = (usage.get("total_tokens") or 0) - (usage.get("prompt_tokens") or 0)
        self.usage.completion_tokens += max(total, usage.get("completion_tokens") or 0)
        if not calls and not text.strip():
            return None  # an empty answer is worth one retry
        return Answer(text=text, tool_calls=calls, raw={"role": "assistant", **message})


def _rest_left(name: str) -> float:
    return _resting_until.get(name, 0) - time.monotonic()


def _told_to_wait(reply: httpx2.Response | None) -> float | None:
    """Gemini says when its quota returns: seconds for the minute limit, hours for the day."""
    told = reply is not None and re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', reply.text)
    return float(told[1]) + 1 if told else None


def _text(content: Any) -> str:
    """Some providers send a list of parts instead of one string."""
    if isinstance(content, list):
        return "".join(part.get("text") or "" for part in content)
    return content or ""


def _tool_call(call: dict[str, Any]) -> ToolCall:
    try:
        arguments = json.loads(call["function"].get("arguments") or "{}")
    except ValueError:
        arguments = None
    if not isinstance(arguments, dict):
        arguments = None
    return ToolCall(id=call.get("id") or "", name=call["function"]["name"], arguments=arguments)
