"""Structural validation of the AppSpec fixture manifests (GO-002).

Standard library only, so it can be unit-tested without `jsonschema`. These
checks run *before* any fixture is evaluated. A malformed, incomplete or
ambiguous manifest is a failure, so the fixture checker cannot report success
on a manifest that asserts nothing.

- `check_manifest(expectations.json)`: exact keys per layer, unique fixture
  paths in the directory that matches the layer, non-empty reasons, typed
  expectation fields, and at least one fixture per layer.
- `check_behavior_manifest(behavior.json, manifest, load_spec)`: exact keys,
  unique scenario IDs, fixtures restricted to listed `valid` fixtures, known
  actions, state and entity references that exist in the fixture, expected
  state values of the declared state type (no bool/int coercion), non-empty
  assertions, rejection indexes within the dispatch, and coverage (every
  guarded valid fixture has a scenario, and at least one scenario expects a
  rejection).
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Callable

SCHEMA_PATH = "schemas/appspec-v0.schema.json"
LAYER_DIRS = {
    "valid": "valid",
    "schema": "invalid-schema",
    "semantic": "invalid-semantic",
    "limits": "invalid-limits",
}
# layer -> (required keys, optional keys)
LAYER_KEYS = {
    "valid": ({"fixture", "layer", "reason"}, set()),
    "schema": ({"fixture", "layer", "reason", "instancePath", "keyword"}, set()),
    "semantic": ({"fixture", "layer", "reason", "code", "path"}, set()),
    "limits": ({"fixture", "layer", "reason", "code"}, {"path"}),
}
FIXTURE_RE = re.compile(r"^(valid|invalid-schema|invalid-semantic|invalid-limits)/[a-z0-9]+(-[a-z0-9]+)*\.json$")
POINTER_RE = re.compile(r"^(/[A-Za-z0-9_]+)*$")
CODE_RE = re.compile(r"^E_[A-Z0-9]+(_[A-Z0-9]+)*$")
KEYWORD_RE = re.compile(r"^[A-Za-z]+$")
SCENARIO_ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
SCENARIO_KEYS = {"id", "fixture", "reason", "dispatch", "expect"}
EXPECT_KEYS = {"rejected", "state", "recordCount"}
BEHAVIOR_KEYS = {"description", "scenarios"}
MAX_DISPATCH = 1000


def is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def check_manifest(manifest: object) -> list[str]:
    """Return problems with expectations.json; empty means structurally sound."""
    if not isinstance(manifest, dict):
        return ["expectations.json: root must be an object"]
    errors: list[str] = []
    if set(manifest) != {"schema", "fixtures"}:
        errors.append(f"expectations.json: keys must be exactly ['fixtures', 'schema'], got {sorted(manifest)}")
    if manifest.get("schema") != SCHEMA_PATH:
        errors.append(f"expectations.json: schema must be {SCHEMA_PATH!r}")
    entries = manifest.get("fixtures")
    if not isinstance(entries, list) or not entries:
        return errors + ["expectations.json: fixtures must be a non-empty list"]

    layers: Counter[str] = Counter()
    paths: Counter[str] = Counter()
    for index, entry in enumerate(entries):
        where = f"expectations.json: fixtures[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{where}: must be an object")
            continue
        layer = entry.get("layer")
        if not isinstance(layer, str) or layer not in LAYER_KEYS:
            errors.append(f"{where}: layer must be one of {sorted(LAYER_KEYS)}")
            continue
        fixture = entry.get("fixture")
        if isinstance(fixture, str):
            where = f"expectations.json: {fixture}"
        required, optional = LAYER_KEYS[layer]
        missing = required - set(entry)
        unknown = set(entry) - required - optional
        if missing:
            errors.append(f"{where}: missing {sorted(missing)}")
        if unknown:
            errors.append(f"{where}: unknown keys {sorted(unknown)} for layer {layer!r}")
        if not isinstance(fixture, str) or not FIXTURE_RE.match(fixture):
            errors.append(f"{where}: fixture must match {FIXTURE_RE.pattern}")
        else:
            paths[fixture] += 1
            if fixture.split("/", 1)[0] != LAYER_DIRS[layer]:
                errors.append(f"{where}: layer {layer!r} fixtures must live in {LAYER_DIRS[layer]}/")
        if "reason" in entry and not is_text(entry["reason"]):
            errors.append(f"{where}: reason must be a non-empty string")
        if "instancePath" in entry and not (
            isinstance(entry["instancePath"], str) and POINTER_RE.match(entry["instancePath"])
        ):
            errors.append(f"{where}: instancePath must be a JSON pointer")
        if "keyword" in entry and not (isinstance(entry["keyword"], str) and KEYWORD_RE.match(entry["keyword"])):
            errors.append(f"{where}: keyword must be a JSON Schema keyword name")
        if "code" in entry and not (isinstance(entry["code"], str) and CODE_RE.match(entry["code"])):
            errors.append(f"{where}: code must match {CODE_RE.pattern}")
        if "path" in entry and not (isinstance(entry["path"], str) and POINTER_RE.match(entry["path"])):
            errors.append(f"{where}: path must be a JSON pointer")
        layers[layer] += 1

    for fixture, count in paths.items():
        if count > 1:
            errors.append(f"expectations.json: {fixture} listed {count} times")
    for layer in LAYER_KEYS:
        if layers[layer] == 0:
            errors.append(f"expectations.json: no fixtures for layer {layer!r}")
    return errors


def valid_fixtures(manifest: dict) -> set[str]:
    return {
        e["fixture"]
        for e in manifest.get("fixtures", [])
        if isinstance(e, dict) and e.get("layer") == "valid" and isinstance(e.get("fixture"), str)
    }


def _ids(items: object) -> set[str]:
    if not isinstance(items, list):
        return set()
    return {i["id"] for i in items if isinstance(i, dict) and isinstance(i.get("id"), str)}


def matches_state_type(value: object, declaration: dict) -> bool:
    """True if `value` is a legal value of the declared state variable (no bool/int coercion)."""
    kind = declaration.get("type")
    if kind == "integer":
        return is_int(value)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "string":
        return isinstance(value, str)
    if kind == "enum":
        values = declaration.get("values")
        return isinstance(value, str) and isinstance(values, list) and value in values
    return False


def same_value(actual: object, expected: object) -> bool:
    """Type-aware equality: `True` never equals `1`, and `1` never equals `1.0`."""
    return type(actual) is type(expected) and actual == expected


def check_behavior_manifest(
    behavior: object, manifest: dict, load_spec: Callable[[str], dict]
) -> list[str]:
    """Return problems with behavior.json. `load_spec(fixture)` returns the parsed fixture."""
    if not isinstance(behavior, dict):
        return ["behavior.json: root must be an object"]
    errors: list[str] = []
    unknown = set(behavior) - BEHAVIOR_KEYS
    if unknown:
        errors.append(f"behavior.json: unknown keys {sorted(unknown)}")
    if "description" in behavior and not is_text(behavior["description"]):
        errors.append("behavior.json: description must be a non-empty string")
    scenarios = behavior.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        return errors + ["behavior.json: scenarios must be a non-empty list"]

    allowed = valid_fixtures(manifest)
    ids: Counter[str] = Counter()
    covered: set[str] = set()
    any_rejection = False
    for index, scenario in enumerate(scenarios):
        where = f"behavior.json: scenarios[{index}]"
        if not isinstance(scenario, dict):
            errors.append(f"{where}: must be an object")
            continue
        sid = scenario.get("id")
        if isinstance(sid, str) and SCENARIO_ID_RE.match(sid):
            where = f"behavior.json:{sid}"
            ids[sid] += 1
        else:
            errors.append(f"{where}: id must match {SCENARIO_ID_RE.pattern}")
        if set(scenario) != SCENARIO_KEYS:
            errors.append(f"{where}: keys must be exactly {sorted(SCENARIO_KEYS)}, got {sorted(scenario)}")
            continue
        if not is_text(scenario["reason"]):
            errors.append(f"{where}: reason must be a non-empty string")
        fixture = scenario["fixture"]
        if not isinstance(fixture, str) or fixture not in allowed:
            errors.append(f"{where}: fixture must be one of the listed valid fixtures {sorted(allowed)}")
            continue
        try:
            spec = load_spec(fixture)
        except (OSError, ValueError) as exc:
            errors.append(f"{where}: cannot load {fixture}: {exc.__class__.__name__}")
            continue
        actions, states, entities = _ids(spec.get("actions")), _ids(spec.get("state")), _ids(spec.get("entities"))

        dispatch = scenario["dispatch"]
        if (
            not isinstance(dispatch, list)
            or not dispatch
            or len(dispatch) > MAX_DISPATCH
            or not all(isinstance(a, str) for a in dispatch)
        ):
            errors.append(f"{where}: dispatch must be a non-empty list of at most {MAX_DISPATCH} action IDs")
            continue
        unknown_actions = sorted({a for a in dispatch if a not in actions})
        if unknown_actions:
            errors.append(f"{where}: unknown actions {unknown_actions}")

        expect = scenario["expect"]
        if not isinstance(expect, dict) or set(expect) != EXPECT_KEYS:
            errors.append(f"{where}: expect keys must be exactly {sorted(EXPECT_KEYS)}")
            continue
        rejected, state, counts = expect["rejected"], expect["state"], expect["recordCount"]
        if not isinstance(rejected, list) or not all(is_int(i) for i in rejected):
            errors.append(f"{where}: expect.rejected must be a list of integers")
        elif rejected != sorted(set(rejected)) or any(not 0 <= i < len(dispatch) for i in rejected):
            errors.append(f"{where}: expect.rejected must be strictly increasing indexes into dispatch")
        elif rejected:
            any_rejection = True
        if not isinstance(state, dict):
            errors.append(f"{where}: expect.state must be an object")
        else:
            unknown_state = sorted(set(state) - states)
            if unknown_state:
                errors.append(f"{where}: unknown state {unknown_state}")
            declarations = {
                d["id"]: d
                for d in spec.get("state") or []
                if isinstance(d, dict) and isinstance(d.get("id"), str)
            }
            bad = sorted(
                k for k, v in state.items() if k in declarations and not matches_state_type(v, declarations[k])
            )
            if bad:
                errors.append(f"{where}: expect.state values do not match the declared state types: {bad}")
        if not isinstance(counts, dict):
            errors.append(f"{where}: expect.recordCount must be an object")
        else:
            unknown_entities = sorted(set(counts) - entities)
            if unknown_entities:
                errors.append(f"{where}: unknown entities {unknown_entities}")
            bad = sorted(k for k, v in counts.items() if not (is_int(v) and v >= 0))
            if bad:
                errors.append(f"{where}: expect.recordCount values must be non-negative integers: {bad}")
        if isinstance(state, dict) and isinstance(counts, dict) and not state and not counts:
            errors.append(f"{where}: must assert at least one state value or record count")
        covered.add(fixture)

    for sid, count in ids.items():
        if count > 1:
            errors.append(f"behavior.json: duplicate scenario id {sid}")
    for fixture in sorted(allowed - covered):
        try:
            spec = load_spec(fixture)
        except (OSError, ValueError):
            continue  # reported by the fixture checks
        guarded = isinstance(spec.get("actions"), list) and any(
            isinstance(a, dict) and "when" in a for a in spec["actions"]
        )
        if guarded:
            errors.append(f"behavior.json: guarded valid fixture {fixture} has no scenario")
    if not any_rejection:
        errors.append("behavior.json: no scenario expects a rejection")
    return errors
