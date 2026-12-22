# Backlog — pick one task

This is the source of truth for initial scope. GitHub Issues may mirror tasks; do not duplicate work if an issue/PR already exists. A task is **ready** when all dependencies have been merged and relevant decisions are made. IDs are stable. Initial tasks can be implemented independently and reviewed in small PRs.

## Ready now — M0

| ID | Task | Dependencies | Acceptance criteria |
| --- | --- | --- | --- |
| GO-001 | Bootstrap portable Rust workspace | None | Cargo workspace with minimal app-spec crate, rust-toolchain decision, root .gitignore, lockfile and CI-compatible format/clippy/tests. No generated app/domain implementation. |
| GO-002 | Draft AppSpec JSON Schema + fixtures | None | docs/APP_SPEC.md contract refined; machine-readable versioned schema; at least 2 synthetic valid and 6 invalid fixtures; unknown field, invalid size, version, field type and reference examples clearly separated from semantic validation. No runtime dependency. |
| GO-003 | Android host/toolchain spike | None | Minimal Compose shell opens on emulator, Android min/target SDK and build prerequisites documented; no LLM, no app-specific templates. Record whether real device is available. |
| GO-004 | Threat model and abuse cases | None | Trust boundaries updated from SECURITY.md; ranked abuse cases and testable mitigations for injected specs, malicious PRs, FFI, data leakage, resource exhaustion and migration. |
| GO-005 | Golden eval dataset | None | 30 supported intents across >=5 synthetic domains + 10 adversarial/out-of-scope intents; independently checkable behavioral assertions, no personal data, documented scoring. |
| GO-006 | Local inference feasibility spike | None | Compare engines/models and licenses; air-gapped after provisioning, real device/host stats explicitly distinguished; measure structured output, latency, peak RAM and failures; no proprietary assets checked in. If device absent, document missing gate. |
| GO-007 | CI security hardening | None | Assess current read-only CI, add vetted dependency/secret/static analysis plan or implementation; pin actions, no secrets for PRs, no self-hosted runners for forks, document limitations and required branch settings. |

## M1 — runtime

| ID | Task | Dependencies | Acceptance criteria |
| --- | --- | --- | --- |
| GO-010 | Typed AppSpec Rust parser | GO-001, GO-002 | serde structs/enums; schema version and unknown field rejection; size/depth limits; deterministic parse errors; happy/negative fixtures. |
| GO-011 | Semantic compiler and typed IR | GO-010 | Resolve symbols, validate types/references/operation signatures/capability declarations; stable errors; no effects; adversarial tests. |
| GO-012 | Policy and quotas | GO-010, GO-004 | Deny-by-default policy, trusted app identity, allow own scoped storage and UI only; bounded limits; denied action tests. |
| GO-013 | Scoped in-memory store + traits | GO-010, GO-012 | Atomic CRUD/query, app scoping, validated fields and query AST, no arbitrary SQL; cross-app read/write/delete denial. |
| GO-014 | Action interpreter | GO-011, GO-012, GO-013 | Bounded expressions, arithmetic, conditions, actions, events, transaction rollback, deterministic outcomes; no arbitrary execution. |
| GO-015 | SQLite persistence adapter | GO-013 | Parameterized statements, durable storage, transaction semantics, process restart test, namespace isolation, malicious values stored as data. |
| GO-016 | FFI protocol and smoke test | GO-001, GO-003, GO-010 | Decide JNI/UniFFI in ADR, versioned messages, safe ownership/error/cancellation, no panic across boundary; host renders core result. |
| GO-017 | Compose generic renderer | GO-003, GO-010, GO-016 | Accessible forms, buttons, lists, stats, state bindings and navigation; dispatch typed action IDs; invalid plan rejected at core; no domain templates. |
| GO-018 | End-to-end manual specs | GO-014, GO-015, GO-017 | Two independent manually authored specs: expenses and sports scoring. Correct totals/score transitions, CRUD, reboot persistence; test reports. |

## M2 — local generation

| ID | Task | Dependencies | Acceptance criteria |
| --- | --- | --- | --- |
| GO-020 | LlmEngine contract and fake | GO-001 | Model adapter trait with bounded streaming/response, cancellation and typed errors, deterministic fake for tests. |
| GO-021 | First real local engine adapter | GO-006, GO-020 | Chosen engine integrates with reference host, model license and checksum documented, offline provisioning test, no network fallback. |
| GO-022 | Generation orchestrator | GO-011, GO-020, GO-012 | Versioned prompt, constrained context, two attempts max, schema/semantic validation, typed failure and cancellation; tests use fake. |
| GO-023 | Preview and activation registry | GO-014, GO-015, GO-022 | Stage immutable compiled artifact; explicit accept; atomic activate; crash recovery; activate only verified artifact. |
| GO-024 | Shell generation experience | GO-017, GO-023 | Intent input, progress/cancel, preview, errors, apps catalog, reopen accepted app without LLM. |
| GO-025 | Golden functional runner | GO-005, GO-018, GO-022 | Replay stored outputs through compiler/runtime; independently test behavior; versioned provenance and baseline report. |
| GO-026 | Real local demo | GO-021, GO-024, GO-025 | Generate both supported domains from intent with no domain template, mode airplane after provisioning, record latency/model/device and behavior. |

## M3 — evolution

| ID | Task | Dependencies | Acceptance criteria |
| --- | --- | --- | --- |
| GO-030 | Patch contract and compatibility | GO-010, GO-023 | Immutable parent version, validated full replacement or typed patch; no arbitrary effects; reject stale parents. |
| GO-031 | Transactional migration | GO-015, GO-030 | Additive migration and preservation tests, injected interruption rollback, destructive change confirmation or rejection. |
| GO-032 | Revision history + safe rollback | GO-031 | Active pointer rollback; incompatible data change handled without silent data loss; safe mode when artifact broken. |
| GO-033 | Edit-by-intent demo | GO-026, GO-032 | Add serve/tie-break tracking from intent while preserving previous match records; tests prove correctness. |

## M4 — alpha

| ID | Task | Dependencies | Acceptance criteria |
| --- | --- | --- | --- |
| GO-040 | Adversarial tests/fuzzing | GO-004, GO-014, GO-031 | Malformed input, import/prompt injection, quotas, permission denial, cross-app access, rollback, FFI boundaries; no critical/high findings. |
| GO-041 | Export/delete/recovery UX | GO-032 | Explicit scope, user confirmation and restart recovery; no unrelated data removal. |
| GO-042 | Physical device benchmark | GO-026, GO-033 | Repeatable metrics and thermal/memory/latency profile, p50/p95, model hash, offline validation. |
| GO-043 | Alpha release review | GO-040, GO-041, GO-042 | Evals threshold report, license inventory, documented security limits, reproducible APK build, independent human release approval. |

Future epics: Android HOME role; capability consent broker; sensors; explicit cross-app communication; optional Wasm sandbox research; other hosts; AOSP distribution. Propose separate ADRs before implementing them.

When a task has multiple unrelated concerns, split it instead of increasing PR size. Do not mark completed until its PR is merged and evidence is recorded.
