"""The committed openapi.json is what the frontend's types are generated from, so it has to match the
app, and describe every response completely."""
import pytest

from main import app
from scripts.export_openapi import OPENAPI_PATH, render

SCHEMA = app.openapi()
SCHEMAS = SCHEMA["components"]["schemas"]
ROUTES = [(method.upper(), path, operation) for path, methods in SCHEMA["paths"].items()
          for method, operation in methods.items()]


def _refs(node, found):
    """Names of the component schemas reachable from node."""
    if isinstance(node, dict):
        name = node.get("$ref", "").rsplit("/", 1)[-1]
        if name and name not in found:
            found.add(name)
            _refs(SCHEMAS[name], found)
        for value in node.values():
            _refs(value, found)
    elif isinstance(node, list):
        for value in node:
            _refs(value, found)
    return found


def _success_schema(operation):
    responses = [r for status, r in operation["responses"].items() if status.startswith("2")]
    return responses[0].get("content", {}).get("application/json", {}).get("schema")


def test_committed_schema_matches_the_app():
    # Not a plain ==: the file is thousands of lines, and pytest would try to diff them.
    current = OPENAPI_PATH.read_text(encoding="utf-8") == render(SCHEMA)
    assert current, "openapi.json is out of date: run `make openapi` and commit it, then update the frontend's types"


@pytest.mark.parametrize("method, path, operation", ROUTES, ids=[f"{m} {p}" for m, p, _ in ROUTES])
def test_every_route_declares_its_response(method, path, operation):
    assert _success_schema(operation), f"{method} {path} has no response_model, so the frontend gets it as `unknown`"


def test_every_response_field_is_required():
    # A default in a response model means "always sent", not "may be missing" (ApiModel).
    names = set()
    for _, _, operation in ROUTES:
        _refs(_success_schema(operation), names)
    optional = {name: missing for name in sorted(names)
                if (missing := set(SCHEMAS[name].get("properties", {})) - set(SCHEMAS[name].get("required", [])))}
    assert not optional


def test_a_request_field_with_a_default_stays_optional():
    assert "gateway" not in SCHEMAS["PaymentCreate"]["required"]
