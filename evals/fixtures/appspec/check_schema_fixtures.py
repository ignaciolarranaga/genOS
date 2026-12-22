#!/usr/bin/env python3
"""Validate AppSpec v0 fixtures against the JSON Schema (GO-002).

Development tool only; NOT a runtime component. It needs the third-party
`jsonschema` package (tested with 4.23.0), which is intentionally not a
repository dependency. Install it in a throwaway virtual environment:

    python3 -m venv /tmp/genos-venv && /tmp/genos-venv/bin/pip install 'jsonschema==4.23.0'
    /tmp/genos-venv/bin/python -I -B evals/fixtures/appspec/check_schema_fixtures.py

Checks, driven by evals/fixtures/appspec/v0/expectations.json:
- every `valid` fixture and the example in docs/APP_SPEC.md pass the schema;
- every `schema` fixture fails, and one of its errors is at the expected
  instancePath with the expected keyword (so it fails for the intended reason);
- every `semantic` and `limits` fixture PASSES the schema: those rules are the
  trusted parser's/compiler's job (GO-010/GO-011), and the schema must not be
  relied on for them;
- every fixture file on disk is listed in expectations.json and vice versa.
"""

from __future__ import annotations

import json
import pathlib
import re
import sys

try:
    from jsonschema import Draft202012Validator
except ImportError:  # pragma: no cover - environment guard
    print("jsonschema is not installed; see the module docstring", file=sys.stderr)
    sys.exit(2)

REPO = pathlib.Path(__file__).resolve().parents[3]
FIXTURES = REPO / "evals" / "fixtures" / "appspec" / "v0"
SCHEMA = REPO / "schemas" / "appspec-v0.schema.json"
DOC = REPO / "docs" / "APP_SPEC.md"


def pointer(path) -> str:
    return "".join(f"/{part}" for part in path)


def flatten(errors):
    """Yield errors including nested oneOf/anyOf branch errors."""
    for error in errors:
        yield error
        if error.context:
            yield from flatten(error.context)


def doc_example() -> dict:
    match = re.search(r"```json\n(.*?)\n```", DOC.read_text(encoding="utf-8"), re.S)
    if not match:
        raise SystemExit("docs/APP_SPEC.md has no ```json example")
    return json.loads(match.group(1))


def main() -> int:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    manifest = json.loads((FIXTURES / "expectations.json").read_text(encoding="utf-8"))
    failures: list[str] = []

    listed = {entry["fixture"] for entry in manifest["fixtures"]}
    on_disk = {str(p.relative_to(FIXTURES)) for p in FIXTURES.rglob("*.json") if p.name != "expectations.json"}
    for missing in sorted(on_disk - listed):
        failures.append(f"{missing}: fixture not listed in expectations.json")
    for missing in sorted(listed - on_disk):
        failures.append(f"{missing}: listed in expectations.json but missing on disk")

    if list(validator.iter_errors(doc_example())):
        failures.append("docs/APP_SPEC.md example: does not validate against the schema")

    counts = {"valid": 0, "schema": 0, "semantic": 0, "limits": 0}
    for entry in manifest["fixtures"]:
        name, layer = entry["fixture"], entry["layer"]
        path = FIXTURES / name
        if not path.exists():
            continue
        counts[layer] += 1
        errors = list(validator.iter_errors(json.loads(path.read_text(encoding="utf-8"))))
        if layer in {"valid", "semantic", "limits"}:
            if errors:
                detail = "; ".join(f"{pointer(e.absolute_path)} {e.validator}" for e in errors[:3])
                failures.append(f"{name}: expected schema-valid ({layer} layer) but got: {detail}")
        elif layer == "schema":
            if not errors:
                failures.append(f"{name}: expected schema rejection but it validated")
                continue
            wanted = (entry["instancePath"], entry["keyword"])
            found = {(pointer(e.absolute_path), e.validator) for e in flatten(errors)}
            if wanted not in found:
                failures.append(f"{name}: no error at {wanted}; got {sorted(found)[:5]}")
        else:
            failures.append(f"{name}: unknown layer {layer!r}")

    for failure in failures:
        print(failure, file=sys.stderr)
    if failures:
        return 1
    print(
        "OK: doc example + {valid} valid pass; {schema} schema-invalid fail for the intended reason; "
        "{semantic} semantic and {limits} limits fixtures are schema-valid (rejected later by parser/compiler)".format(**counts)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
