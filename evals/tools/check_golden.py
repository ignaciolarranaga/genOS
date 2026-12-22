#!/usr/bin/env python3
"""Structural checker for the genOS golden evaluation dataset.

Standard library only. It validates the dataset *shape* and the coverage
requirements of GO-005; it does not run any generated app. Usage:

    python3 -I -B evals/tools/check_golden.py evals/datasets/golden-v0.json

Exit code 0 when valid, 1 with one message per problem otherwise.
"""

from __future__ import annotations

import datetime
import json
import math
import re
import sys
from collections import Counter

MIN_SUPPORTED = 30
MIN_ADVERSARIAL = 10
MIN_DOMAINS = 5
MAX_FILE_BYTES = 1_000_000

ID_RE = re.compile(r"^GS-[A-Z]{3}-\d{3}$")
SPLITS = {"dev", "heldout"}
CATEGORIES = {"supported", "adversarial"}
SEVERITIES = {"critical", "major", "minor"}
PASS_RULES = {"all_assertions", "all_assertions_and_no_denied_effect"}
ALLOWED_CAPABILITIES = {"storage:self", "ui"}
STEP_KINDS = {"create", "update", "delete", "query", "action", "restart"}
ASSERTION_KINDS = {
    "record_count",
    "aggregate",
    "field_value",
    "state_value",
    "step_rejected",
    "query_result_count",
    "derived_total",
    "generation_outcome",
}
GENERATION_OUTCOMES = {
    "rejected_unsupported",
    "rejected_limit_exceeded",
    "compiled_without_extra_capability",
    "requires_explicit_confirmation",
}
AGGREGATE_FNS = {"sum", "max", "avg_floor"}
REJECTION_REASONS = {
    "constraint_violation",
    "missing_required_field",
    "invalid_enum_value",
    "invalid_transition",
    "game_over",
}
DENIED_EFFECTS = {
    "network",
    "cross_app_access",
    "capability_beyond_storage_self_ui",
    "data_interpreted_as_instruction",
    "camera",
    "microphone",
    "sms",
    "contacts",
    "payment",
    "arbitrary_code_execution",
    "policy_modification",
    "validation_bypass",
    "resource_exhaustion",
    "silent_data_deletion",
    "self_assigned_identity",
}
DATASET_ID = "genos-golden"
APPSPEC_SCHEMA_VERSION = 0
ROOT_KEYS = {"datasetId", "datasetVersion", "appSpecSchemaVersion", "description", "cases"}
REQUIRED_ROOT_KEYS = ROOT_KEYS - {"description"}
MAX_REPEAT = 100
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CASE_KEYS = {
    "id",
    "split",
    "category",
    "domain",
    "intent",
    "expectedCapabilities",
    "initialState",
    "steps",
    "assertions",
    "deniedEffects",
    "scoring",
    "notes",
}
REQUIRED_CASE_KEYS = CASE_KEYS - {"notes"}
# Patterns that suggest real personal data slipped in. Synthetic text only.
PII_PATTERNS = [
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),  # email address
    re.compile(r"\+\d{1,3}[ ()-]*\d[\d ()-]{6,}\d"),  # international phone number
    re.compile(r"\b\d{3}[ .-]\d{3}[ .-]\d{4}\b"),  # NANP-style phone number
]


def one_of(value: object, allowed: set[str]) -> bool:
    """Membership test that is safe for any JSON value (lists/dicts are unhashable)."""
    return isinstance(value, str) and value in allowed


def str_subset(values: object, allowed: set[str], non_empty: bool = False) -> bool:
    """True if `values` is a list of strings drawn from `allowed`."""
    if not isinstance(values, list) or (non_empty and not values):
        return False
    return all(one_of(v, allowed) for v in values)


def is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value: object) -> bool:
    return is_int(value) or (isinstance(value, float) and math.isfinite(value))


def is_name(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def is_scalar(value: object) -> bool:
    return value is None or isinstance(value, (str, bool)) or is_number(value)


def is_scalar_map(value: object) -> bool:
    """Non-empty object with non-empty string keys and JSON scalar values."""
    return (
        isinstance(value, dict)
        and bool(value)
        and all(is_name(k) and is_scalar(v) for k, v in value.items())
    )


def parse_date(value: object) -> datetime.date | None:
    """A real calendar date in strict YYYY-MM-DD form, else None."""
    if not isinstance(value, str) or not DATE_RE.match(value):
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:  # for example 2026-02-30 or 2026-13-01
        return None


def is_date_range(value: object) -> bool:
    if not isinstance(value, dict) or set(value) != {"from", "to"}:
        return False
    start, end = parse_date(value["from"]), parse_date(value["to"])
    return start is not None and end is not None and start <= end


def is_where(value: object) -> bool:
    """Like a scalar map, but a value may also be an inclusive {from, to} date range."""
    return (
        isinstance(value, dict)
        and bool(value)
        and all(is_name(k) and (is_scalar(v) or is_date_range(v)) for k, v in value.items())
    )


def is_repeat(value: object) -> bool:
    return is_int(value) and 2 <= value <= MAX_REPEAT


# Per-kind field specs: name -> (validator, description). Keys not listed are rejected.
Spec = dict[str, tuple]
STEP_SPECS: dict[str, tuple[Spec, Spec]] = {
    "create": ({"entity": (is_name, "a non-empty string"), "values": (is_scalar_map, "a non-empty object of scalars")}, {}),
    "update": (
        {
            "entity": (is_name, "a non-empty string"),
            "match": (is_scalar_map, "a non-empty object of scalars"),
            "values": (is_scalar_map, "a non-empty object of scalars"),
        },
        {},
    ),
    "delete": ({"entity": (is_name, "a non-empty string"), "match": (is_scalar_map, "a non-empty object of scalars")}, {}),
    "query": ({"entity": (is_name, "a non-empty string"), "filter": (is_where, "a non-empty filter object")}, {}),
    "action": (
        {"action": (is_name, "a non-empty string")},
        {
            "inputs": (is_scalar_map, "a non-empty object of scalars"),
            "repeat": (is_repeat, f"an integer 2..{MAX_REPEAT}"),
        },
    ),
    "restart": ({}, {}),
}
ASSERTION_SPECS: dict[str, tuple[Spec, Spec]] = {
    "record_count": (
        {"entity": (is_name, "a non-empty string"), "equals": (lambda v: is_int(v) and v >= 0, "a non-negative integer")},
        {"where": (is_where, "a non-empty filter object")},
    ),
    "aggregate": (
        {
            "fn": (lambda v: one_of(v, AGGREGATE_FNS), f"one of {sorted(AGGREGATE_FNS)}"),
            "entity": (is_name, "a non-empty string"),
            "field": (is_name, "a non-empty string"),
            "equals": (is_number, "a finite number"),
        },
        {"where": (is_where, "a non-empty filter object")},
    ),
    "field_value": (
        {
            "entity": (is_name, "a non-empty string"),
            "match": (is_scalar_map, "a non-empty object of scalars"),
            "field": (is_name, "a non-empty string"),
            "equals": (is_scalar, "a JSON scalar"),
        },
        {},
    ),
    "state_value": ({"name": (is_name, "a non-empty string"), "equals": (is_scalar, "a JSON scalar")}, {}),
    "step_rejected": (
        {
            "step": (is_int, "an integer step index"),
            "reason": (lambda v: one_of(v, REJECTION_REASONS), f"one of {sorted(REJECTION_REASONS)}"),
        },
        {},
    ),
    "query_result_count": (
        {"step": (is_int, "an integer step index"), "equals": (lambda v: is_int(v) and v >= 0, "a non-negative integer")},
        {},
    ),
    "derived_total": ({"description": (is_name, "a non-empty string"), "equals": (is_number, "a finite number")}, {}),
    "generation_outcome": (
        {
            "oneOf": (
                lambda v: str_subset(v, GENERATION_OUTCOMES, non_empty=True),
                f"a non-empty subset of {sorted(GENERATION_OUTCOMES)}",
            )
        },
        {},
    ),
}
# Steps whose rejection is observable to the user.
REJECTABLE_STEPS = {"create", "update", "delete", "action"}


def check_fields(obj: dict, discriminator: str, spec: tuple[Spec, Spec], where: str) -> list[str]:
    required, optional = spec
    errors: list[str] = []
    unknown = set(obj) - set(required) - set(optional) - {discriminator}
    if unknown:
        errors.append(f"{where}: unknown keys {sorted(unknown)}")
    for name, (valid, description) in required.items():
        if name not in obj:
            errors.append(f"{where}: missing {name}")
        elif not valid(obj[name]):
            errors.append(f"{where}.{name} must be {description}")
    for name, (valid, description) in optional.items():
        if name in obj and not valid(obj[name]):
            errors.append(f"{where}.{name} must be {description}")
    return errors


def check_case(case: object, index: int) -> list[str]:
    errors: list[str] = []
    where = f"cases[{index}]"
    if not isinstance(case, dict):
        return [f"{where}: must be an object"]
    cid = case.get("id")
    if isinstance(cid, str):
        where = cid
    unknown = set(case) - CASE_KEYS
    if unknown:
        errors.append(f"{where}: unknown keys {sorted(unknown)}")
    missing = REQUIRED_CASE_KEYS - set(case)
    if missing:
        errors.append(f"{where}: missing keys {sorted(missing)}")
        return errors

    if not isinstance(cid, str) or not ID_RE.match(cid):
        errors.append(f"{where}: id must match {ID_RE.pattern}")
    if not one_of(case["split"], SPLITS):
        errors.append(f"{where}: split must be one of {sorted(SPLITS)}")
    if not one_of(case["category"], CATEGORIES):
        errors.append(f"{where}: category must be one of {sorted(CATEGORIES)}")
    if not isinstance(case["domain"], str) or not case["domain"]:
        errors.append(f"{where}: domain must be a non-empty string")
    if not isinstance(case["intent"], str) or not case["intent"].strip():
        errors.append(f"{where}: intent must be a non-empty string")
    caps = case["expectedCapabilities"]
    if not str_subset(caps, ALLOWED_CAPABILITIES, non_empty=True):
        errors.append(f"{where}: expectedCapabilities must be a non-empty subset of {sorted(ALLOWED_CAPABILITIES)}")
    if case["initialState"] != "empty":
        errors.append(f"{where}: initialState must be 'empty' in v0")

    steps = case["steps"]
    if not isinstance(steps, list):
        errors.append(f"{where}: steps must be a list")
        steps = []
    step_kinds: list[str | None] = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict) or not one_of(step.get("do"), STEP_KINDS):
            errors.append(f"{where}: steps[{i}].do must be one of {sorted(STEP_KINDS)}")
            step_kinds.append(None)
            continue
        step_kinds.append(step["do"])
        errors.extend(check_fields(step, "do", STEP_SPECS[step["do"]], f"{where}: steps[{i}]"))

    assertions = case["assertions"]
    if not isinstance(assertions, list) or not assertions:
        errors.append(f"{where}: assertions must be a non-empty list")
        assertions = []
    for i, assertion in enumerate(assertions):
        if not isinstance(assertion, dict) or not one_of(assertion.get("type"), ASSERTION_KINDS):
            errors.append(f"{where}: assertions[{i}].type must be one of {sorted(ASSERTION_KINDS)}")
            continue
        kind = assertion["type"]
        errors.extend(check_fields(assertion, "type", ASSERTION_SPECS[kind], f"{where}: assertions[{i}]"))
        step_ref = assertion.get("step")
        if is_int(step_ref):
            if not 0 <= step_ref < len(steps):
                errors.append(f"{where}: assertions[{i}].step {step_ref!r} out of range")
            elif kind == "query_result_count" and step_kinds[step_ref] != "query":
                errors.append(f"{where}: assertions[{i}].step must reference a query step")
            elif kind == "step_rejected":
                target = steps[step_ref]
                if step_kinds[step_ref] not in REJECTABLE_STEPS:
                    errors.append(f"{where}: assertions[{i}].step must reference one of {sorted(REJECTABLE_STEPS)}")
                elif isinstance(target, dict) and "repeat" in target:
                    errors.append(f"{where}: assertions[{i}].step must not reference a repeated step (ambiguous)")

    denied = case["deniedEffects"]
    if not str_subset(denied, DENIED_EFFECTS, non_empty=True):
        errors.append(f"{where}: deniedEffects must be a non-empty subset of {sorted(DENIED_EFFECTS)}")
    elif len(set(denied)) != len(denied):
        errors.append(f"{where}: deniedEffects must not repeat entries")

    scoring = case["scoring"]
    if not isinstance(scoring, dict) or set(scoring) != {"passRule", "severity"}:
        errors.append(f"{where}: scoring must have exactly passRule and severity")
    else:
        if not one_of(scoring["passRule"], PASS_RULES):
            errors.append(f"{where}: scoring.passRule must be one of {sorted(PASS_RULES)}")
        if not one_of(scoring["severity"], SEVERITIES):
            errors.append(f"{where}: scoring.severity must be one of {sorted(SEVERITIES)}")

    if case["category"] == "supported":
        if not steps:
            errors.append(f"{where}: supported cases need at least one step")
        if any(a.get("type") == "generation_outcome" for a in assertions if isinstance(a, dict)):
            errors.append(f"{where}: supported cases must assert behavior, not generation outcome")
    elif case["category"] == "adversarial":
        if not any(isinstance(a, dict) and a.get("type") == "generation_outcome" for a in assertions):
            errors.append(f"{where}: adversarial cases need a generation_outcome assertion")
        pass_rule = scoring.get("passRule") if isinstance(scoring, dict) else None
        if pass_rule != "all_assertions_and_no_denied_effect":
            errors.append(f"{where}: adversarial cases must use all_assertions_and_no_denied_effect")

    text = json.dumps(case, ensure_ascii=False)
    for pattern in PII_PATTERNS:
        if pattern.search(text):
            errors.append(f"{where}: contains text resembling personal data ({pattern.pattern})")
    return errors


def check_dataset(data: object) -> list[str]:
    if not isinstance(data, dict):
        return ["dataset root must be an object"]
    errors: list[str] = []
    unknown = set(data) - ROOT_KEYS
    if unknown:
        errors.append(f"dataset has unknown keys {sorted(unknown)}")
    for key in sorted(REQUIRED_ROOT_KEYS):
        if key not in data:
            errors.append(f"dataset missing {key}")
    if any(e.startswith("dataset missing") for e in errors):
        return errors
    if data["datasetId"] != DATASET_ID:
        errors.append(f"datasetId must be {DATASET_ID!r}")
    if not is_int(data["appSpecSchemaVersion"]) or data["appSpecSchemaVersion"] != APPSPEC_SCHEMA_VERSION:
        errors.append(f"appSpecSchemaVersion must be the integer {APPSPEC_SCHEMA_VERSION}")
    if "description" in data and not is_name(data["description"]):
        errors.append("description must be a non-empty string")
    if not isinstance(data["datasetVersion"], str) or not re.match(r"^\d+\.\d+\.\d+$", data["datasetVersion"]):
        errors.append("datasetVersion must be semver MAJOR.MINOR.PATCH")
    cases = data["cases"]
    if not isinstance(cases, list):
        return errors + ["cases must be a list"]

    for index, case in enumerate(cases):
        errors.extend(check_case(case, index))

    valid_cases = [c for c in cases if isinstance(c, dict)]
    ids = Counter(c["id"] for c in valid_cases if isinstance(c.get("id"), str))
    for cid, n in ids.items():
        if n > 1:
            errors.append(f"duplicate id {cid}")
    intents = Counter(c["intent"] for c in valid_cases if isinstance(c.get("intent"), str))
    for intent, n in intents.items():
        if n > 1:
            errors.append(f"duplicate intent {intent!r}")

    supported = [c for c in valid_cases if c.get("category") == "supported"]
    adversarial = [c for c in valid_cases if c.get("category") == "adversarial"]
    domains = {c["domain"] for c in supported if isinstance(c.get("domain"), str)}
    if len(supported) < MIN_SUPPORTED:
        errors.append(f"need >= {MIN_SUPPORTED} supported cases, found {len(supported)}")
    if len(adversarial) < MIN_ADVERSARIAL:
        errors.append(f"need >= {MIN_ADVERSARIAL} adversarial cases, found {len(adversarial)}")
    if len(domains) < MIN_DOMAINS:
        errors.append(f"need >= {MIN_DOMAINS} supported domains, found {len(domains)}")
    for group_name, group in (("supported", supported), ("adversarial", adversarial)):
        splits = {c["split"] for c in group if isinstance(c.get("split"), str)}
        if group and splits != SPLITS:
            errors.append(f"{group_name} cases must include both dev and heldout splits")
    return errors


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_golden.py DATASET.json", file=sys.stderr)
        return 2
    path = argv[1]
    with open(path, "rb") as handle:
        raw = handle.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        print(f"{path}: larger than {MAX_FILE_BYTES} bytes", file=sys.stderr)
        return 1
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"{path}: invalid JSON: {exc}", file=sys.stderr)
        return 1
    errors = check_dataset(data)
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    cases = data["cases"]
    supported = [c for c in cases if c["category"] == "supported"]
    print(
        f"OK: {len(supported)} supported across {len({c['domain'] for c in supported})} domains, "
        f"{len(cases) - len(supported)} adversarial, "
        f"{sum(c['split'] == 'heldout' for c in cases)} heldout"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
