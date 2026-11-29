"""PAY-01 payment validation and ORD-01 checkout."""

import re

import pytest

from acceptance.support import toolshop
from acceptance.support.contract import conforms, expect, validate_named

verifies = pytest.mark.verifies

VALID_CARD = {
    "credit_card_number": "0000-0000-0000-0000",
    "expiration_date": "12/2099",
    "cvv": "123",
    "card_holder_name": "Acceptance Tester",
}


# --- PAY-01 Payment validation ---------------------------------------------

@verifies("PAY-01.AC1")
def test_valid_credit_card_is_accepted(api):
    body = conforms(api.post("/payment/check", json={"payment_method": "credit-card", "payment_details": VALID_CARD}),
                    "POST /payment/check", 200)

    assert "success" in body["message"].lower()


@verifies("PAY-01.AC2")
def test_invalid_credit_card_details_are_refused_per_field(api):
    details = {**VALID_CARD, "credit_card_number": "1234", "cvv": "1", "expiration_date": "01/2000"}

    body = expect(api.post("/payment/check", json={"payment_method": "credit-card", "payment_details": details}), 422)

    assert {f"payment_details.{f}" for f in ("credit_card_number", "cvv", "expiration_date")} <= set(body["errors"])


@verifies("PAY-01.AC3")
@pytest.mark.xfail(strict=True, reason="DEFECT: the deployed API accepts an unsupported payment_method "
                                       "(observed 2026-11-29); spec restricts it to an enum")
def test_unsupported_payment_method_is_refused(api):
    expect(api.post("/payment/check", json={"payment_method": "bitcoin", "payment_details": {}}), 422)


# --- ORD-01 Checkout ---------------------------------------------------------

@pytest.fixture
def filled_cart(api, cart, products):
    """A cart with 2 x the cheapest and 1 x the next product. Returns (cart_id, expected_total)."""
    toolshop.add_to_cart(api, cart, products[0]["id"], 2)
    toolshop.add_to_cart(api, cart, products[1]["id"], 1)
    expected = round(2 * products[0]["price"] + products[1]["price"], 2)
    return cart, expected


@pytest.fixture
def placed_order(api, customer, filled_cart):
    cart_id, expected_total = filled_cart
    response = api.post("/invoices", token=customer.token,
                        json=toolshop.order_request(cart_id, toolshop.billing_address(api)))
    return response, expected_total


@verifies("ORD-01.AC1")
def test_customer_can_place_an_order(placed_order, customer):
    response, _ = placed_order

    invoice = expect(response, 201)

    assert invoice["id"]
    assert invoice["user_id"] == customer.id
    assert re.fullmatch(r"INV-\d+", invoice["invoice_number"]), invoice["invoice_number"]


@verifies("ORD-01.AC2")
def test_order_total_is_the_sum_of_the_cart_lines(placed_order):
    response, expected_total = placed_order

    invoice = expect(response, 201)

    assert invoice["subtotal"] == pytest.approx(expected_total)
    assert invoice["total"] == pytest.approx(expected_total)


@verifies("ORD-01.AC3")
def test_placed_order_is_listed_and_retrievable(api, customer, placed_order):
    invoice = expect(placed_order[0], 201)

    listed = expect(api.get("/invoices", token=customer.token), 200)
    assert invoice["id"] in {i["id"] for i in listed["data"]}

    fetched = expect(api.get(f"/invoices/{invoice['id']}", token=customer.token), 200)
    assert (fetched["invoice_number"], fetched["total"]) == (invoice["invoice_number"], invoice["total"])


@verifies("ORD-01.AC4")
def test_other_customer_cannot_see_the_order(api, placed_order, other_customer):
    invoice = expect(placed_order[0], 201)

    body = expect(api.get(f"/invoices/{invoice['id']}", token=other_customer.token), 404)

    assert invoice["invoice_number"] not in str(body)
    listed = expect(api.get("/invoices", token=other_customer.token), 200)
    assert invoice["id"] not in {i["id"] for i in listed["data"]}


@verifies("ORD-01.AC5")
def test_order_without_login_is_refused(api, filled_cart):
    cart_id, _ = filled_cart

    expect(api.post("/invoices", json=toolshop.order_request(cart_id, toolshop.billing_address(api))), 401)


@verifies("ORD-01.AC6")
def test_order_with_mismatched_city_and_country_is_refused(api, customer, filled_cart):
    cart_id, _ = filled_cart
    address = {**toolshop.billing_address(api), "billing_city": "Berlin"}

    body = expect(api.post("/invoices", token=customer.token, json=toolshop.order_request(cart_id, address)), 422)

    assert "billing_country" in body
    assert expect(api.get("/invoices", token=customer.token), 200)["data"] == []


@verifies("API-01.AC2")
@pytest.mark.xfail(strict=True, reason="DEFECT (contract drift): invoices return null for additional_discount_percentage, "
                                       "status_message and line discount fields, which the spec declares as "
                                       "non-nullable number/string (observed 2026-11-29)")
def test_invoice_matches_the_documented_schema(api, customer, placed_order):
    invoice = expect(placed_order[0], 201)

    validate_named(invoice, "InvoiceResponse")
    conforms(api.get(f"/invoices/{invoice['id']}", token=customer.token), "GET /invoices/{invoiceId}", 200)
