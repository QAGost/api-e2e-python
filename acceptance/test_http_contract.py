"""API-01 cross-cutting HTTP contract.

Schema conformance (AC2) is asserted inside the feature tests through
contract.conforms(); this module covers what is not tied to one feature.
"""

import os
import time

import pytest

from acceptance.support.contract import expect

verifies = pytest.mark.verifies

MAX_SECONDS = float(os.environ.get("TOOLSHOP_MAX_RESPONSE_SECONDS", "3"))

UNSUPPORTED_METHODS = [("DELETE", "/products"), ("PATCH", "/carts"), ("PUT", "/payment/check")]


@verifies("API-01.AC1")
@pytest.mark.parametrize(
    "method, path, status",
    [
        ("GET", "/products", 200),
        ("GET", "/products/01NOSUCHPRODUCT000000000000", 404),
        ("GET", "/users/me", 401),
        ("POST", "/users/register", 422),
        ("DELETE", "/products", 405),
    ],
)
def test_responses_are_json(api, method, path, status):
    body = expect(api.request(method, path, json={} if method == "POST" else None), status)

    assert body is not None


@verifies("API-01.AC3")
@pytest.mark.parametrize("method, path", UNSUPPORTED_METHODS)
def test_unsupported_method_is_refused_with_405(api, method, path):
    expect(api.request(method, path), 405)


@verifies("API-01.AC4")
@pytest.mark.xfail(strict=True, reason="DEFECT: 405 responses carry no Allow header (observed 2026-11-29)")
@pytest.mark.parametrize("method, path", UNSUPPORTED_METHODS)
def test_405_names_the_allowed_methods(api, method, path):
    response = api.request(method, path)

    assert response.status_code == 405
    assert response.headers.get("Allow"), "405 without an Allow header"


@verifies("API-01.AC5")
@pytest.mark.parametrize(
    "path, params",
    [
        ("/products", None),
        ("/products/search", {"q": "hammer"}),
        ("/products/{first}", None),
    ],
    ids=["list", "search", "detail"],
)
def test_catalogue_reads_respond_within_threshold(api, products, path, params):
    path = path.format(first=products[0]["id"])
    api.get(path, params=params)  # warm-up: measure steady state, not a cold cache

    started = time.perf_counter()
    expect(api.get(path, params=params), 200)
    elapsed = time.perf_counter() - started

    assert elapsed <= MAX_SECONDS, f"{path} took {elapsed:.2f}s (threshold {MAX_SECONDS}s)"
