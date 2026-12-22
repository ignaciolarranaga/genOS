#!/usr/bin/env python3
"""Derive a llama.cpp-compatible *generation profile* from the AppSpec schema.

GO-006 findings with llama.cpp build 8680 (see docs/research/GO-006-local-inference.md):

1. Boolean subschemas (`"id": true`) are rejected by the JSON-schema → GBNF
   converter ("Unrecognized schema: true"). They become `{}`, but only where a
   *subschema* is expected. Boolean keyword values such as `"const": true` or
   `"uniqueItems": true` are data and are never touched.
2. Large repetition bounds (maxItems 1000, maxLength 4096) make grammar parsing
   fail ("number of repetitions exceeds sane defaults"), and llama-completion
   then generated *unconstrained* output while still exiting 0. Bounds are
   capped (default 8 items, 60 characters). A cap below a declared minimum is
   rejected, never silently produced.
3. Parent-level `required`/`properties` next to `oneOf` are not applied to the
   branches, so constrained output omitted required keys such as `id`. They are
   pushed into every branch as the exact *intersection* of parent and branch
   constraints: a `true`/`{}` placeholder takes the other side, identical
   schemas are kept, a `const` inside the other side's `enum` becomes that
   `const`, two `enum`s become their intersection, and disjoint simple
   keywords are combined. Anything else (an
   unsatisfiable or non-mergeable conflict) is rejected.

Equivalence (design intent, not a proof): for schemas using only the keywords
below, stages 1 and 3 are meant to preserve the set of accepted documents and
stage 2 only narrows it. This is checked by differential tests against
`jsonschema` on synthetic documents (test_bench.DifferentialProfileTest).
Only the keywords listed below are supported. Any other
keyword, or a keyword in an unexpected position, raises `Unsupported` instead
of being passed through. The profile is only a decoding aid. Every output must
still be validated against the full schema, the compiler and policy. Standard
library only.

Usage:
    python3 -I -B tools/inference-bench/make_generation_schema.py SCHEMA OUT \
        [--max-items 8] [--max-length 60] [--through {true,caps,oneof}]

`--through` stops after a stage to reproduce the report's variants (b) and (c).
"""

from __future__ import annotations

import argparse
import json
import sys

# Keywords whose value is a map of name -> subschema.
SCHEMA_MAPS = {"properties", "$defs", "patternProperties"}
# Keywords whose value is a single subschema.
SCHEMA_VALUES = {"items", "additionalProperties", "propertyNames", "contains", "not"}
# Keywords whose value is a list of subschemas.
SCHEMA_LISTS = {"oneOf", "anyOf", "allOf"}
# Keywords whose value is data (copied verbatim, never transformed).
DATA_KEYWORDS = {
    "$schema", "$id", "$ref", "$comment", "title", "description", "examples", "default",
    "type", "required", "const", "enum", "pattern",
    "minLength", "maxLength", "minItems", "maxItems", "minProperties", "maxProperties",
    "minimum", "maximum", "uniqueItems",
}
# Keywords whose meaning depends on siblings; never merged across parent/branch.
APPLICATORS = SCHEMA_MAPS | SCHEMA_VALUES | SCHEMA_LISTS | {"$ref"}
BOUNDS = (("maxItems", "minItems", "items"), ("maxProperties", "minProperties", "items"),
          ("maxLength", "minLength", "length"))


class Unsupported(ValueError):
    """The input uses a construct this transform does not handle soundly."""


def _where(path: list[str]) -> str:
    return "/" + "/".join(path)


def normalize(node, path=None, *, allow_false=False):
    """Stage 1: replace boolean `true` subschemas with `{}`; validate keywords."""
    path = path or []
    if node is True:
        return {}
    if node is False:
        if allow_false:
            return False
        raise Unsupported(f"{_where(path)}: `false` subschema is not supported")
    if not isinstance(node, dict):
        raise Unsupported(f"{_where(path)}: subschema must be an object or boolean")
    out = {}
    for key, value in node.items():
        here = path + [key]
        if key in SCHEMA_MAPS:
            if not isinstance(value, dict):
                raise Unsupported(f"{_where(here)}: must be an object")
            out[key] = {name: normalize(sub, here + [name]) for name, sub in value.items()}
        elif key in SCHEMA_VALUES:
            out[key] = normalize(value, here, allow_false=(key == "additionalProperties"))
        elif key in SCHEMA_LISTS:
            if not isinstance(value, list) or not value:
                raise Unsupported(f"{_where(here)}: must be a non-empty list")
            out[key] = [normalize(sub, here + [str(i)]) for i, sub in enumerate(value)]
        elif key in DATA_KEYWORDS:
            out[key] = json.loads(json.dumps(value))  # deep copy of data
        else:
            raise Unsupported(f"{_where(here)}: unsupported keyword")
    return out


def _children(node: dict):
    """Yield (key, rebuild) access to every direct subschema of a normalized node."""
    for key, value in node.items():
        if key in SCHEMA_MAPS:
            for name in value:
                yield value, name
        elif key in SCHEMA_VALUES and isinstance(value, dict):
            yield node, key
        elif key in SCHEMA_LISTS:
            for i in range(len(value)):
                yield value, i


def _map_schemas(node, fn):
    """Apply `fn` bottom-up to every subschema of a normalized schema (copying)."""
    if not isinstance(node, dict):
        return node
    node = json.loads(json.dumps(node))

    def visit(n):
        for container, key in list(_children(n)):
            container[key] = visit(container[key])
        return fn(n)

    return visit(node)


def cap_bounds(node, max_items: int, max_length: int):
    """Stage 2: lower large bounds on schema nodes; never raise one, never undercut a minimum."""
    caps = {"items": max_items, "length": max_length}

    def cap(n):
        for upper, lower, kind in BOUNDS:
            limit = caps[kind]
            if isinstance(n.get(lower), int) and n[lower] > limit:
                raise Unsupported(f"{lower}={n[lower]} exceeds the {kind} cap {limit}; profile would be unsatisfiable")
            if isinstance(n.get(upper), int):
                n[upper] = min(n[upper], limit)
            elif upper in n:
                raise Unsupported(f"{upper} must be an integer")
        return n

    return _map_schemas(node, cap)


def _merge(parent, branch, where: str):
    """Exact intersection of two property subschemas, or Unsupported."""
    if parent == {} or parent == branch:
        return branch
    if branch == {}:
        return parent
    if not isinstance(parent, dict) or not isinstance(branch, dict):
        raise Unsupported(f"{where}: cannot intersect {parent!r} and {branch!r}")
    if (APPLICATORS & set(parent)) or (APPLICATORS & set(branch)):
        raise Unsupported(f"{where}: conflicting parent/branch subschemas with applicators")
    merged = dict(parent)
    for key, value in branch.items():
        if key not in merged or merged[key] == value:
            merged[key] = value
        elif key == "enum" and isinstance(value, list) and isinstance(merged[key], list):
            common = [v for v in value if v in merged[key]]
            if not common:
                raise Unsupported(f"{where}: disjoint enums; unsatisfiable")
            merged[key] = common  # enum ∩ enum
        else:
            raise Unsupported(f"{where}: conflicting {key!r} ({merged[key]!r} vs {value!r})")
    if "const" in merged and "enum" in merged:
        if merged["const"] not in merged["enum"]:
            raise Unsupported(f"{where}: const {merged['const']!r} is not in enum; unsatisfiable")
        del merged["enum"]  # const ∈ enum: the intersection is the const
    return merged


# Keywords whose meaning depends on the parent's own `properties`; moving those
# properties into the branches would change what they accept.
PARENT_BLOCKERS = {"additionalProperties", "patternProperties", "unevaluatedProperties"}


def push_into_one_of(node):
    """Stage 3: push parent `required`/`properties` into each `oneOf` branch."""

    def push(n):
        if not isinstance(n.get("oneOf"), list) or not ("required" in n or "properties" in n):
            return n
        extra = set(n) & PARENT_BLOCKERS
        if extra:
            raise Unsupported(f"parent of oneOf has keywords that cannot be pushed down: {sorted(extra)}")
        parent_required = n.pop("required", [])
        parent_props = n.pop("properties", {})
        branches = []
        for i, branch in enumerate(n["oneOf"]):
            if not isinstance(branch, dict):
                raise Unsupported(f"oneOf/{i}: branch must be an object")
            branch = dict(branch)
            props = dict(parent_props)
            for key, value in branch.get("properties", {}).items():
                props[key] = _merge(props[key], value, f"oneOf/{i}/properties/{key}") if key in props else value
            branch["properties"] = props
            branch["required"] = sorted(set(parent_required) | set(branch.get("required", [])))
            branches.append(branch)
        n["oneOf"] = branches
        return n

    return _map_schemas(node, push)


def make_profile(schema, max_items: int = 8, max_length: int = 60, through: str = "oneof"):
    profile = normalize(schema)
    if through in ("caps", "oneof"):
        profile = cap_bounds(profile, max_items, max_length)
    if through == "oneof":
        profile = push_into_one_of(profile)
    return profile


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("schema")
    parser.add_argument("out")
    parser.add_argument("--max-items", type=int, default=8)
    parser.add_argument("--max-length", type=int, default=60)
    parser.add_argument("--through", choices=("true", "caps", "oneof"), default="oneof")
    args = parser.parse_args(argv[1:])
    with open(args.schema, encoding="utf-8") as handle:
        schema = json.load(handle)
    try:
        profile = make_profile(schema, args.max_items, args.max_length, args.through)
    except Unsupported as exc:
        print(f"unsupported schema: {exc}", file=sys.stderr)
        return 1
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(profile, handle, indent=1)
        handle.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
