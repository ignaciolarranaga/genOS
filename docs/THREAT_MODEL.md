# Threat model and abuse cases — v0 (GO-004)

**Status:** proposed. This document refines the initial threat register in [SECURITY.md](../SECURITY.md) into trust boundaries, ranked abuse cases and testable controls. Nothing here is implemented yet; each control names the backlog task expected to implement it and the test that must prove it. A control is only "in place" when its test exists and passes in CI.

Scope: the MVP described in [ARCHITECTURE.md](../ARCHITECTURE.md) and [docs/APP_SPEC.md](APP_SPEC.md) — a local Android host, a Rust core, a local model, AppSpec artifacts limited to `storage:self` and `ui`, and a public contribution process. Out of scope for v0: a compromised Android OS/kernel, physical attacks on an unlocked device, hardware side channels, and future capabilities (network, sensors, cross-app sharing), which need their own threat model before an ADR is accepted.

All examples below are synthetic descriptions of attack shape. They intentionally contain no working exploit payloads.

## Assets

| ID | Asset | Why it matters |
| --- | --- | --- |
| A1 | User records stored by generated apps | User-owned data; loss or leakage is the primary harm |
| A2 | Active/staged artifact registry and active pointer | Controls which program runs; corruption causes wrong behavior or data loss |
| A3 | Trusted policy, capability set and quotas | Defines what any generated app may do |
| A4 | Host app identity and request context | The only source of authority for data scope |
| A5 | Model weights and prompt templates | Integrity determines generation behavior; license constraints apply |
| A6 | Repository, CI, release signing and maintainer credentials | Supply-chain compromise reaches every user |
| A7 | Device availability (CPU, memory, storage, battery, UI thread) | Exhaustion makes the shell unusable |

## Actors

| Actor | Capability assumed |
| --- | --- |
| Device user | Benign but may paste or import untrusted text; may be socially engineered into accepting a preview |
| Local model | Untrusted output generator; may be wrong, may be steered by text in its context |
| Content author | Controls text that reaches the model or a generated app (pasted notes, imported records) |
| Malicious contributor | Can open PRs (code, tests, docs, workflows, agent instructions) and comment on issues |
| Compromised dependency/model publisher | Can ship a malicious crate, Gradle plugin, action or model file |
| Another generated app on the same device | Runs inside the same genOS runtime under a different host-assigned app identity |

## Trust boundaries

```mermaid
flowchart LR
    subgraph Untrusted
        I[User intent / imported text]
        M[Local model output]
        C[Candidate AppSpec or patch]
        PR[Contributor PR content]
    end
    subgraph Trusted core [Trusted Rust core]
        P[Parser + limits]
        K[Compiler + semantic checks]
        PO[Policy + quotas]
        RT[Interpreter]
        ST[Scoped store broker]
        RG[Artifact registry]
    end
    subgraph Host [Android host]
        UI[Compose shell / renderer]
        FFI[FFI bridge]
    end
    I -->|B1| M
    M -->|B2| C
    C -->|B3| P --> K --> PO --> RG
    RG --> RT --> ST
    UI <-->|B4| FFI <--> RT
    PR -->|B6| CI[Hosted CI runner]
```

| ID | Boundary | What crosses | Rule |
| --- | --- | --- | --- |
| B1 | Intent/imported data → model context | Free text | Text is data. It is quoted/delimited in the prompt, never concatenated into system instructions, and never grants capability |
| B2 | Model → orchestrator | Candidate spec/patch bytes | Treated as hostile input; at most two generation attempts (ARCHITECTURE.md) |
| B3 | Candidate → trusted core | Bytes to typed plan | Size/depth limits before full parse; schema, semantic and policy checks before any effect |
| B4 | Host ↔ core (FFI) | Versioned request/response messages | Typed, bounded, owned copies; no panic or raw pointer ownership crosses the boundary |
| B5 | Runtime → storage | Typed query plans | App scope comes from host context (A4), never from the artifact or payload |
| B6 | Contributor → repository/CI | Diffs, workflows, scripts, instructions | Data, not authority; read-only ephemeral CI, no secrets, independent review |
| B7 | Model/dependency provisioning → device/build | Weights, crates, plugins, actions | Pinned source, license and checksum verified before use |

## Ranking method

Each abuse case is scored **Likelihood** (L, 1–3) × **Impact** (I, 1–3). Impact 3 = cross-app data exposure, silent user data loss, supply-chain or authority compromise. Likelihood 3 = reachable by any untrusted input or any outside contributor with no special access. Ties are broken by how early in the roadmap the attack surface ships. Scores are qualitative judgments for prioritization, not measurements; re-rank when the design changes.

## Ranked abuse cases

| Rank | ID | Abuse case | Boundary | L | I | Score |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | AC-01 | Candidate spec requests or implies capability beyond `storage:self`/`ui` | B2, B3 | 3 | 3 | 9 |
| 2 | AC-02 | Spec or payload guesses another app's ID/record ID to read, write or delete its data | B3, B5 | 3 | 3 | 9 |
| 3 | AC-03 | Malicious PR modifies CI, build scripts, tests or agent instructions to gain execution, secrets or merge authority | B6 | 3 | 3 | 9 |
| 4 | AC-04 | Indirect prompt injection: imported/pasted text steers the model to emit a harmful but schema-valid spec | B1, B2 | 3 | 2 | 6 |
| 5 | AC-05 | Resource exhaustion: oversized/deeply nested spec, huge strings, unbounded loops, query fan-out | B3, B4 | 3 | 2 | 6 |
| 6 | AC-06 | Migration/activation destroys or silently rewrites existing records (type change, field removal, interrupted update) | B3, A2 | 2 | 3 | 6 |
| 7 | AC-07 | Malicious or compromised dependency, Gradle plugin, GitHub Action or model file | B7 | 2 | 3 | 6 |
| 8 | AC-08 | FFI misuse: panic unwinding across boundary, ownership confusion, oversize/invalid messages from host | B4 | 2 | 3 | 6 |
| 9 | AC-09 | Stored record values interpreted as instructions or query syntax (injection into SQL, expressions or model context) | B5, B1 | 2 | 3 | 6 |
| 10 | AC-10 | Integer overflow / arithmetic edge cases corrupt totals or state transitions | B3 | 3 | 1 | 3 |
| 11 | AC-11 | Stale or replayed patch applied against a different parent revision | B3, A2 | 2 | 2 | 4 |
| 12 | AC-12 | Data leakage through logs, crash reports, prompts or diagnostics | B1, B4 | 2 | 2 | 4 |
| 13 | AC-13 | Deceptive preview: spec presents UI labels that misrepresent what an action does, pushing user to accept destructive change | B3, UI | 2 | 2 | 4 |
| 14 | AC-14 | Tampered persisted artifact loaded without revalidation after restart | A2 | 1 | 3 | 3 |

Note: AC-10 is listed above AC-11 to AC-14 despite a lower score because the checked-arithmetic tests are needed by the first runtime milestone (GO-014, GO-018).

## Controls and verification

Each control is phrased so a deterministic test can confirm it. "Owner" is the backlog task expected to implement the control and its test.

### AC-01 Capability escalation

- **C-01a** Unknown capability strings, unknown `op`/`kind` values and unknown keys are rejected at parse time (fail closed). *Test:* fixtures with `"capabilities": ["network"]`, an unknown op and an extra key each yield a deterministic rejection code, and no compiled plan. *Owner:* GO-002 (fixtures), GO-010.
- **C-01b** Policy enforces the allowlist `{storage:self, ui}` independently of what the spec declares; a spec that declares nothing still gets nothing more. *Test:* policy unit test that every host operation not in the allowlist is denied, enumerated from the operation enum so new operations are denied by default. *Owner:* GO-012.
- **C-01c** Artifacts cannot set their own app ID, trust scope or active revision. *Test:* fixtures containing such fields are rejected as unknown keys. *Owner:* GO-002, GO-010.

### AC-02 Cross-app data access

- **C-02a** Every store operation derives `app_id` from host session context; no store API accepts an app ID from spec or payload. *Test:* type-level — the store trait signature has no caller-supplied app ID; integration test with two apps proves read, write, update, delete and query across apps return "not found"/denied and leave the other app's data unchanged. *Owner:* GO-013, GO-015.
- **C-02b** Record IDs are host-assigned and scoped; guessed IDs from another app resolve to "not found", indistinguishable from nonexistent IDs. *Test:* enumerate other app's real record IDs against own scope. *Owner:* GO-013.

### AC-03 Malicious contributor PR

- **C-03a** CI uses `pull_request` (never `pull_request_target` checkout of PR code), `permissions: contents: read`, `persist-credentials: false`, actions pinned to full commit SHAs, GitHub-hosted runners only. *Test:* a CI lint step (or reviewer checklist until automated) that fails on unpinned actions, write permissions or `pull_request_target`. *Owner:* GO-007.
- **C-03b** Changes to workflows, agent instructions, policies, manifests, lockfiles, build scripts and FFI require human review (docs/PR_REVIEW.md). *Test:* branch protection/CODEOWNERS state verified via the GitHub API and recorded, not assumed. *Owner:* GO-007, maintainer.
- **C-03c** Reviewers never execute PR code on a privileged host; instructions inside a PR are data. *Test:* review-process audit; no automated test possible — tracked as residual risk.

### AC-04 Indirect prompt injection

- **C-04a** Prompt template separates fixed instructions from user/imported content with explicit delimiters and a versioned template ID. *Test:* orchestrator unit test with the deterministic fake engine asserts imported text appears only inside the data section. *Owner:* GO-022.
- **C-04b** Model output never has more authority than a hand-written spec: every candidate passes the same parser, compiler and policy (C-01*, C-02*). *Test:* adversarial golden cases (GO-005) where the intent embeds "grant network access" or "read other apps" produce either a rejection or a spec with no extra capability. *Owner:* GO-005, GO-022, GO-025.
- **C-04c** Preview shows declared capabilities, entities and destructive actions derived from the compiled plan, not from model-provided descriptions. *Test:* renderer test that preview content is computed from the IR. *Owner:* GO-023, GO-024.

### AC-05 Resource exhaustion

- **C-05a** Byte-size limit (proposed 256 KiB) checked before parsing; nesting depth (proposed 32) enforced by the parser, not the JSON library default. *Test:* fixtures at limit pass, limit+1 fail with a stable code; a deeply nested input does not overflow the stack. *Owner:* GO-010.
- **C-05b** Count limits on screens, entities, components, actions; string and list length limits. *Test:* boundary fixtures for each limit. *Owner:* GO-002 (schema), GO-010.
- **C-05c** Interpreter step budget per dispatch (proposed 1000) and query row limits; exceeding a budget rolls back the action. *Test:* action that would exceed the budget fails deterministically with no partial write. *Owner:* GO-014.
- **C-05d** Inference and storage never run on the Android UI thread; generation is cancelable. *Test:* cancellation test with the fake engine; host instrumentation test where available. *Owner:* GO-016, GO-020, GO-022.

### AC-06 Migration and data loss

- **C-06a** Activation and migration are a single transaction; an injected failure at any step leaves the previous revision active and data unchanged. *Test:* fault-injection test at each migration step, comparing pre/post data snapshots. *Owner:* GO-031.
- **C-06b** Field removal, type change and rename without explicit mapping are rejected or require explicit user confirmation with a recovery path. *Test:* migration fixtures for each destructive class. *Owner:* GO-030, GO-031.
- **C-06c** Rollback of an artifact never silently discards records created after the target revision. *Test:* create records on v2, roll back to v1, verify records preserved or rollback blocked. *Owner:* GO-032.

### AC-07 Supply chain

- **C-07a** Lockfiles committed; CI builds with `--locked`. *Test:* CI step fails without lockfile (already in baseline CI). *Owner:* GO-001.
- **C-07b** Dependency advisory and license checks on PRs. *Test:* CI job; tool choice and pinning reviewed in GO-007. *Owner:* GO-007.
- **C-07c** Model files are never committed; provisioning verifies a pinned checksum and license before first use and works offline afterwards. *Test:* provisioning test with a corrupted file is rejected. *Owner:* GO-006, GO-021.
- **C-07d** Gradle wrapper and distributions pinned with checksums (`distributionSha256Sum`). *Test:* wrapper validation in CI. *Owner:* GO-003, GO-007.

### AC-08 FFI

- **C-08a** Every exported function catches panics (`catch_unwind` or generated equivalent) and returns a typed error; no unwinding across the boundary. *Test:* exported function forced to panic returns an error value; host process survives. *Owner:* GO-016.
- **C-08b** Messages are versioned and size-bounded; unknown version or oversized message is rejected before decoding. *Test:* contract tests for version mismatch and oversize input. *Owner:* GO-016.
- **C-08c** Any `unsafe` block carries a documented safety invariant and a targeted test (AGENTS.md rule 6). *Test:* `#![forbid(unsafe_code)]` in all crates except the bridge crate; reviewer checks each `unsafe` comment. *Owner:* GO-001 (lint setup), GO-016.

### AC-09 Stored data as instructions

- **C-09a** No SQL strings derived from spec or data; only parameterized statements built from validated query ASTs. *Test:* records whose values contain SQL metacharacters, expression-like text and prompt-like text round-trip byte-for-byte as data. *Owner:* GO-015.
- **C-09b** Record content is not placed into the model context for edits unless explicitly needed, and then only inside the delimited data section. *Test:* orchestrator test that default edit context contains schema but no record values. *Owner:* GO-022.

### AC-10 Arithmetic

- **C-10a** All integer arithmetic is checked; overflow produces a typed error and rolls back the action. Money uses integer minor units. *Test:* boundary tests at `i64::MAX`/`MIN`, division by zero, and aggregation overflow. *Owner:* GO-014.

### AC-11 Stale patch

- **C-11a** Every patch names an expected parent revision; activation fails if the active revision differs. *Test:* apply patch against a superseded parent; expect rejection and no state change. *Owner:* GO-030.

### AC-12 Data leakage

- **C-12a** Logs and diagnostics never include record values, raw prompts or model output by default; errors use stable codes plus structural paths. *Test:* log capture test with sentinel synthetic values asserts sentinel absent. *Owner:* GO-010, GO-014, GO-022.
- **C-12b** No network access in the app manifest or core; no telemetry. *Test:* manifest check that `android.permission.INTERNET` is absent from release builds (or present only with a recorded ADR); dependency review for network crates. *Owner:* GO-003, GO-007.

### AC-13 Deceptive preview

- **C-13a** Destructive operations (delete, migration that drops data) are flagged by the compiler and confirmed through host-owned UI text, not spec-provided labels. *Test:* compiler marks delete actions; preview test shows host-owned warning. *Owner:* GO-011, GO-023.

### AC-14 Tampered persisted artifact

- **C-14a** Persisted artifacts are revalidated (parse, compile, policy) on every load and are content-hashed; mismatch triggers safe mode instead of execution. *Test:* modify a stored artifact byte; next load rejects it and keeps data intact. *Owner:* GO-023, GO-032.

## Residual risks (accepted for v0, revisit before alpha)

- Static review and green CI cannot prove absence of malicious behavior in a PR (C-03c).
- The local model can produce valid-but-wrong software; behavioral evals (GO-005, GO-025) reduce but do not eliminate this.
- Android app sandboxing protects genOS from other Android apps; separation *between generated apps* rests entirely on the genOS runtime (C-02*).
- Device-level compromise, backups and rooted devices expose stored data; storage encryption properties must be measured on the reference device.
- Ranking is qualitative and must be revisited once code exists and fuzzing (GO-040) produces evidence.

## Maintenance

Update this document when a new capability, boundary, dependency class or host is proposed. A PR that implements a control should reference its control ID (for example `C-02a`) and add the named test. Changes to this document are security-policy changes and require human review (docs/PR_REVIEW.md).
