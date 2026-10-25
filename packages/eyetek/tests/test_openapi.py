"""The committed API contract (api/openapi.json) must match the code."""

import json
from pathlib import Path

from eyetek.api.app import create_app


SPEC = Path(__file__).resolve().parents[3] / "api" / "openapi.json"


def test_committed_openapi_spec_is_current():
    current = create_app(None, webui_dir="").openapi()
    committed = json.loads(SPEC.read_text())
    assert committed == current, (
        "api/openapi.json is out of date: run `just codegen` and commit "
        "the result"
    )
