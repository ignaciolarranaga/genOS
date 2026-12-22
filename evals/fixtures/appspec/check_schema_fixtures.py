#!/usr/bin/env python3
"""Validate AppSpec v0 fixtures against the JSON Schema (GO-002).

Development/CI tool only; NOT a runtime component. It needs the third-party
`jsonschema` package, pinned by hash in requirements-dev.txt (pure-Python
wheels) and intentionally not a repository runtime dependency:

    python3 -m venv /tmp/genos-venv
    /tmp/genos-venv/bin/python -m pip install --require-hashes --no-deps --only-binary=:all: \
        -r evals/fixtures/appspec/requirements-dev.txt
    /tmp/genos-venv/bin/python -I -B evals/fixtures/appspec/check_schema_fixtures.py

CI runs the same steps in .github/workflows/appspec-fixtures.yml.

Checks, driven by evals/fixtures/appspec/v0/expectations.json:
- every `valid` fixture and the example in docs/APP_SPEC.md pass the schema;
- every `schema` fixture fails, and one of its errors is at the expected
  instancePath with the expected keyword (so it fails for the intended reason);
- every `semantic` and `limits` fixture PASSES the schema: those rules are the
  trusted parser's/compiler's job (GO-010/GO-011), and the schema must not be
  relied on for them;
- every fixture file on disk is listed in expectations.json and vice versa;
- lint on valid fixtures: a `sequence` containing a guarded step must carry
  its own guard (otherwise a mid-state dispatch runs a partial transaction);
- expectations.json and behavior.json are first validated structurally by
  manifest_checks.py (stdlib; exact keys, uniqueness, references, coverage).
  Any structural problem fails before fixtures are evaluated;
- behavior.json scenarios replay through a tiny *reference simulator*. It is a
  test oracle for the documented dispatch subset only (state, guards, sequence,
  create, record count). It does NOT establish the real interpreter's
  transactional rollback, checked arithmetic, step budgets or policy/data
  isolation; the GO-014 runtime tests remain required for those.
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

HERE = pathlib.Path(__file__).resolve().parent
# `-I` does not put the script directory on sys.path; add only this directory.
sys.path.insert(0, str(HERE))
import manifest_checks  # noqa: E402

REPO = HERE.parents[2]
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


class Rejected(Exception):
    """A dispatched action's guard was false."""


class Simulator:
    """Reference oracle for state/guard/sequence/create semantics in docs/APP_SPEC.md."""

    MAX_STEPS = 1000

    def __init__(self, spec: dict):
        self.actions = {a["id"]: a for a in spec["actions"]}
        self.state = {v["id"]: v["initial"] for v in spec.get("state", [])}
        self.records: dict[str, list[dict]] = {e["id"]: [] for e in spec["entities"]}
        self.steps = 0

    def eval(self, e: dict):
        self.steps += 1
        if self.steps > self.MAX_STEPS:
            raise RuntimeError("step budget exceeded")
        kind = e["kind"]
        if kind == "literal":
            return e["value"]
        if kind == "state":
            return self.state[e["id"]]
        if kind == "not":
            return not self.eval(e["operand"])
        if kind == "if":
            return self.eval(e["then"] if self.eval(e["cond"]) else e["else"])
        if kind == "aggregate" and e["fn"] == "count":
            return len(self.records[e["entity"]])
        if kind == "binary":
            left, right = self.eval(e["left"]), self.eval(e["right"])
            ops = {
                "add": lambda: left + right, "sub": lambda: left - right, "mul": lambda: left * right,
                "eq": lambda: left == right, "ne": lambda: left != right, "lt": lambda: left < right,
                "le": lambda: left <= right, "gt": lambda: left > right, "ge": lambda: left >= right,
                "and": lambda: bool(left) and bool(right), "or": lambda: bool(left) or bool(right),
            }
            return ops[e["op"]]()
        raise NotImplementedError(f"reference simulator does not support {kind}")

    def run(self, action_id: str, top: bool) -> None:
        action = self.actions[action_id]
        if "when" in action and not self.eval(action["when"]):
            if top:
                raise Rejected(action_id)
            return
        op = action["op"]
        if op == "setState":
            self.state[action["state"]] = self.eval(action["value"])
        elif op == "create":
            self.records[action["entity"]].append({k: self.eval(v) for k, v in action["values"].items()})
        elif op == "sequence":
            for step in action["steps"]:
                self.run(step, top=False)
        elif op != "navigate":
            raise NotImplementedError(f"reference simulator does not support op {op}")

    def dispatch(self, action_id: str) -> bool:
        """Returns False if rejected. Transactional: state is restored on rejection."""
        snapshot = (dict(self.state), {k: list(v) for k, v in self.records.items()})
        self.steps = 0
        try:
            self.run(action_id, top=True)
            return True
        except Rejected:
            self.state, self.records = snapshot
            return False


def lint_valid(name: str, spec: dict) -> list[str]:
    actions = {a["id"]: a for a in spec.get("actions", [])}
    problems = []
    for action in actions.values():
        if action["op"] == "sequence" and "when" not in action:
            guarded = [s for s in action["steps"] if "when" in actions.get(s, {})]
            if guarded:
                problems.append(
                    f"{name}: unguarded sequence '{action['id']}' contains guarded step(s) {guarded}; "
                    "a dispatch while the guard is false would run a partial transaction"
                )
    return problems


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def check_behavior(behavior: dict, failures: list[str]) -> int:
    """Replay scenarios. Call only after manifest_checks accepted `behavior`."""
    scenarios = behavior["scenarios"]
    for scenario in scenarios:
        where = f"behavior.json:{scenario['id']}"
        sim = Simulator(load_fixture(scenario["fixture"]))
        rejected = [i for i, a in enumerate(scenario["dispatch"]) if not sim.dispatch(a)]
        expect = scenario["expect"]
        if rejected != expect["rejected"]:
            failures.append(f"{where}: rejected {rejected}, expected {expect['rejected']}")
        for key, value in expect["state"].items():
            if key not in sim.state or not manifest_checks.same_value(sim.state[key], value):
                failures.append(f"{where}: state {key}={sim.state.get(key)!r}, expected {value!r}")
        for entity, count in expect["recordCount"].items():
            if len(sim.records.get(entity, [])) != count:
                failures.append(f"{where}: {entity} count {len(sim.records.get(entity, []))}, expected {count}")
    return len(scenarios)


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
    behavior = json.loads((FIXTURES / "behavior.json").read_text(encoding="utf-8"))
    structural = manifest_checks.check_manifest(manifest)
    if not structural:
        structural = manifest_checks.check_behavior_manifest(behavior, manifest, load_fixture)
    if structural:
        for failure in structural:
            print(failure, file=sys.stderr)
        print("manifest structure invalid; no fixtures evaluated", file=sys.stderr)
        return 1
    failures: list[str] = []

    listed = {entry["fixture"] for entry in manifest["fixtures"]}
    on_disk = {
        str(p.relative_to(FIXTURES))
        for p in FIXTURES.rglob("*.json")
        if p.name not in {"expectations.json", "behavior.json"}
    }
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
        spec = json.loads(path.read_text(encoding="utf-8"))
        errors = list(validator.iter_errors(spec))
        if layer == "valid":
            failures.extend(lint_valid(name, spec))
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

    scenario_count = check_behavior(behavior, failures)

    for failure in failures:
        print(failure, file=sys.stderr)
    if failures:
        return 1
    print(
        "OK: doc example + {valid} valid pass; {schema} schema-invalid fail for the intended reason; "
        "{semantic} semantic and {limits} limits fixtures are schema-valid (rejected later by parser/compiler); "
        "{scenarios} behavior scenarios pass in the reference simulator".format(**counts, scenarios=scenario_count)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
