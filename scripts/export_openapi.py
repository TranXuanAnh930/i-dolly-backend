"""Writes openapi.json, the API schema the frontend generates its types from.

Run it after changing a route or a schema (`make openapi`) and commit the file;
tests/unit/test_openapi.py fails while it is out of date.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPENAPI_PATH = ROOT / "openapi.json"


def render(schema: dict) -> str:
    return json.dumps(schema, indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    from main import app

    OPENAPI_PATH.write_text(render(app.openapi()), encoding="utf-8")
    print(f"Wrote {OPENAPI_PATH.name}")
