"""One exception for every refusal, so the REST API and MCP tools report them the same way."""

from typing import Any


class Refusal(Exception):
    """The request is understood but not allowed. Raising it rolls the transaction back."""

    def __init__(self, code: str, message: str, alternatives: list[Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.alternatives = alternatives or []
