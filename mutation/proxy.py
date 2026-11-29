"""A local reverse proxy that can corrupt responses on their way back to the tests."""

from __future__ import annotations

import json
import re
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import requests

# Sent by the acceptance suite (acceptance/conftest.py) so the proxy knows which
# test made each request. Stripped before forwarding.
TEST_HEADER = "X-Acceptance-Test"

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}

SPEC = Path(__file__).resolve().parents[1] / "specs" / "openapi.json"


def _operation_matcher():
    """Map a concrete request to its OpenAPI operation, e.g. ("POST", "/carts/01AB") -> "POST /carts/{id}".

    Templates defining the request's method are tried first (the spec spells one URL
    differently per method: GET /carts/{cartId} but POST /carts/{id}); literal
    segments win over parameters (/products/search before /products/{productId}).
    """
    paths = json.loads(SPEC.read_text(encoding="utf-8"))["paths"]
    compiled = [
        (re.compile("^" + re.sub(r"\{[^/]+\}", "[^/]+", t) + "$"), t, {m.upper() for m in ops})
        for t, ops in sorted(paths.items(), key=lambda kv: (kv[0].count("{"), kv[0]))
    ]

    def match(method: str, path: str) -> str:
        candidates = [t for rx, t, _ in compiled if rx.match(path)]
        with_method = [t for rx, t, methods in compiled if method in methods and rx.match(path)]
        found = (with_method or candidates or [path])[0]
        return f"{method} {found}"

    return match


@dataclass
class Exchange:
    """A response on its way back to the test. Mutants edit it in place."""

    method: str
    path: str
    query: dict[str, str]
    operation: str
    status: int
    headers: dict[str, str]
    body: object  # parsed JSON, or None when the body is empty or not JSON
    delay: float = 0.0


@dataclass
class ProxyState:
    mutant: object = None  # the active Mutant, or None for a transparent pass-through
    applied: int = 0  # how many responses the active mutant actually changed
    memory: dict = field(default_factory=dict)  # scratch space for stateful mutants
    observed: dict = field(default_factory=lambda: defaultdict(set))  # test nodeid -> {(operation, status)}
    samples: dict = field(default_factory=dict)  # (operation, status) -> (headers, first body seen)


class MutatingProxy:
    def __init__(self, upstream: str, host: str = "127.0.0.1", port: int = 0):
        self.upstream = upstream.rstrip("/")
        self.state = ProxyState()
        self.lock = threading.Lock()
        self.session = requests.Session()
        self.operation_of = _operation_matcher()
        handler = type("Handler", (_Handler,), {"proxy": self})
        self.server = ThreadingHTTPServer((host, port), handler)
        self.url = f"http://{host}:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> MutatingProxy:
        self.thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def activate(self, mutant) -> None:
        with self.lock:
            self.state.mutant = mutant
            self.state.applied = 0
            self.state.memory = {}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    proxy: MutatingProxy

    def log_message(self, *args):  # keep the console quiet
        pass

    def _forward(self):
        proxy = self.proxy
        length = int(self.headers.get("Content-Length") or 0)
        data = self.rfile.read(length) if length else None
        test_id = unquote(self.headers.get(TEST_HEADER, ""))
        skip = HOP_BY_HOP | {"host", "content-length", "accept-encoding", TEST_HEADER.lower()}
        headers = {k: v for k, v in self.headers.items() if k.lower() not in skip}

        try:
            upstream = proxy.session.request(
                self.command, proxy.upstream + self.path, headers=headers, data=data, allow_redirects=False, timeout=60
            )
        except requests.RequestException as e:
            self._send(502, {"Content-Type": "text/plain"}, f"proxy: upstream failed: {e}".encode())
            return

        parts = urlsplit(self.path)
        try:
            body = upstream.json() if upstream.content else None
        except ValueError:
            body = None
        ex = Exchange(
            method=self.command,
            path=parts.path,
            query={k: v[-1] for k, v in parse_qs(parts.query).items()},
            operation=proxy.operation_of(self.command, parts.path),
            status=upstream.status_code,
            headers={
                k: v
                for k, v in upstream.headers.items()
                if k.lower() not in HOP_BY_HOP | {"content-encoding", "content-length"}
            },
            body=body,
        )
        with proxy.lock:
            if test_id:
                proxy.state.observed[test_id].add((ex.operation, ex.status))
            if proxy.state.mutant is None:
                proxy.state.samples.setdefault((ex.operation, ex.status), (dict(ex.headers), body))

        payload = upstream.content
        mutant = proxy.state.mutant
        if mutant is not None and mutant.matches(ex):
            with proxy.lock:
                changed = mutant.mutate(ex, proxy.state.memory)
                if changed:
                    proxy.state.applied += 1
            if changed:
                payload = json.dumps(ex.body).encode() if ex.body is not None else b""
                if ex.body is None:
                    ex.headers.pop("Content-Type", None)
        if ex.delay:
            time.sleep(ex.delay)
        self._send(ex.status, ex.headers, payload)

    def _send(self, status: int, headers: dict, payload: bytes):
        self.send_response_only(status)
        for k, v in headers.items():
            if k.lower() not in {"date", "server"}:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if payload and self.command != "HEAD":
            self.wfile.write(payload)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = do_QUERY = _forward
