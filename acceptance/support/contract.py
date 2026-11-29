"""Response-contract checks against the pinned OpenAPI description.

`expect(response, status)` is the assertion every test uses for the response
under test: it checks the status code, that a body is JSON with a JSON content
type, and returns the parsed body. `conforms(response, "GET /products")`
additionally validates the body against the schema the spec documents for
that operation and status.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

import requests
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

SPEC_PATH = Path(__file__).resolve().parents[2] / "specs" / "openapi.json"


@cache
def _spec() -> dict:
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


@cache
def _registry() -> Registry:
    # Register the whole spec so "#/components/..." refs resolve inside it.
    return Registry().with_resource("urn:openapi", Resource.from_contents(_spec(), default_specification=DRAFT202012))


def _resolve_response(resp_def: dict) -> dict:
    if "$ref" in resp_def:
        name = resp_def["$ref"].rsplit("/", 1)[-1]
        return _spec()["components"]["responses"][name]
    return resp_def


def schema_for(operation: str, status: int) -> dict | None:
    """The JSON schema the spec documents for `operation` ("GET /products") and status."""
    method, path = operation.split(" ", 1)
    try:
        responses = _spec()["paths"][path][method.lower()]["responses"]
    except KeyError:
        raise AssertionError(f"operation {operation!r} is not in the OpenAPI description") from None
    if str(status) not in responses:
        raise AssertionError(
            f"{operation} returned {status}, which the OpenAPI description does not document "
            f"(documented: {', '.join(responses)})"
        )
    content = _resolve_response(responses[str(status)]).get("content", {})
    return content.get("application/json", {}).get("schema")


def _rewrite_refs(node):
    """Point local refs at the registered spec resource."""
    if isinstance(node, dict):
        return {
            k: ("urn:openapi" + v if k == "$ref" and v.startswith("#") else _rewrite_refs(v)) for k, v in node.items()
        }
    if isinstance(node, list):
        return [_rewrite_refs(v) for v in node]
    return node


def validate(body, schema: dict, label: str) -> None:
    validator = Draft202012Validator(_rewrite_refs(schema), registry=_registry())
    errors = sorted(validator.iter_errors(body), key=lambda e: list(e.absolute_path))
    if errors:
        lines = [f"  at /{'/'.join(map(str, e.absolute_path))}: {e.message[:200]}" for e in errors[:10]]
        raise AssertionError(f"response does not match the {label} schema:\n" + "\n".join(lines))


def validate_named(body, schema_name: str) -> None:
    """Validate against a named component schema, e.g. "InvoiceResponse"."""
    validate(body, {"$ref": f"#/components/schemas/{schema_name}"}, schema_name)


def expect(response: requests.Response, status: int):
    """Assert the status code and JSON-ness of a response; return the parsed body (None for no body)."""
    assert response.status_code == status, (
        f"expected {status} from {response.request.method} {response.request.path_url}, "
        f"got {response.status_code}: {response.text[:500]}"
    )
    if not response.content:
        return None
    content_type = response.headers.get("Content-Type", "")
    assert content_type.startswith("application/json"), f"expected a JSON content type, got {content_type!r}"
    return response.json()


def conforms(response: requests.Response, operation: str, status: int):
    """expect() plus schema validation against the spec for this operation and status. Returns the body."""
    body = expect(response, status)
    schema = schema_for(operation, status)
    if schema is not None:
        validate(body, schema, f"{operation} {status}")
    return body
