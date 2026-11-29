"""Thin HTTP client for the system under test.

Black-box by design: it knows only the base URL and HTTP. It does not follow
redirects (the API redirects instead of answering 422 when a client forgets
`Accept: application/json`; following it would hide the real response), and
it keeps the last exchanges so a failing test can show what was on the wire.
"""

from __future__ import annotations

from collections import deque

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class ApiClient:
    def __init__(self, base_url: str, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.exchanges: deque[requests.Response] = deque(maxlen=10)
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json", "User-Agent": "api-e2e-python acceptance suite"})
        # Retry transient gateway errors on idempotent methods only; never retry a POST.
        retry = Retry(
            total=2,
            backoff_factor=1,
            status_forcelist=[502, 503, 504],
            allowed_methods={"GET", "PUT", "DELETE", "HEAD", "OPTIONS"},
            raise_on_status=False,
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.session.mount("http://", HTTPAdapter(max_retries=retry))

    def request(self, method: str, path: str, *, token: str | None = None, **kwargs) -> requests.Response:
        headers = dict(kwargs.pop("headers", None) or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        response = self.session.request(
            method, self.base_url + path, headers=headers, timeout=self.timeout, allow_redirects=False, **kwargs
        )
        self.exchanges.append(response)
        return response

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, **kw):
        return self.request("POST", path, **kw)

    def put(self, path, **kw):
        return self.request("PUT", path, **kw)

    def patch(self, path, **kw):
        return self.request("PATCH", path, **kw)

    def delete(self, path, **kw):
        return self.request("DELETE", path, **kw)

    def query(self, path, **kw):
        """HTTP QUERY: a safe, idempotent request that carries its criteria in the body."""
        return self.request("QUERY", path, **kw)

    def describe_exchanges(self) -> str:
        """Human-readable dump of the recent requests, for failure reports."""
        blocks = []
        for r in self.exchanges:
            req = r.request
            body = req.body.decode("utf-8", "replace") if isinstance(req.body, bytes) else (req.body or "")
            auth = req.headers.get("Authorization")
            blocks.append(
                f"> {req.method} {req.url}\n"
                + (f"> Authorization: {auth[:16]}…\n" if auth else "")
                + (f"> {body[:1000]}\n" if body else "")
                + f"< {r.status_code} {r.reason} ({r.elapsed.total_seconds():.2f}s)"
                + f" Content-Type: {r.headers.get('Content-Type')}\n"
                + (f"< {r.text[:1500]}\n" if r.text else "")
            )
        return "\n".join(blocks) or "(no requests)"
