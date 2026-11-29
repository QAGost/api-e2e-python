"""CAT-01 product catalogue browsing (read-only: the shared catalogue is never modified)."""

import pytest

from acceptance.support.contract import conforms, expect

verifies = pytest.mark.verifies


@verifies("CAT-01.AC1", "API-01.AC2")
def test_product_list_is_paginated_consistently(api):
    first = conforms(api.get("/products"), "GET /products", 200)

    assert first["current_page"] == 1
    assert 0 < len(first["data"]) <= first["per_page"]
    assert first["last_page"] == -(-first["total"] // first["per_page"])  # ceil

    seen = [p["id"] for p in first["data"]]
    for page in range(2, first["last_page"] + 1):
        body = expect(api.get("/products", params={"page": page}), 200)
        assert body["current_page"] == page
        assert body["total"] == first["total"]
        seen += [p["id"] for p in body["data"]]
    assert len(seen) == first["total"]
    assert len(set(seen)) == len(seen), "a product appeared on more than one page"


@verifies("CAT-01.AC7")
def test_page_beyond_the_last_is_empty(api):
    first = expect(api.get("/products"), 200)

    beyond = expect(api.get("/products", params={"page": first["last_page"] + 1}), 200)

    assert beyond["data"] == []
    assert (beyond["total"], beyond["last_page"]) == (first["total"], first["last_page"])


@verifies("CAT-01.AC2")
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_products_sort_by_price(api, direction):
    body = expect(api.get("/products", params={"sort": f"price,{direction}"}), 200)

    prices = [p["price"] for p in body["data"]]
    assert len(prices) > 1
    assert prices == sorted(prices, reverse=direction == "desc")


@verifies("CAT-01.AC3")
def test_products_filter_by_price_range(api):
    body = expect(api.get("/products", params={"between": "price,10,30"}), 200)

    assert body["data"], "expected products priced 10-30 in the catalogue"
    out_of_range = [(p["name"], p["price"]) for p in body["data"] if not 10 <= p["price"] <= 30]
    assert out_of_range == []


@verifies("CAT-01.AC4")
def test_products_filter_by_category(api):
    category_id = expect(api.get("/products"), 200)["data"][0]["category"]["id"]

    body = expect(api.get("/products", params={"by_category": category_id}), 200)

    assert body["data"]
    assert {p["category"]["id"] for p in body["data"]} == {category_id}


@verifies("CAT-01.AC5", "API-01.AC2")
def test_product_detail_matches_the_list_entry(api):
    listed = expect(api.get("/products"), 200)["data"][0]

    detail = conforms(api.get(f"/products/{listed['id']}"), "GET /products/{productId}", 200)

    for key in ("id", "name", "price", "in_stock"):
        assert detail[key] == listed[key], key


@verifies("CAT-01.AC5")
def test_unknown_product_is_not_found(api):
    body = conforms(api.get("/products/01NOSUCHPRODUCT000000000000"), "GET /products/{productId}", 404)

    assert body["message"]


@verifies("CAT-01.AC6")
@pytest.mark.parametrize("term", ["hammer", "PLIERS"])
def test_search_returns_only_products_matching_the_term(api, term):
    body = expect(api.get("/products/search", params={"q": term}), 200)

    names = [p["name"] for p in body["data"]]
    assert names, f"expected the catalogue to contain a {term}"
    assert [n for n in names if term.lower() not in n.lower()] == []


@verifies("CAT-01.AC9", "API-01.AC2")
@pytest.mark.parametrize("term", ["hammer", "PLIERS"])
def test_query_search_matches_get_search(api, term):
    via_get = expect(api.get("/products/search", params={"q": term}), 200)

    via_query = conforms(api.query("/products/search", json={"q": term}), "QUERY /products/search", 200)

    assert via_query["data"], f"expected the catalogue to contain a {term}"
    assert [p["id"] for p in via_query["data"]] == [p["id"] for p in via_get["data"]]
    assert via_query["total"] == via_get["total"]


@verifies("CAT-01.AC10")
@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded"])
def test_query_search_requires_a_json_body(api, content_type):
    response = api.query("/products/search", data="q=hammer", headers={"Content-Type": content_type})

    body = expect(response, 415)

    assert "application/json" in body["message"]


@verifies("CAT-01.AC8")
@pytest.mark.parametrize("term", ["<script>alert(1)</script>", "' OR '1'='1", "%", "_"])
def test_search_with_special_characters_is_handled(api, term):
    body = expect(api.get("/products/search", params={"q": term}), 200)

    assert body["data"] == []
