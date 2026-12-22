#!/usr/bin/env python3
"""Derive a llama.cpp-compatible *generation profile* from the AppSpec schema.

GO-006 findings with llama.cpp build 8680 (see docs/research/GO-006-local-inference.md):

1. Boolean subschemas (`"id": true`) are rejected by the JSON-schema → GBNF
   converter ("Unrecognized schema: true"). They become `{}`.
2. Large repetition bounds (maxItems 1000, maxLength 4096) make grammar parsing
   fail ("number of repetitions exceeds sane defaults"), and llama-completion
   then generated *unconstrained* output while still exiting 0. Bounds are
   capped (default 8 items, 60 characters) to keep the grammar small.
3. Parent-level `required`/`properties` next to `oneOf` are not applied to the
   branches, so constrained output omitted required keys such as `id`. They are
   pushed into every branch.

The profile is only a decoding aid. It is narrower than, or equal to, the real
schema for practical outputs. Every output must still be validated against the
full schema, the compiler and policy. Standard library only.

Usage:
    python3 -I -B tools/inference-bench/make_generation_schema.py SCHEMA OUT [--max-items 8] [--max-length 60]
"""

from __future__ import annotations

import argparse
import json
import sys


def replace_true(node):
    if isinstance(node, dict):
        return {k: ({} if v is True else replace_true(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [replace_true(v) for v in node]
    return node


def cap_bounds(node, max_items: int, max_length: int):
    if isinstance(node, list):
        return [cap_bounds(v, max_items, max_length) for v in node]
    if not isinstance(node, dict):
        return node
    node = {k: cap_bounds(v, max_items, max_length) for k, v in node.items()}
    for key, cap in (("maxItems", max_items), ("maxProperties", max_items), ("maxLength", max_length)):
        if isinstance(node.get(key), int):
            node[key] = min(node[key], cap)
    return node


def push_into_one_of(node):
    if isinstance(node, list):
        return [push_into_one_of(v) for v in node]
    if not isinstance(node, dict):
        return node
    node = {k: push_into_one_of(v) for k, v in node.items()}
    if isinstance(node.get("oneOf"), list) and ("required" in node or "properties" in node):
        parent_required = node.pop("required", [])
        parent_props = node.pop("properties", {})
        branches = []
        for branch in node["oneOf"]:
            branch = dict(branch)
            props = dict(parent_props)
            for key, value in branch.get("properties", {}).items():
                # An empty placeholder ({} from `true`) keeps the parent definition.
                if value != {} or key not in props:
                    props[key] = value
            branch["properties"] = props
            branch["required"] = sorted(set(parent_required) | set(branch.get("required", [])))
            branches.append(branch)
        node["oneOf"] = branches
    return node


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("schema")
    parser.add_argument("out")
    parser.add_argument("--max-items", type=int, default=8)
    parser.add_argument("--max-length", type=int, default=60)
    args = parser.parse_args(argv[1:])
    with open(args.schema, encoding="utf-8") as handle:
        schema = json.load(handle)
    profile = push_into_one_of(cap_bounds(replace_true(schema), args.max_items, args.max_length))
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(profile, handle, indent=1)
        handle.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
