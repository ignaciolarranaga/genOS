# AppSpec v0 — proposed contract

An AppSpec is a declarative program, not a UI mock. This document defines the first candidate contract for GO-002; names and exact syntax may change through reviewed schema/ADR changes. MVP has no arbitrary executable source, SQL, file system/network access or dynamic imports.

The machine-readable v0 contract is [schemas/appspec-v0.schema.json](../schemas/appspec-v0.schema.json) (JSON Schema 2020-12). Fixtures live in [evals/fixtures/appspec/v0/](../evals/fixtures/appspec/v0/). The prose below explains the contract; if the two disagree, treat it as a bug and fix one of them in a reviewed PR.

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

## v0 schema decisions

The schema implements a deliberately small subset of the primitives above. Anything not listed is rejected as an unknown key, kind or operation.

- **Fields:** `string` (`maxLength` ≤ 4096), `integer` (`min`/`max`), `boolean`, `date` (`YYYY-MM-DD`), `enum` (closed `values` list, required), `reference` (target `entity`, required). Type-specific keys are only allowed on their own type.
- **App state:** optional `state` variables (`integer`, `boolean`, `string`, `enum`) with a mandatory `initial` value. They give state machines such as scoreboards something to hold without a hidden domain template.
- **Components:** `text`, `list` (with `fields`, `limit` ≤ 500 and up to 4 `rowActions`), `form` (bound to one entity and one action; it renders inputs for the entity's fields or the listed subset), `button` and `stat` (shows an expression). Standalone `input`/`select` components are deferred: forms derive inputs from typed fields.
- **Actions:** `create`, `update` and `delete` (the last two act on the record the user selected; the host supplies its identity, and specs never contain record IDs), `setState`, `navigate` and `sequence`. `delete` must carry `"confirm": true` so the host shows its own confirmation text. A query operation and typed patches are deferred.
- **Guards:** every action may have a `when` expression. If a guard is false on a user-dispatched action, the dispatch is rejected with no state change. Inside a `sequence`, a false guard skips that step. A `sequence` runs its steps as one transaction, and a failure anywhere rolls all of them back.
- **Expressions:** `literal`, `input` (form value), `field` (selected record), `state`, `binary` (`add sub mul div mod eq ne lt le gt ge and or`), `not`, `if` and `aggregate` (`count sum min max` over one entity, with an optional equality `where`). Integer literals are limited to ±(2^53−1) so every JSON parser reads them exactly. Runtime arithmetic is checked: overflow or division by zero is an execution error that rolls the action back.
- **Identifiers:** `^[a-z][A-Za-z0-9]{0,63}$`. They are spec-local names only, never app, record or host identities.
- **Capabilities:** at most `storage:self` and `ui`. Any other string fails at the schema layer.

## Validation layers

Each layer must reject before the next runs. Errors carry a stable code and a JSON-pointer path, never echoed user data.

| Layer | Enforced by | Examples | Fixture folder |
| --- | --- | --- | --- |
| 1. Limits | Trusted parser, *before or while* parsing (GO-010) | 256 KiB byte limit, nesting depth 32, total component count across screens | `invalid-limits/` |
| 2. Schema (syntactic) | JSON Schema / typed serde structs (GO-010) | unknown keys, kinds and operations, unsupported version, wrong scalar type, per-array count limits, identifier pattern, literal range | `invalid-schema/` |
| 3. Semantic | Compiler (GO-011) | duplicate IDs, unknown references, type mismatches, `min > max`, initial value outside range, recursive sequences, storage used without declaring `storage:self` | `invalid-semantic/` |
| 4. Policy | Policy module (GO-012) | host allowlist applied regardless of declaration; quotas | — (needs host context) |
| 5. Execution | Interpreter (GO-014) | guard false, checked overflow, step budget, constraint violation on input | — (behavioral; see evals/datasets) |

Passing the schema is necessary but not sufficient. The fixture checker asserts that every semantic and limits fixture is **schema-valid**, which proves those rules cannot be left to the schema.

## Fixtures (v0)

`evals/fixtures/appspec/v0/expectations.json` lists every fixture with its layer and expected failure. Schema fixtures record the JSON-pointer `instancePath` and the schema `keyword`. Semantic and limits fixtures record a *proposed* stable error code (for example `E_UNKNOWN_REFERENCE`), which GO-010 and GO-011 should adopt or rename in a reviewed change.

- **Valid (2):** `expense-log` (CRUD, enum categories, totals with a filtered aggregate, row edit/delete) and `table-tennis` (state machine: first to 11, win by 2, guarded transitions, saved match history, navigation).
- **Schema-invalid (13):** unknown root key (self-assigned app ID), unsupported version, capability escalation, unknown field type, unknown operation, unknown expression kind (`eval`), too many screens, name too long, integer literal out of range, delete without confirm, path-like identifier, missing capabilities, enum without values.
- **Semantic-invalid (12):** duplicate entity ID, duplicate action ID, missing entity, action and field references, type mismatch, invalid range, arithmetic on a boolean, unknown state, recursive sequence, storage without `storage:self`, initial value outside range.
- **Limits (1):** expression nested 40 levels deep. Fixtures over 256 KiB are not committed; GO-010 tests should generate them at test time.

`behavior.json` holds behavioral regression scenarios for the valid fixtures, given as dispatch sequences with expected rejections, state and record counts. The interpreter (GO-014) must execute them. Until then, the checker replays them through a small reference simulator, which is a test oracle for the fixture subset and not the runtime. Before evaluating anything, `manifest_checks.py` (stdlib, with unit tests) validates both manifests. It checks exact keys per layer, unique fixtures and scenario IDs, and that scenarios reference only listed valid fixtures and actions, state and entities that exist. It also requires at least one assertion per scenario, every guarded valid fixture to be covered, and at least one rejection scenario. A malformed manifest fails closed. The simulator verifies only the documented dispatch subset. It does **not** establish the interpreter's transactional rollback, checked arithmetic, step budgets or policy and data isolation, so the GO-014 runtime tests remain required. The checker also lints valid fixtures: a `sequence` that contains a guarded step must carry its own guard, so a dispatch while the guard is false cannot run part of the transaction.

Run the checks. `jsonschema` is a development/CI-only dependency, pinned by hash to pure-Python wheels. CI runs the same commands in `.github/workflows/appspec-fixtures.yml`:

```sh
python3 -m venv /tmp/genos-venv
/tmp/genos-venv/bin/python -m pip install --require-hashes --no-deps --only-binary=:all: -r evals/fixtures/appspec/requirements-dev.txt
/tmp/genos-venv/bin/python -I -B evals/fixtures/appspec/check_schema_fixtures.py
```

Required categories not covered yet: a guessed cross-app record ID cannot be expressed in v0, because specs have no record- or app-ID fields and the unknown-key fixture covers an attempt to add one, so it needs a runtime test (GO-013). Incompatible migration needs the patch contract (GO-030).
