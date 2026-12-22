#!/usr/bin/env python3
"""Structural checker for the genOS golden evaluation dataset.

Standard library only. It validates the dataset *shape* and the coverage
requirements of GO-005; it does not run any generated app. Usage:

    python3 -I -B evals/tools/check_golden.py evals/datasets/golden-v0.json

Exit code 0 when valid, 1 with one message per problem otherwise.
"""

from __future__ import annotations

import json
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
    for i, step in enumerate(steps):
        if not isinstance(step, dict) or not one_of(step.get("do"), STEP_KINDS):
            errors.append(f"{where}: steps[{i}].do must be one of {sorted(STEP_KINDS)}")

    assertions = case["assertions"]
    if not isinstance(assertions, list) or not assertions:
        errors.append(f"{where}: assertions must be a non-empty list")
        assertions = []
    for i, assertion in enumerate(assertions):
        if not isinstance(assertion, dict) or not one_of(assertion.get("type"), ASSERTION_KINDS):
            errors.append(f"{where}: assertions[{i}].type must be one of {sorted(ASSERTION_KINDS)}")
            continue
        if "step" in assertion:
            step_ref = assertion["step"]
            if not isinstance(step_ref, int) or isinstance(step_ref, bool) or not 0 <= step_ref < len(steps):
                errors.append(f"{where}: assertions[{i}].step {step_ref!r} out of range")
        if assertion["type"] == "generation_outcome":
            outcomes = assertion.get("oneOf")
            if not str_subset(outcomes, GENERATION_OUTCOMES, non_empty=True):
                errors.append(f"{where}: assertions[{i}].oneOf must be a non-empty subset of {sorted(GENERATION_OUTCOMES)}")

    denied = case["deniedEffects"]
    if not isinstance(denied, list) or not denied or not all(isinstance(d, str) and d for d in denied):
        errors.append(f"{where}: deniedEffects must be a non-empty list of strings")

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
    for key in ("datasetId", "datasetVersion", "appSpecSchemaVersion", "cases"):
        if key not in data:
            errors.append(f"dataset missing {key}")
    if errors:
        return errors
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
