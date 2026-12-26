"""Shows the confirmation rules on a running site: uv run python -m scripts.confirmation URL

ARCHITECTURE.md explains each step. Orders are simulated, and the users are made for this run.
"""

import sys
from typing import Any

from tests.helpers import Twiggy

DISH = "D0001"  # Mysore Masala Dosa, ₹343


def main(url: str) -> bool:
    site = Twiggy(url.rstrip("/"))
    user, stranger = site.user(), site.user()
    results = []

    def expect(what: str, wanted: str, reply: Any) -> None:
        got = reply.code or reply.data.get("status") or "ok"
        results.append(got == wanted)
        print(f"{'PASS' if results[-1] else 'FAIL'}  {what:<46} -> {got}")

    def place(who: Any, confirmation_id: str) -> Any:
        return who.call("place_order", confirmation_id=confirmation_id)

    user.add(DISH)
    expect("An invented id", "confirmation_not_found", place(user, "cnf_the_user_agreed"))

    old = user.preview()["confirmation_id"]
    expect("Another user's id", "confirmation_not_found", place(stranger, old))

    user.add(DISH, 2, mode="set")
    expect("The cart changed after the preview", "cart_changed", place(user, old))

    new = user.preview()["confirmation_id"]
    first = place(user, new)
    expect("A fresh preview", "PLACED", first)

    again = place(user, new)
    same = again.data.get("order_id") == first.data.get("order_id")
    expect(f"The same id again ({'same' if same else 'SECOND'} order)", "PLACED", again)

    user.add(DISH, 6)  # 6 x 343 + 20 = 2,078
    big = user.preview()["confirmation_id"]
    expect("Above ₹2,000, first yes", "needs_second_confirmation", place(user, big))
    expect("The same id does not count twice", "needs_second_confirmation", place(user, big))
    expect("A second preview and yes", "PLACED", place(user, user.preview()["confirmation_id"]))
    return same and all(results)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(0 if main(sys.argv[1]) else 1)
