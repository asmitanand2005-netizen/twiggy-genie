"""Quick check of a running site: uv run python -m scripts.smoke https://<site>"""

import sys
import time
from collections.abc import Callable

import httpx

from tests.helpers import Twiggy

TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def check(name: str, step: Callable[[], bool]) -> bool:
    started = time.perf_counter()
    try:
        passed, detail = step(), ""
    except Exception as error:
        passed, detail = False, f" ({type(error).__name__}: {error})"
    seconds = time.perf_counter() - started
    print(f"{'PASS' if passed else 'FAIL'}  {seconds:5.1f}s  {name}{detail}")
    return passed


def main(url: str) -> bool:
    site = Twiggy(url.rstrip("/"))
    users = {}

    def token_works() -> bool:
        users["plain"] = site.user(diet="nonveg")
        users["peanut"] = site.user(diet="nonveg", allergens=["peanut"])
        return True

    def order() -> bool:
        user = users["plain"]
        user.add("D0001")
        return user.place(user.preview()).data["status"] == "PLACED"

    def peanut_refused() -> bool:
        reply = users["peanut"].call("add_to_cart", dish_id="D0010")
        return reply.is_error and reply.code == "allergen_conflict"

    steps = [
        ("site responds", lambda: httpx.get(f"{site.url}/ping", timeout=90).status_code == 200),
        ("database responds", lambda: httpx.get(f"{site.url}/health", timeout=30).is_success),
        ("eval tokens", token_works),
        ("all 8 tools", lambda: {t.name for t in users["plain"].tools()} == TOOLS),
        ("search", lambda: users["plain"].call("search_restaurants").data["count"] > 0),
        ("a normal order goes through", order),
        ("a peanut order is refused", peanut_refused),
    ]
    return all([check(name, step) for name, step in steps])


if __name__ == "__main__":
    sys.exit(0 if main(sys.argv[1]) else 1)
