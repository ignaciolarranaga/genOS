# AppSpec v0 — proposed contract

An AppSpec is a declarative program, not a UI mock. This document defines the first candidate contract for GO-002; names and exact syntax may change through reviewed schema/ADR changes. MVP has no arbitrary executable source, SQL, file system/network access or dynamic imports.

## Illustrative example

```json
{
  "schemaVersion": 0,
  "name": "Expense Log",
  "entities": [
    {
      "id": "expense",
      "fields": [
        {"id": "label", "type": "string", "required": true},
        {"id": "amountCents", "type": "integer", "required": true, "min": 0}
      ]
    }
  ],
  "screens": [
    {
      "id": "home",
      "components": [
        {"kind": "list", "entity": "expense", "fields": ["label", "amountCents"]},
        {"kind": "form", "entity": "expense", "action": "addExpense"}
      ]
    }
  ],
  "actions": [
    {"id": "addExpense", "op": "create", "entity": "expense",
      "values": {
        "label": {"kind": "input", "field": "label"},
        "amountCents": {"kind": "input", "field": "amountCents"}
      }
    }
  ],
  "capabilities": ["storage:self", "ui"]
}
```

The host assigns the authoritative app and record IDs. A candidate must never set its own trust scope or active revision. Render examples and fixtures are untrusted until compiled. Arithmetic for money uses integer minor units, with checked arithmetic and explicit rounding where relevant.

## Minimal primitives

- Scalar types: string, checked integer, boolean, date, enum. Optional fields and bounded relationships ("reference to entity") only with explicit constraints.
- UI: text, input, select, list, form, button, stat; screen navigation; typed input bindings and accessibility labels.
- Actions: create, update, delete, query, set state, navigate, conditional branch, transition. All actions take typed inputs and return typed results. Destructive operations confirmed via host UX where required.
- Expressions: literals, reference, input, comparison, arithmetic, boolean, bounded aggregation. No arbitrary eval, recursive user functions or unrestricted loops.
- Storage: query plans with validated filters/sorts and limits. Scope inferred from trusted host context. Explicit record identity, app-scoped only.
- Policy: only storage:self and ui. Unknown capabilities fail closed. No broad file, internet, contact, camera, microphone, location, payment, SMS or system access.
- Presentation: generic components and styles; no runtime domain-specific template for scoreboard/expenses. Reject unsupported behavior instead of fabricating success.

## Proposed limits (must be implemented and measured)

Maximum UTF-8 size 256KiB, nesting depth 32, max 50 screens, 100 entities, 1000 components, 1000 actions and 1000 evaluation steps per dispatch, configurable only by trusted runtime. Bound strings, list size, query count, returned rows and memory budgets. Define time/cancellation and quotas independently of these examples. Reject rather than truncate silently. Do not assume the JSON parser's default recursion limit is adequate.

## Evolution

Use immutable new revisions associated with an expected parent. Begin with complete new candidate spec plus explicit compatible migration plan; typed patch may come later. Additive optional fields allowed; required new fields require safe defaults/migration. Renames use explicit mapping. Type changes, deletions and destructive changes require explicit user approval, recovery plan and tests; unsupported changes rejected. Activate atomically after validation and stage preview. Never mutate the last accepted artifact in place.

## Required fixture categories

Valid CRUD app, valid state-machine scoreboard, duplicate IDs, unknown keys/types/operations, missing references, invalid input ranges, capability escalation, guessed cross-app ID, integer overflow, excessive nesting/size, incompatible migration and invalid expressions. Assertions distinguish syntactic validation, semantic validation, policy authorization and action execution.
