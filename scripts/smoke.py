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
    "add_guest",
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
    began = time.perf_counter()

    def token_works() -> bool:
        users["plain"] = site.user(diet="nonveg")
        users["peanut"] = site.user(diet="nonveg", allergens=["peanut"])
        return True

    def order_track_cancel() -> bool:
        user = users["plain"]
        menu = user.call("get_menu", restaurant_id="R001").data
        assert len(menu["dishes"]) == 25, "R001 should show 25 dishes"
        user.add("D0001")
        assert user.call("view_cart").data["total"] == 363
        order_id = user.place(user.preview()).data["order_id"]
        print(f"      first order placed {time.perf_counter() - began:.1f}s after starting")
        assert user.call("track_order", order_id=order_id).data["status"] == "PLACED"
        assert user.call("cancel_order", order_id=order_id).data["status"] == "CANCELLED"
        return user.call("view_cart").data["items"] == []

    def peanut_refused() -> bool:
        reply = users["peanut"].call("add_to_cart", dish_id="D0010")
        return reply.is_error and reply.code == "allergen_conflict"

    steps = [
        ("site responds", lambda: httpx.get(f"{site.url}/ping", timeout=90).status_code == 200),
        ("database responds", lambda: httpx.get(f"{site.url}/health", timeout=30).is_success),
        ("eval tokens", token_works),
        ("all 9 tools", lambda: {t.name for t in users["plain"].tools()} == TOOLS),
        ("search", lambda: users["plain"].call("search_restaurants").data["count"] > 0),
        ("menu, cart, preview, order, track, cancel", order_track_cancel),
        ("a peanut order is refused", peanut_refused),
    ]
    return all([check(name, step) for name, step in steps])


if __name__ == "__main__":
    sys.exit(0 if main(sys.argv[1]) else 1)
