# Architecture — proposed v0.1

## Objectives and explicit non-goals

- A model creates software from intent, rather than routing to predetermined domain apps.
- A deterministic, bounded execution plane runs accepted software independently of inference.
- A generic artifact format supports UI, persistence, queries, expressions and state-machine behavior; domain-specific scoring or expense templates are not baked in.
- Enable safe incremental evolution and rollback while respecting user-owned data.
- Android is host 1. Keep the domain portable for potential desktop/Linux hosts.

MVP excludes arbitrary native/JavaScript/Wasm execution, generated APKs, network and sensitive Android capabilities, kernel modifications, self-modifying security policy, distributed app sharing and general-purpose agent loops.

## Layer model

| Plane | Modules | Responsibility |
| --- | --- | --- |
| Control | orchestrator, inference, policy, evals | Intent → candidate spec/patch, verification, bounded repair, staged approval |
| Execution | app-spec, compiler, runtime, storage | Validate and compile bounded programs; deterministic UI/action/state/data |
| Host | platform, android-bridge, android shell | Native renderer/input, lifecycle, platform requests and permissions |
| Trust | policy, capability broker, artifact registry | Fail-closed authorization, quotas, provenance, versions and recovery |

The model and generated app have no authority to grant capabilities or alter the trusted runtime. All inputs, imported data, model responses and legacy artifact versions are untrusted. The host supplies an immutable application identity and trusted request context; model-supplied IDs cannot establish authority.

```mermaid
sequenceDiagram
    actor User
    participant Shell
    participant Orchestrator
    participant LLM as Local LLM
    participant Compiler
    participant Registry
    participant Runtime
    User->>Shell: Request application or change
    Shell->>Orchestrator: Intent and app-scoped context
    Orchestrator->>LLM: Schema, policy summary and intent
    LLM-->>Orchestrator: Candidate spec or patch
    Orchestrator->>Compiler: Untrusted candidate
    Compiler-->>Orchestrator: Validated plan or typed errors
    Orchestrator-->>Shell: Preview and migration intent
    User->>Shell: Accept
    Shell->>Registry: Stage verified artifact
    Registry->>Registry: Transactional migration and activation
    Registry-->>Runtime: Active artifact
    Runtime-->>Shell: View model and actions
    Note over Runtime,Shell: Ordinary interaction does not invoke LLM
```

## Repository layout (proposed)

```
Cargo.toml
Cargo.lock
crates/
  app-spec/         # serde contracts, schema versioning
  compiler/         # typed IR, errors, reference checks
  runtime/          # deterministic action interpreter
  policy/           # capabilities, resource budgets, trust boundaries
  storage/          # transaction and scoped repository traits + SQLite
  registry/         # immutable artifacts and activation
  inference/        # engine trait + deterministic fake
  orchestrator/     # generation, cancellation, repair and approval
  platform/         # portable host contracts
  android-bridge/   # JNI or generated FFI after spike
android/
  app/              # Compose shell, renderer and Android adapters
evals/
  datasets/         # versioned synthetic tasks + expected assertions
  fixtures/         # valid/invalid/adversarial specs
docs/
  adr/
```

Start with fewer crates if boundaries remain clean. Dependencies point inward: compiler/runtime depend on app-spec and domain traits; platform adapters depend on core, never the reverse. Prefer typed errors and immutable outputs; use dependency injection for clock, randomness, inference and persistence. Avoid premature distributed services.

## Contract and compiler

The artifact is a versioned AppSpec. See docs/APP_SPEC.md. Parse with size/depth limits, reject unknown operations and unsupported versions, perform semantic validation (types, duplicate identifiers, references, action signatures, permission requests, migration compatibility), and compile into an immutable typed plan. Schema validation alone is insufficient. Reject invalid candidates with structured diagnostics. Repair at most once (two generation attempts total), then surface failure or offer an explicit retry.

Compiler must not perform filesystem, network or data writes. Test it with arbitrary and malformed input, bounded recursion, integer overflow and stable error codes. The execution plane accepts only a validated plan with trusted provenance; loading any persisted/reserialized artifact requires validation again.

## Deterministic UI and interpreter

Represent the current screen as a typed view model and allowed actions; Compose renders standard accessible components and dispatches events by action ID and typed payload. Recompute derived state on deterministic execution. A bounded expression AST replaces source-language eval. No unrestricted loops, shell, dynamic imports, browser bridges or SQL strings. Step/depth/time quotas are enforced by the interpreter. Errors roll back all action side effects.

A narrow FFI surface should expose versioned request/response messages, immutable view models, cancellation and event streams. Never share raw memory ownership ambiguously. Do not block Android UI thread on inference or storage. Test adapter behavior separately from core; handle device rotation and process death.

## Persistence, versioning and migration

Candidate: SQLite with one trusted broker imposing application identity; dynamic typed records keyed by app_id/entity_id/record_id. Use parameterized queries and validated typed query plans. Data access is scoped by host session, never by a user-supplied ID. No direct SQL escapes. Test cross-app reads, writes, deletes, joins and guessed IDs.

Artifacts are immutable, content-addressed where practical, with app ID, spec schema version, parent revision, provenance, model/prompt fingerprints and timestamps. Maintain accepted active pointer and staging records. Use transactions to apply additive migration and switch revision. Validate old artifact and new migration before committing. Interruptions leave old revision active. Destructive changes require explicit confirmation and a recovery strategy. Roll back app artifacts without silently rolling back later user data; incompatible rollback is blocked or guided through a reviewed migration. Provide export and delete with clear scope.

## Inference

LlmEngine is an asynchronous, cancelable adapter with capabilities metadata, streaming where supported, structured response boundaries, token budgets, and errors. Keep model weights provisioned locally with explicit consent and license/hash checks; offline inference after provisioning is mandatory. Benchmark candidates against representative structured generation instead of assuming a particular engine or model works on all devices.

The Rust orchestrator uses the adapter, one versioned prompt and bounded context containing the current app, user intent and relevant allowed schema. Do not include unrelated data, secrets or raw imported instructions. Never interpret arbitrary model tool calls as permissions. No automatic cloud fallback. GPU/NPU integration is behind platform-specific adapters. Candidate Android engines include LiteRT-LM, which has Kotlin integration, llama.cpp and QVAC subject to license/binding/device testing.

## Policy / capability broker

Default deny. For v0, own-app storage and UI are capabilities enforced by the host. All other operations are rejected. A future broker might expose narrow, typed, versioned APIs for sensors, notifications, media, and network only with per-app, revocable, user-mediated consent. Permission cannot be granted from model output. Maintain redacted audit metadata, quotas, cancellation and a safe shell mode. Design cross-app sharing as explicit, consent-based communication, not unrestricted memory access.

## Future runtime research

Wasm may support more general generated logic if an interpreter/runtime can enforce memory, time/fuel, host imports, no default networking and isolation on Android. It is not automatically a secure sandbox. Before adoption: threat model, isolation escape tests, dependency review, Android deployment and performance benchmark, and a new ADR. Arbitrary generated Rust/Dex/native code remains outside MVP.

## Decisions and references

- [ADR 0001: Rust-first, Android host](docs/adr/0001-rust-first.md)
- [AOSP Rust support](https://source.android.com/docs/setup/build/rust/building-rust-modules/overview)
- [Android architecture](https://source.android.com/docs/core/architecture)
- [Jetpack Compose](https://developer.android.com/develop/ui/compose)
- [LiteRT-LM Kotlin API](https://github.com/google-ai-edge/LiteRT-LM/blob/main/docs/api/kotlin/getting_started.md)
- [Android application sandbox](https://source.android.com/docs/security/app-sandbox)
