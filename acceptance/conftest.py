"""Fixtures for running the acceptance suite against a deployed Toolshop API."""

from __future__ import annotations

import os
from urllib.parse import quote

import pytest
import requests

from acceptance.support import toolshop
from acceptance.support.client import ApiClient

DEFAULT_BASE_URL = "https://api.practicesoftwaretesting.com"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--base-url",
        default=os.environ.get("TOOLSHOP_BASE_URL", DEFAULT_BASE_URL),
        help="base URL of the deployed API (env TOOLSHOP_BASE_URL)",
    )


def pytest_sessionstart(session: pytest.Session) -> None:
    trace = session.config.pluginmanager.get_plugin("traceability")
    if trace is not None:
        trace.meta["target"] = session.config.getoption("--base-url")


@pytest.fixture(scope="session")
def base_url(pytestconfig) -> str:
    return pytestconfig.getoption("--base-url").rstrip("/")


@pytest.fixture(scope="session")
def api(base_url) -> ApiClient:
    client = ApiClient(base_url)
    try:
        client.get("/products")
    except requests.RequestException as e:
        pytest.exit(f"target {base_url} is unreachable: {e}", returncode=3)
    return client


@pytest.fixture(autouse=True)
def _per_test_client_state(request):
    if "api" in request.fixturenames:
        client = request.getfixturevalue("api")
        # Only the requests made by this test appear in its failure report.
        client.exchanges.clear()
        # Tag requests with the test that made them: correlates server logs with tests,
        # and lets the mutation proxy (mutation/) pick the tests each mutant needs.
        client.session.headers["X-Acceptance-Test"] = quote(request.node.nodeid, safe="/:[]")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.failed and "api" in getattr(item, "funcargs", {}):
        report.sections.append(("HTTP exchanges", item.funcargs["api"].describe_exchanges()))
    return report


@pytest.fixture
def customer(api) -> toolshop.Customer:
    """A freshly registered, logged-in customer (isolated from every other test)."""
    return toolshop.new_customer(api)


@pytest.fixture
def other_customer(api) -> toolshop.Customer:
    return toolshop.new_customer(api)


@pytest.fixture(scope="session")
def products(api) -> list[dict]:
    """Two in-stock catalogue products, read through the API."""
    return toolshop.in_stock_products(api, 2)


@pytest.fixture
def cart(api) -> str:
    return toolshop.new_cart(api)
