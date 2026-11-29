"""CART-01 shopping cart. Every test works in its own fresh cart."""

import pytest

from acceptance.support import toolshop
from acceptance.support.contract import conforms, expect

verifies = pytest.mark.verifies


@verifies("CART-01.AC1", "API-01.AC2")
def test_new_cart_is_created_empty(api):
    body = conforms(api.post("/carts"), "POST /carts", 201)

    cart = conforms(api.get(f"/carts/{body['id']}"), "GET /carts/{cartId}", 200)
    assert cart["id"] == body["id"]
    assert not cart.get("cart_items")


@verifies("CART-01.AC2")
def test_adding_a_product_creates_a_line(api, cart, products):
    product = products[0]

    expect(api.post(f"/carts/{cart}", json={"product_id": product["id"], "quantity": 2}), 200)

    assert toolshop.cart_lines(api, cart) == {product["id"]: 2}


@verifies("CART-01.AC3")
def test_adding_the_same_product_again_combines_quantities(api, cart, products):
    product_id = products[0]["id"]
    toolshop.add_to_cart(api, cart, product_id, 1)

    expect(api.post(f"/carts/{cart}", json={"product_id": product_id, "quantity": 2}), 200)

    assert toolshop.cart_lines(api, cart) == {product_id: 3}


@verifies("CART-01.AC4")
def test_updating_quantity_is_applied_and_idempotent(api, cart, products):
    product_id = products[0]["id"]
    toolshop.add_to_cart(api, cart, product_id, 1)
    update = {"product_id": product_id, "quantity": 4}

    expect(api.put(f"/carts/{cart}/product/quantity", json=update), 200)
    assert toolshop.cart_lines(api, cart) == {product_id: 4}

    expect(api.put(f"/carts/{cart}/product/quantity", json=update), 200)
    assert toolshop.cart_lines(api, cart) == {product_id: 4}


@verifies("CART-01.AC5")
def test_removing_a_product_removes_only_its_line_and_is_idempotent(api, cart, products):
    keep, remove = products[0]["id"], products[1]["id"]
    toolshop.add_to_cart(api, cart, keep, 1)
    toolshop.add_to_cart(api, cart, remove, 1)

    expect(api.delete(f"/carts/{cart}/product/{remove}"), 204)
    assert toolshop.cart_lines(api, cart) == {keep: 1}

    expect(api.delete(f"/carts/{cart}/product/{remove}"), 204)
    assert toolshop.cart_lines(api, cart) == {keep: 1}


@verifies("CART-01.AC6")
@pytest.mark.parametrize("quantity", [0, -1])
def test_quantity_below_one_is_refused(api, cart, products, quantity):
    product_id = products[0]["id"]
    toolshop.add_to_cart(api, cart, product_id, 1)

    body = expect(api.post(f"/carts/{cart}", json={"product_id": product_id, "quantity": quantity}), 422)

    assert "quantity" in body["errors"]
    assert toolshop.cart_lines(api, cart) == {product_id: 1}


@verifies("CART-01.AC6")
def test_unknown_product_is_refused(api, cart):
    body = expect(api.post(f"/carts/{cart}", json={"product_id": "01NOSUCHPRODUCT000000000000", "quantity": 1}),
                  422)

    assert "product_id" in body["errors"]
    assert toolshop.cart_lines(api, cart) == {}


@verifies("CART-01.AC7")
def test_unknown_cart_is_not_found(api):
    conforms(api.get("/carts/01NOSUCHCART00000000000000"), "GET /carts/{cartId}", 404)


@verifies("CART-01.AC8")
def test_deleted_cart_is_gone(api, cart):
    expect(api.delete(f"/carts/{cart}"), 204)

    expect(api.get(f"/carts/{cart}"), 404)
    expect(api.delete(f"/carts/{cart}"), 404)
