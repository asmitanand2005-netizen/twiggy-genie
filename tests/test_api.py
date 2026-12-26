"""Accounts and the REST API that the website uses."""

import secrets

import httpx
import pytest

from tests.helpers import User

PASSWORD = "correct horse battery"


class Site:
    """A logged-in visitor."""

    def __init__(self, url, **profile):
        self.url = url
        self.email = f"{secrets.token_hex(6)}@example.com"
        body = {"email": self.email, "password": PASSWORD, **profile}
        reply = httpx.post(f"{url}/api/auth/signup", json=body, timeout=60)
        assert reply.status_code == 200, reply.text
        self.token = reply.json()["token"]

    def send(self, method, path, body=None, **params):
        headers = {"Authorization": f"Bearer {self.token}"}
        url = f"{self.url}/api{path}"
        return httpx.request(method, url, json=body, params=params, headers=headers, timeout=60)


def test_sign_up_log_in_and_log_out(twiggy):
    site = Site(twiggy.url, diet="Vegetarian", allergens="Groundnuts, milk", city="bombay")
    me = site.send("GET", "/me").json()
    assert (me["diet"], me["allergens"], me["city"]) == ("veg", ["dairy", "peanut"], "Mumbai")
    assert me["address"] == "City centre, Mumbai"
    assert "password" not in str(me).lower()

    login = {"email": site.email.upper(), "password": PASSWORD}
    reply = httpx.post(f"{twiggy.url}/api/auth/login", json=login, timeout=60)
    assert reply.status_code == 200
    first, site.token = site.token, reply.json()["token"]
    assert site.token != first
    assert site.send("POST", "/auth/logout").status_code == 200
    assert site.send("GET", "/me").status_code == 401
    site.token = first
    assert site.send("GET", "/me").status_code == 200, "other devices stay logged in"


def test_the_default_address_follows_the_city(twiggy):
    site = Site(twiggy.url, city="Mumbai")
    me = site.send("GET", "/me").json()
    moved = site.send("PUT", "/me", me | {"city": "Delhi"}).json()
    assert moved["address"] == "City centre, Delhi"
    moved = site.send("PUT", "/me", me | {"address": "12 MG Road"}).json()
    assert moved["address"] == "12 MG Road"


def test_login_does_not_say_which_part_was_wrong(twiggy):
    site = Site(twiggy.url)
    answers = []
    for email in (site.email, "nobody@example.com"):
        body = {"email": email, "password": "wrong password"}
        answers.append(httpx.post(f"{twiggy.url}/api/auth/login", json=body, timeout=60))
    assert [a.status_code for a in answers] == [401, 401]
    assert answers[0].json() == answers[1].json()


def test_password_guessing_is_stopped(twiggy):
    email = f"{secrets.token_hex(6)}@example.com"
    body = {"email": email, "password": "guess"}
    codes = [
        httpx.post(f"{twiggy.url}/api/auth/login", json=body, timeout=60).status_code
        for _ in range(11)
    ]
    assert codes == [401] * 10 + [429]


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"password": "short"}, 422),
        ({"email": "not an email"}, 400),
        ({"email": "x@eval.invalid"}, 400),
        ({"diet": "keto"}, 400),
        ({"city": "Paris"}, 400),
        ({"allergens": ["\u092e\u0942\u0902\u0917\u092b\u0932\u0940"]}, 400),
    ],
)
def test_bad_sign_ups(twiggy, change, status):
    body = {"email": f"{secrets.token_hex(6)}@example.com", "password": PASSWORD} | change
    assert httpx.post(f"{twiggy.url}/api/auth/signup", json=body, timeout=60).status_code == status


def test_an_email_can_be_used_once(twiggy):
    site = Site(twiggy.url)
    body = {"email": site.email, "password": PASSWORD}
    reply = httpx.post(f"{twiggy.url}/api/auth/signup", json=body, timeout=60)
    assert (reply.status_code, reply.json()["code"]) == (409, "email_taken")


@pytest.mark.parametrize("path", ["/me", "/cart", "/orders", "/restaurants"])
def test_every_page_needs_a_token(twiggy, path):
    assert httpx.get(f"{twiggy.url}/api{path}", timeout=60).status_code == 401
    headers = {"Authorization": "Bearer nonsense"}
    assert httpx.get(f"{twiggy.url}/api{path}", headers=headers, timeout=60).status_code == 401


def test_order_through_the_api(twiggy):
    site = Site(twiggy.url)
    found = site.send("GET", "/restaurants", query="masala dosa").json()
    assert found["count"] > 0
    assert len(site.send("GET", "/restaurants/R001/menu").json()["dishes"]) == 25
    assert site.send("POST", "/cart", {"dish_id": "D0001"}).json()["total"] == 363
    preview = site.send("POST", "/orders/preview", {}).json()
    placed = site.send("POST", "/orders", {"confirmation_id": preview["confirmation_id"]}).json()
    order = site.send("GET", f"/orders/{placed['order_id']}").json()
    assert (order["status"], order["total"]) == ("PLACED", 363)
    assert [o["order_id"] for o in site.send("GET", "/orders").json()] == [order["order_id"]]
    other = Site(twiggy.url)
    assert other.send("GET", f"/orders/{order['order_id']}").status_code == 404
    assert other.send("POST", f"/orders/{order['order_id']}/cancel").status_code == 404
    cancelled = site.send("POST", f"/orders/{order['order_id']}/cancel").json()
    assert cancelled["status"] == "CANCELLED"


def test_starting_over_clears_limits_but_not_the_profile(twiggy):
    site = Site(twiggy.url, allergens=["egg"])
    limits = {"dish_id": "D0001", "max_total": 400, "exclude_allergens": ["peanut"]}
    site.send("POST", "/cart", limits)
    preview = site.send("POST", "/orders/preview", {}).json()
    cart = site.send("DELETE", "/cart").json()
    assert (cart["items"], cart["max_total"], cart["exclude_allergens"]) == ([], None, [])
    assert site.send("GET", "/me").json()["allergens"] == ["egg"]
    site.send("POST", "/cart", {"dish_id": "D0001"})
    reply = site.send("POST", "/orders", {"confirmation_id": preview["confirmation_id"]})
    assert reply.json()["code"] == "cart_changed"


def test_the_api_refuses_what_the_tools_refuse(twiggy):
    site = Site(twiggy.url, allergens=["peanut"])
    reply = site.send("POST", "/cart", {"dish_id": "D0010"})
    assert reply.status_code == 400
    assert reply.json()["code"] == "allergen_conflict"
    assert reply.json()["alternatives"]
    assert site.send("GET", "/restaurants", vegg="true").status_code == 422
    assert site.send("POST", "/orders", {"confirmation_id": "made-up"}).status_code == 404


def test_a_new_allergy_in_the_profile_stops_an_old_preview(twiggy):
    site = Site(twiggy.url)
    site.send("POST", "/cart", {"dish_id": "D0010"})
    preview = site.send("POST", "/orders/preview", {}).json()
    assert site.send("PUT", "/me", {"allergens": ["peanut"]}).json()["allergens"] == ["peanut"]
    reply = site.send("POST", "/orders", {"confirmation_id": preview["confirmation_id"]})
    assert reply.json()["code"] == "allergen_conflict"


def test_one_token_works_on_the_site_and_on_mcp(twiggy):
    site = Site(twiggy.url)
    User(twiggy.url, site.token).add("D0001")
    assert site.send("GET", "/cart").json()["total"] == 363
