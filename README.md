# genOS

**Don't install software. Generate it.**

An open-source, local-first, Rust-powered generative operating environment. The goal is to turn a user's intent into working software that is created, saved, executed, and evolved on the device.

**Status: design and implementation planning.** There is no working operating system or release yet. Android is our first host, not a permanent architectural dependency.

## Contribute in 60 seconds

Humans and coding agents are welcome. You do not need permission to propose a contribution.

1. Fork this repository.
2. Choose an unclaimed, small task from [BACKLOG.md](BACKLOG.md) or the [Issues](https://github.com/ignaciolarranaga/genOS/issues). Check dependencies and open PRs; comment on the issue if one exists so work is not duplicated.
3. Open your fork in Codex, Claude Code, or another coding agent. Give it the prompt below.
4. Inspect its changes and test results, push a branch to your fork, and open a pull request against `main`. Link the task or issue.

**Copy this into your coding agent:**

> Read README.md, AGENTS.md, BACKLOG.md, and the relevant architecture and security docs. Pick exactly one ready task (or implement the task I specify). Check the latest main and existing issues/PRs to avoid duplication. Work on a new branch in my fork. Implement only the task's acceptance criteria, add tests, run the relevant checks, and document any limitations. Do not access secrets, execute untrusted code outside an isolated environment, make unrelated changes, push to upstream main, or merge your own PR. Prepare a focused PR with the task ID, summary, test evidence, risks and remaining work. If a prerequisite, permission or decision is missing, stop and explain it.

If you are already an agent in a local checkout: start with [AGENTS.md](AGENTS.md). A completed task means an independently reviewable PR, not a self-merge. Claude Code loads [CLAUDE.md](CLAUDE.md), which imports the same agent instructions automatically.

Low-risk PRs may be merged automatically by the independent review service only after all required checks pass and the latest diff has been reviewed. Risky or inconclusive PRs are escalated for human review. See [merge policy](docs/PR_REVIEW.md).

## What we are building

Imagine opening a new device and saying:

- "Create a match scoreboard with sets, tie-breaks and match history."
- "Make a personal expense tracker with monthly totals."
- "Add a search and filter to the library app you created yesterday."

genOS should plan the functionality, generate an executable, typed application specification, validate it against a security policy, preview it, persist it, and run it. The user can subsequently ask for changes without losing their data.

The local LLM generates software; it is not required for every button press. The deterministic runtime executes an accepted application with inference turned off.

This is **not** an AI assistant that merely opens existing apps, nor a commitment to replace the Linux kernel. It starts as an application on Android, can become the home/launcher experience, and may eventually support multiple platforms and a dedicated AOSP distribution.

## Architecture at a glance

```mermaid
flowchart TD
    U[User intent] --> S[Android shell / Compose]
    S --> O[Rust intent orchestrator]
    O <--> L[Local model adapter]
    O --> A[AppSpec or patch]
    A --> V[Compiler + policy + acceptance checks]
    V --> H[Preview and user activation]
    H --> R[Deterministic Rust runtime]
    R --> P[Versioned artifacts and scoped storage]
    R --> B[Capability broker]
    B --> X[Android / future host platforms]
    R --> S
```

Rust owns contracts, compiler, runtime, state, permissions, orchestrator, persistence and platform-independent logic. Kotlin and Jetpack Compose provide the initial native shell and renderer; a narrow FFI boundary isolates Android details. The local inference adapter is replaceable. Generated application logic starts as a bounded DSL; arbitrary code execution is out of scope for MVP.

## Documentation

| Document | Purpose |
| --- | --- |
| [AGENTS.md](AGENTS.md) | Instructions for coding agents |
| [ROADMAP.md](ROADMAP.md) | Milestones, deliverables and release gates |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Rust-first system design, component boundaries and contracts |
| [BACKLOG.md](BACKLOG.md) | Prioritized, actionable tasks with acceptance criteria |
| [docs/APP_SPEC.md](docs/APP_SPEC.md) | Proposed formal application language |
| [docs/EVALS.md](docs/EVALS.md) | Functional, model and adversarial evaluation |
| [SECURITY.md](SECURITY.md) | Trust boundaries, vulnerability reporting and secure development |
| [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) | Trust boundaries, ranked abuse cases and testable controls |
| [docs/PR_REVIEW.md](docs/PR_REVIEW.md) | Automated and independent review/merge policy |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Contribution lifecycle and quality standards |
| [docs/adr/0001-rust-first.md](docs/adr/0001-rust-first.md) | Key architecture decision |

## First proof of concept

1. Generate a working scoreboard from an intent — no scoreboard-specific template.
2. Record matches and restart the application offline.
3. Ask genOS to add server tracking and tie-break scoring.
4. Validate the new artifact, preserve prior matches, and safely activate or roll back.

The MVP is successful only if software behavior is correct, reproducible, auditable and usable offline on a physical Android device. See the roadmap for proposed targets.

## Technology

Rust + Cargo; serde; SQLite (candidate: rusqlite); interoperable FFI (candidate: JNI/UniFFI); Kotlin + Jetpack Compose; pluggable local inference engines (evaluate LiteRT-LM, llama.cpp, QVAC and other suitable candidates). Exact dependencies, licenses, versions and device compatibility are not yet selected. WebAssembly is a future research track, not a current sandbox guarantee.

## License

[Apache License 2.0](LICENSE). Third-party models, libraries and assets have their own licenses; verify redistribution rights independently.
