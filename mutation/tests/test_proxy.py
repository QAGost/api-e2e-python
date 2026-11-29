"""Offline tests for the mutation proxy, against a local stub upstream."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest
import requests

from mutation import __main__ as runner  # noqa: F401  (registers mutants_external.py, if present)
from mutation.mutants import CATALOGUE, Mutant
from mutation.proxy import TEST_HEADER, MutatingProxy


class Upstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen_headers: ClassVar[dict] = {}

    def log_message(self, *a):
        pass

    seen_method = None

    def do_GET(self):
        Upstream.seen_headers = dict(self.headers)
        Upstream.seen_method = self.command
        if self.headers.get("Content-Length"):
            self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.startswith("/products/missing"):
            status, body = 404, {"message": "Requested item not found"}
        elif self.path.startswith("/products/search"):
            status, body = 200, {"data": [{"id": "1", "name": "Hammer", "price": 9.5}]}
        else:
            status, body = 200, {"id": "1", "name": "Hammer", "price": 9.5}
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_QUERY = do_GET


@pytest.fixture
def proxy():
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    p = MutatingProxy(f"http://127.0.0.1:{upstream.server_address[1]}").start()
    yield p
    p.stop()
    upstream.shutdown()


def by_id(mutant_id: str) -> Mutant:
    return next(m for m in CATALOGUE if m.id == mutant_id)


def test_without_a_mutant_the_proxy_is_transparent(proxy):
    r = requests.get(proxy.url + "/products/01ABC", headers={TEST_HEADER: "acceptance/test_x.py::test_y%5B1%5D"})

    assert r.status_code == 200
    assert r.headers["Content-Type"] == "application/json"
    assert r.json() == {"id": "1", "name": "Hammer", "price": 9.5}
    assert TEST_HEADER not in Upstream.seen_headers
    assert proxy.state.observed["acceptance/test_x.py::test_y[1]"] == {("GET /products/{productId}", 200)}


def test_query_method_is_forwarded(proxy):
    r = requests.request("QUERY", proxy.url + "/products/search", json={"q": "hammer"}, headers={TEST_HEADER: "t"})

    assert r.status_code == 200
    assert Upstream.seen_method == "QUERY"
    assert proxy.state.observed["t"] == {("QUERY /products/search", 200)}


def test_literal_paths_win_over_parameters(proxy):
    requests.get(proxy.url + "/products/search?q=hammer", headers={TEST_HEADER: "t"})

    assert proxy.state.observed["t"] == {("GET /products/search", 200)}


def test_body_mutant_changes_only_matching_responses(proxy):
    proxy.activate(by_id("SCHEMA-PRICE-AS-STRING"))

    detail = requests.get(proxy.url + "/products/01ABC").json()
    search = requests.get(proxy.url + "/products/search?q=hammer").json()

    assert detail["price"] == "9.5"
    assert search["data"][0]["price"] == 9.5
    assert proxy.state.applied == 1


def test_status_mutant_rewrites_status_and_body(proxy):
    proxy.activate(by_id("DETAIL-UNKNOWN-FOUND"))

    r = requests.get(proxy.url + "/products/missing")

    assert r.status_code == 200
    assert r.json()["name"] == "Injected Widget"


def test_activate_resets_the_applied_count(proxy):
    proxy.activate(by_id("SCHEMA-PRICE-AS-STRING"))
    requests.get(proxy.url + "/products/01ABC")

    proxy.activate(None)
    requests.get(proxy.url + "/products/01ABC")

    assert proxy.state.applied == 0


def test_catalogue_ids_are_unique_and_target_real_criteria():
    from pathlib import Path

    from traceability.model import load

    _, requirements = load(Path(__file__).resolve().parents[2] / "specs" / "acceptance_criteria.yaml")
    criteria = {c.id for r in requirements for c in r.criteria}
    ids = [m.id for m in CATALOGUE]

    assert len(ids) == len(set(ids))
    assert {m.criterion for m in CATALOGUE} <= criteria


@pytest.mark.parametrize(
    "method, path, operation",
    [
        ("POST", "/carts/01AB", "POST /carts/{id}"),
        ("GET", "/carts/01AB", "GET /carts/{cartId}"),
        ("GET", "/products/search", "GET /products/search"),
        ("QUERY", "/products/search", "QUERY /products/search"),
        ("DELETE", "/products", "DELETE /products"),  # unsupported method still maps to the template
    ],
)
def test_requests_map_to_the_operation_defined_for_their_method(proxy, method, path, operation):
    assert proxy.operation_of(method, path) == operation
