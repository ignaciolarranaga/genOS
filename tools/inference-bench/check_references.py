#!/usr/bin/env python3
"""Reference-consistency *heuristic* for generated AppSpecs (GO-006).

This is not the compiler (GO-011) and does not decide validity. It reports
references that do not resolve within a schema-valid spec: unknown entities,
fields, state, screens or actions. Field references inside an action or
component are resolved against that element's entity. Elsewhere, an
`input`/`field` expression only needs the field to exist on *some* entity, so
the heuristic is lenient there. Standard library only.

Usage (outputs are local files saved with bench.py --save-outputs, never committed):
    python3 -I -B tools/inference-bench/check_references.py OUTPUT.txt [...]
Prints one JSON line per file: {"file", "parsed", "unresolved": [...]}.
"""

from __future__ import annotations

import json
import sys


def _ids(items) -> list[str]:
    if not isinstance(items, list):
        return []
    return [i["id"] for i in items if isinstance(i, dict) and isinstance(i.get("id"), str)]


def unresolved_references(spec: dict) -> list[str]:
    problems: list[str] = []
    entities = {
        e["id"]: set(_ids(e.get("fields")))
        for e in spec.get("entities") or []
        if isinstance(e, dict) and isinstance(e.get("id"), str)
    }
    all_fields = set().union(*entities.values()) if entities else set()
    states = set(_ids(spec.get("state")))
    screens = set(_ids(spec.get("screens")))
    actions = set(_ids(spec.get("actions")))

    def need(kind: str, value, known, where: str) -> None:
        if value not in known:
            problems.append(f"{where}: unknown {kind} {value!r}")

    def fields_of(entity):
        return entities.get(entity, set()) if isinstance(entity, str) else all_fields

    def expr(node, where: str, entity=None) -> None:
        if not isinstance(node, dict):
            return
        kind = node.get("kind")
        if kind == "state":
            need("state", node.get("id"), states, where)
        elif kind in ("input", "field"):
            need("field", node.get("field"), fields_of(entity) if entity in entities else all_fields, where)
        elif kind == "aggregate":
            need("entity", node.get("entity"), entities, where)
            if "field" in node:
                need("field", node["field"], fields_of(node.get("entity")), where)
            expr(node.get("where"), where, node.get("entity"))
        for key in ("left", "right", "operand", "cond", "then", "else"):
            expr(node.get(key), where, entity)

    for s_index, screen in enumerate(spec.get("screens") or []):
        for c_index, comp in enumerate(screen.get("components") or [] if isinstance(screen, dict) else []):
            if not isinstance(comp, dict):
                continue
            where = f"screens/{s_index}/components/{c_index}"
            entity = comp.get("entity")
            if comp.get("kind") in ("list", "form"):
                need("entity", entity, entities, where)
                for f in comp.get("fields") or []:
                    need("field", f, fields_of(entity), where)
            for a in comp.get("rowActions") or []:
                need("action", a, actions, where)
            if "action" in comp:
                need("action", comp["action"], actions, where)
            expr(comp.get("value"), where)

    for a_index, action in enumerate(spec.get("actions") or []):
        if not isinstance(action, dict):
            continue
        where = f"actions/{a_index}"
        entity = action.get("entity")
        op = action.get("op")
        expr(action.get("when"), where)
        if op in ("create", "update", "delete"):
            need("entity", entity, entities, where)
        if op in ("create", "update") and isinstance(action.get("values"), dict):
            for f, value in action["values"].items():
                need("field", f, fields_of(entity), where)
                expr(value, where, entity)
        elif op == "setState":
            need("state", action.get("state"), states, where)
            expr(action.get("value"), where)
        elif op == "navigate":
            need("screen", action.get("screen"), screens, where)
        elif op == "sequence":
            for step in action.get("steps") or []:
                need("action", step, actions, where)
    return problems


def main(argv: list[str]) -> int:
    sys.path.insert(0, __file__.rsplit("/", 1)[0])
    from bench import extract_json  # strict parser shared with the harness

    for path in argv[1:]:
        with open(path, encoding="utf-8") as handle:
            spec, parsed = extract_json(handle.read())
        problems = unresolved_references(spec) if parsed and isinstance(spec, dict) else None
        print(json.dumps({"file": path, "parsed": parsed, "unresolved": problems}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
