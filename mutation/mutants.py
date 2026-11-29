"""The mutant catalogue: realistic faults, each aimed at one acceptance criterion.

A mutant names the operation and response status it corrupts, an optional
condition on the request, and a function that edits the response in place and
returns True when it changed something. A mutant that never changes a response
during its run is reported as "not exercised", never as "survived".

To add one: pick a criterion, think of the bug a developer could plausibly ship
that the criterion should catch, and express it as a response change.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass

from .proxy import Exchange


@dataclass
class Mutant:
    id: str
    criterion: str
    operation: str  # "GET /products/{productId}", as the OpenAPI description names it
    status: int  # only responses with this status are mutated
    description: str
    mutate: Callable[[Exchange, dict], bool]
    when: Callable[[Exchange], bool] | None = None

    def matches(self, ex: Exchange) -> bool:
        return ex.operation == self.operation and ex.status == self.status and (self.when is None or self.when(ex))


CATALOGUE: list[Mutant] = []


def mutant(id, criterion, operation, status, description, when=None):
    def register(fn):
        CATALOGUE.append(Mutant(id, criterion, operation, status, description, fn, when))
        return fn

    return register


def status_flip(id, criterion, operation, from_status, to_status, description, body=None, when=None):
    def fn(ex: Exchange, _memory) -> bool:
        ex.status = to_status
        if body is not None or to_status == 204:
            ex.body = copy.deepcopy(body)
        return True

    CATALOGUE.append(Mutant(id, criterion, operation, from_status, description, fn, when))


FAKE_PRODUCT = {
    "id": "01MUTANTPRODUCT000000000000",
    "name": "Injected Widget",
    "price": 1.0,
    "in_stock": True,
    "category": {"id": "01MUTANTCATEGORY00000000000", "name": "Injected"},
}


def _dict(ex):
    return isinstance(ex.body, dict)


def _page(ex):
    return ex.body.get("data") if _dict(ex) else None


# --- AUTH-01 Customer registration -------------------------------------------


@mutant("REG-NO-ID", "AUTH-01.AC1", "POST /users/register", 201, "registration response omits the new account id")
def _(ex, m):
    return _dict(ex) and ex.body.pop("id", None) is not None


@mutant("REG-LEAKS-PASSWORD", "AUTH-01.AC1", "POST /users/register", 201, "registration response echoes the password")
def _(ex, m):
    if not _dict(ex):
        return False
    ex.body["password"] = "Acc3ptance!Test"
    return True


status_flip(
    "REG-DUPLICATE-ACCEPTED",
    "AUTH-01.AC2",
    "POST /users/register",
    409,
    201,
    "a duplicate email is accepted as a new registration",
)


@mutant(
    "REG-PASSWORD-RULE-SILENT",
    "AUTH-01.AC3",
    "POST /users/register",
    422,
    "a weak password is refused without saying why",
    when=lambda ex: _dict(ex) and "password" in ex.body and "required" not in str(ex.body["password"]),
)
def _(ex, m):
    ex.body = {"message": "The given data was invalid."}
    return True


@mutant(
    "REG-DROPS-FIELD-ERROR",
    "AUTH-01.AC4",
    "POST /users/register",
    422,
    "a validation response leaves out one of the field errors",
    when=lambda ex: _dict(ex) and "required" in str(ex.body),
)
def _(ex, m):
    ex.body.pop(list(ex.body)[-1])
    return True


@mutant(
    "REG-NO-MAX-LENGTH",
    "AUTH-01.AC5",
    "POST /users/register",
    422,
    "names longer than the documented maximum are accepted",
    when=lambda ex: _dict(ex) and set(ex.body) <= {"first_name", "last_name"} and "greater than" in str(ex.body),
)
def _(ex, m):
    ex.status, ex.body = 201, {"id": "01MUTANTUSER000000000000000"}
    return True


@mutant(
    "ME-MANGLES-UNICODE",
    "AUTH-01.AC6",
    "GET /users/me",
    200,
    "non-ASCII characters in names are lost on the way back (encoding bug)",
)
def _(ex, m):
    changed = False
    for key in ("first_name", "last_name"):
        value = ex.body.get(key) if _dict(ex) else None
        if value and not value.isascii():
            ex.body[key] = value.encode("ascii", "replace").decode()
            changed = True
    return changed


# --- AUTH-02 Login and session ----------------------------------------------


@mutant("LOGIN-EXPIRED-TOKEN", "AUTH-02.AC1", "POST /users/login", 200, "login issues a token that is already expired")
def _(ex, m):
    if not _dict(ex):
        return False
    ex.body["expires_in"] = 0
    return True


status_flip(
    "LOGIN-WRONG-PASSWORD-OK",
    "AUTH-02.AC2",
    "POST /users/login",
    401,
    200,
    "a wrong password still yields a token",
    body={"access_token": "mutant-token", "token_type": "bearer", "expires_in": 300},
)


@mutant("ME-WRONG-CUSTOMER", "AUTH-02.AC3", "GET /users/me", 200, "the profile endpoint returns another customer's id")
def _(ex, m):
    if not _dict(ex):
        return False
    ex.body["id"] = "01MUTANTOTHERCUSTOMER000000"
    return True


status_flip(
    "ME-NO-AUTH-CHECK",
    "AUTH-02.AC4",
    "GET /users/me",
    401,
    200,
    "the profile is served without a valid token",
    body={"id": "01MUTANTUSER000000000000000", "email": "someone@example.com"},
)


# --- AUTH-03 Authorization ---------------------------------------------------

status_flip(
    "USERS-NO-ROLE-CHECK",
    "AUTH-03.AC1",
    "GET /users",
    403,
    200,
    "customers can list all users",
    body={"current_page": 1, "data": [], "total": 0},
)
status_flip(
    "REPORT-NO-ROLE-CHECK",
    "AUTH-03.AC2",
    "GET /reports/customers-by-country",
    403,
    200,
    "customers can read sales reports",
    body=[],
)


# --- CAT-01 Catalogue ----------------------------------------------------------


@mutant(
    "LIST-DUPLICATE-ROW",
    "CAT-01.AC1",
    "GET /products",
    200,
    "a product appears twice on a page (and another one never appears)",
    when=lambda ex: len(_page(ex) or []) > 1,
)
def _(ex, m):
    ex.body["data"][-1] = copy.deepcopy(ex.body["data"][0])
    return True


@mutant("LIST-WRONG-TOTAL", "CAT-01.AC1", "GET /products", 200, "the paging total is off by one")
def _(ex, m):
    if not _dict(ex) or "total" not in ex.body:
        return False
    ex.body["total"] += 1
    return True


@mutant(
    "LIST-SORT-IGNORED",
    "CAT-01.AC2",
    "GET /products",
    200,
    "the sort direction is ignored",
    when=lambda ex: "sort" in ex.query,
)
def _(ex, m):
    data = _page(ex) or []
    if len(data) < 2:
        return False
    data.reverse()
    return True


@mutant(
    "LIST-PRICE-FILTER-LEAKS",
    "CAT-01.AC3",
    "GET /products",
    200,
    "the price filter lets an out-of-range product through",
    when=lambda ex: "between" in ex.query,
)
def _(ex, m):
    data = _page(ex)
    if not data:
        return False
    data[0]["price"] = 999.99
    return True


@mutant(
    "LIST-CATEGORY-FILTER-LEAKS",
    "CAT-01.AC4",
    "GET /products",
    200,
    "the category filter lets a product from another category through",
    when=lambda ex: "by_category" in ex.query,
)
def _(ex, m):
    data = _page(ex)
    if not data:
        return False
    data[0]["category"] = {**(data[0].get("category") or {}), "id": "01MUTANTCATEGORY00000000000"}
    return True


@mutant(
    "LIST-BEYOND-LAST-PAGE",
    "CAT-01.AC7",
    "GET /products",
    200,
    "a page past the last one repeats data instead of being empty",
)
def _(ex, m):
    if not _dict(ex) or ex.body.get("current_page", 0) <= ex.body.get("last_page", 0) or ex.body.get("data"):
        return False
    ex.body["data"] = [copy.deepcopy(FAKE_PRODUCT)]
    return True


@mutant(
    "DETAIL-PRICE-DRIFT",
    "CAT-01.AC5",
    "GET /products/{productId}",
    200,
    "the product detail shows a different price than the list",
)
def _(ex, m):
    if not _dict(ex) or "price" not in ex.body:
        return False
    ex.body["price"] = round(ex.body["price"] + 0.01, 2)
    return True


status_flip(
    "DETAIL-UNKNOWN-FOUND",
    "CAT-01.AC5",
    "GET /products/{productId}",
    404,
    200,
    "an unknown product id returns a product",
    body=FAKE_PRODUCT,
)


@mutant(
    "SEARCH-IRRELEVANT-HIT",
    "CAT-01.AC6",
    "GET /products/search",
    200,
    "search returns a product that does not match the term",
    when=lambda ex: bool(_page(ex)),
)
def _(ex, m):
    ex.body["data"].append(copy.deepcopy(FAKE_PRODUCT))
    return True


@mutant(
    "SEARCH-WILDCARD-MATCHES-ALL",
    "CAT-01.AC8",
    "GET /products/search",
    200,
    "special characters are treated as wildcards and match products",
    when=lambda ex: _page(ex) == [],
)
def _(ex, m):
    ex.body["data"] = [copy.deepcopy(FAKE_PRODUCT)]
    return True


@mutant(
    "QUERY-SEARCH-DIVERGES",
    "CAT-01.AC9",
    "QUERY /products/search",
    200,
    "the QUERY search drops its last match, so it no longer agrees with the GET search",
)
def _(ex, m):
    data = _page(ex)
    if not data or len(data) < 2:
        return False
    data.pop()
    return True


status_flip(
    "QUERY-ACCEPTS-ANY-BODY",
    "CAT-01.AC10",
    "QUERY /products/search",
    415,
    200,
    "a QUERY search with a non-JSON body is accepted",
    body={"current_page": 1, "data": [], "total": 0},
)


# --- CART-01 Cart --------------------------------------------------------------

status_flip(
    "CART-CREATE-WRONG-STATUS",
    "CART-01.AC1",
    "POST /carts",
    201,
    200,
    "creating a cart answers 200 instead of 201 Created",
)


def _lines(ex):
    return ex.body.get("cart_items") if _dict(ex) else None


@mutant("CART-LINE-MISSING", "CART-01.AC2", "GET /carts/{cartId}", 200, "the most recently added line is missing")
def _(ex, m):
    lines = _lines(ex)
    if not lines:
        return False
    lines.pop()
    return True


@mutant(
    "CART-LINE-SPLIT",
    "CART-01.AC3",
    "GET /carts/{cartId}",
    200,
    "adding a product again creates a second line instead of combining quantities",
)
def _(ex, m):
    for line in _lines(ex) or []:
        if line.get("quantity", 0) > 1:
            extra = copy.deepcopy(line)
            line["quantity"] -= 1
            extra.update(id=str(extra.get("id")) + "X", quantity=1)
            ex.body["cart_items"].append(extra)
            return True
    return False


@mutant("CART-QUANTITY-OFF-BY-ONE", "CART-01.AC4", "GET /carts/{cartId}", 200, "a line holds one more than was set")
def _(ex, m):
    lines = _lines(ex)
    if not lines:
        return False
    lines[0]["quantity"] += 1
    return True


@mutant(
    "CART-DELETE-NOT-IDEMPOTENT",
    "CART-01.AC5",
    "DELETE /carts/{cartId}/product/{productId}",
    204,
    "removing an already-removed product fails with 404",
)
def _(ex, m):
    seen = m.setdefault("deleted", set())
    if ex.path not in seen:
        seen.add(ex.path)
        return False
    ex.status, ex.body = 404, {"message": "Resource not found"}
    return True


status_flip(
    "CART-BAD-QUANTITY-ACCEPTED",
    "CART-01.AC6",
    "POST /carts/{id}",
    422,
    200,
    "invalid quantities or unknown products are accepted",
    body={"result": "item added or updated"},
)
status_flip(
    "CART-UNKNOWN-FOUND",
    "CART-01.AC7",
    "GET /carts/{cartId}",
    404,
    200,
    "an unknown or deleted cart id returns a cart",
    body={"id": "01MUTANTCART000000000000000", "cart_items": []},
)
status_flip(
    "CART-DOUBLE-DELETE-OK",
    "CART-01.AC8",
    "DELETE /carts/{cartId}",
    404,
    204,
    "deleting a cart that no longer exists still answers 204",
)


# --- PAY-01 Payment -------------------------------------------------------------


@mutant(
    "PAY-VALID-REFUSED-MESSAGE",
    "PAY-01.AC1",
    "POST /payment/check",
    200,
    "a valid payment is answered with a failure message",
)
def _(ex, m):
    if not _dict(ex):
        return False
    ex.body["message"] = "Payment was declined"
    return True


@mutant("PAY-CVV-UNCHECKED", "PAY-01.AC2", "POST /payment/check", 422, "the CVV is no longer validated")
def _(ex, m):
    errors = ex.body.get("errors") if _dict(ex) else None
    return bool(errors) and errors.pop("payment_details.cvv", None) is not None


# --- ORD-01 Checkout -----------------------------------------------------------


@mutant("ORDER-BAD-INVOICE-NUMBER", "ORD-01.AC1", "POST /invoices", 201, "invoice numbers lose their INV- prefix")
def _(ex, m):
    if not _dict(ex) or "invoice_number" not in ex.body:
        return False
    ex.body["invoice_number"] = ex.body["invoice_number"].removeprefix("INV-")
    return True


@mutant("ORDER-TOTAL-ROUNDING", "ORD-01.AC2", "POST /invoices", 201, "the invoice total is off by one cent")
def _(ex, m):
    if not _dict(ex) or "total" not in ex.body:
        return False
    ex.body["total"] = round(ex.body["total"] + 0.01, 2)
    return True


@mutant("ORDER-NOT-LISTED", "ORD-01.AC3", "GET /invoices", 200, "a placed order is missing from the customer's list")
def _(ex, m):
    if not _page(ex):
        return False
    ex.body["data"] = []
    return True


status_flip(
    "ORDER-OTHER-CUSTOMER-VISIBLE",
    "ORD-01.AC4",
    "GET /invoices/{invoiceId}",
    404,
    200,
    "another customer's invoice is returned",
    body={"id": "01MUTANTINVOICE000000000000", "invoice_number": "INV-MUTANT"},
)
status_flip(
    "ORDER-NO-AUTH-CHECK",
    "ORD-01.AC5",
    "POST /invoices",
    401,
    201,
    "an order is accepted without a logged-in customer",
    body={"id": "01MUTANTINVOICE000000000000"},
)
status_flip(
    "ORDER-ADDRESS-UNCHECKED",
    "ORD-01.AC6",
    "POST /invoices",
    422,
    201,
    "an order with an inconsistent billing address is accepted",
    body={"id": "01MUTANTINVOICE000000000000"},
)


# --- API-01 HTTP contract ------------------------------------------------------


@mutant("CONTENT-TYPE-HTML", "API-01.AC1", "GET /products", 200, "the product list is served as text/html")
def _(ex, m):
    ex.headers = {k: v for k, v in ex.headers.items() if k.lower() != "content-type"}
    ex.headers["Content-Type"] = "text/html; charset=UTF-8"
    return True


@mutant(
    "SCHEMA-PRICE-AS-STRING",
    "API-01.AC2",
    "GET /products/{productId}",
    200,
    "the price is serialised as a string instead of a number",
)
def _(ex, m):
    if not _dict(ex) or "price" not in ex.body:
        return False
    ex.body["price"] = str(ex.body["price"])
    return True


status_flip(
    "METHOD-NOT-ALLOWED-AS-404",
    "API-01.AC3",
    "DELETE /products",
    405,
    404,
    "an unsupported method answers 404 instead of 405",
    body={"message": "Not found"},
)


@mutant("SEARCH-SLOW", "API-01.AC5", "GET /products/search", 200, "search responds in 4 seconds")
def _(ex, m):
    ex.delay = 4.0
    return True
