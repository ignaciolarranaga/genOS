# ADR 0001 — Rust-first core, Android as first host

**Status:** proposed initial architecture (acceptance by maintainers as implementation begins).

## Context

genOS must evolve into an intent-centric, local-first software generation environment. A conventional Android implementation alone would couple the runtime to Android. Building a custom kernel immediately imposes enormous hardware/security/maintenance work before proving the central hypothesis.

## Decision

Use Rust for the portable runtime, app specification, compiler, policy, storage, model abstraction and orchestration. Kotlin/Compose is the initial host renderer and Android capabilities adapter. A small typed platform bridge handles lifecycle, rendering/inputs and permissions. Start as regular Android app; opt into HOME role later. Keep Linux/Android kernel and drivers trusted and stable; AOSP distribution is contingent on evidence. Start with a bounded declarative DSL, not arbitrary code or generated APKs. Evaluate general WebAssembly execution separately after threat modeling.

## Alternatives

- All Kotlin: quickest native UI and simple tooling; more Android coupling, less portable low-level core.
- All Rust including UI: portable potential; weaker immediate Android UI integration and more platform work.
- AOSP fork first: privileged customization but heavy ROM, device and update burden.
- Arbitrary generated code: expressive but unsafe and harder to verify; defer.

## Consequences

Rust-first improves portability and enables ownership/type checks, but Rust doesn't eliminate logic bugs, unsafe FFI, dependency risks or malicious behavior. Bridge adds complexity and device tests. Abstract inference backends may need Kotlin/native bindings. Developer environment must support Cargo and Android tooling. Verify real device throughput and compatibility before choosing model engine, FFI implementation or ROM strategy.
