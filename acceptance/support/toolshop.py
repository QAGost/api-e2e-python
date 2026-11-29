"""Arrange steps in the language of the domain.

Tests use these to get the system into a starting state through its public
API (never through a database or back door), then exercise and assert the
behaviour under test directly. Each step fails loudly if setup does not work,
so a broken precondition is not mistaken for a failing criterion.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from .client import ApiClient

PASSWORD = "Acc3ptance!Test"


def unique_email() -> str:
    # example.com is reserved (RFC 2606): no mail can reach a real person.
    return f"acceptance+{uuid.uuid4().hex[:12]}@example.com"


def customer_details(**overrides) -> dict:
    details = {
        "first_name": "Acceptance",
        "last_name": "Tester",
        "email": unique_email(),
        "password": PASSWORD,
        "dob": "1990-01-01",
        "phone": "0612345678",
        "address": {
            "street": "Teststraat",
            "house_number": "1",
            "city": "Utrecht",
            "state": "Utrecht",
            "country": "NL",
            "postal_code": "3511AB",
        },
    }
    details.update(overrides)
    return details


@dataclass
class Customer:
    id: str
    email: str
    password: str
    token: str
    details: dict


def _ok(response, *statuses, step: str):
    if response.status_code not in statuses:
        raise RuntimeError(f"setup step '{step}' failed: {response.status_code} {response.text[:300]}")
    return response.json() if response.content else None


def register(api: ApiClient, **overrides) -> dict:
    details = customer_details(**overrides)
    _ok(api.post("/users/register", json=details), 201, step="register customer")
    return details


def login(api: ApiClient, email: str, password: str) -> str:
    return _ok(api.post("/users/login", json={"email": email, "password": password}), 200, step="log in")[
        "access_token"
    ]


def new_customer(api: ApiClient, **overrides) -> Customer:
    details = register(api, **overrides)
    token = login(api, details["email"], details["password"])
    me = _ok(api.get("/users/me", token=token), 200, step="read own profile")
    return Customer(id=me["id"], email=details["email"], password=details["password"], token=token, details=details)


def new_cart(api: ApiClient) -> str:
    return _ok(api.post("/carts"), 201, step="create cart")["id"]


def add_to_cart(api: ApiClient, cart_id: str, product_id: str, quantity: int) -> None:
    _ok(
        api.post(f"/carts/{cart_id}", json={"product_id": product_id, "quantity": quantity}),
        200,
        step="add product to cart",
    )


def cart_lines(api: ApiClient, cart_id: str) -> dict[str, int]:
    """product_id -> quantity for every line in the cart."""
    cart = _ok(api.get(f"/carts/{cart_id}"), 200, step="read cart")
    return {line["product_id"]: line["quantity"] for line in cart.get("cart_items") or []}


def in_stock_products(api: ApiClient, count: int) -> list[dict]:
    products = _ok(api.get("/products", params={"sort": "price,asc"}), 200, step="list products")["data"]
    chosen = [p for p in products if p.get("in_stock")][:count]
    if len(chosen) < count:
        raise RuntimeError(f"setup needs {count} in-stock products, the first page has {len(chosen)}")
    return chosen


def billing_address(api: ApiClient, country: str = "NL", postcode: str = "1012AB") -> dict:
    """A billing address the system accepts: the service validates city against country, so use its own lookup."""
    found = _ok(
        api.get("/postcode-lookup", params={"country": country, "postcode": postcode}), 200, step="look up postcode"
    )
    return {
        "billing_street": found["street"],
        "billing_city": found["city"],
        "billing_state": found.get("state") or "",
        "billing_country": found["country"],
        "billing_postal_code": found["postcode"],
    }


def order_request(cart_id: str, address: dict) -> dict:
    return {**address, "cart_id": cart_id, "payment_method": "cash-on-delivery", "payment_details": {}}
