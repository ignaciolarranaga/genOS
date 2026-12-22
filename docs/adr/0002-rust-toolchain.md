# ADR 0002 — Rust workspace and toolchain pinning

**Status:** proposed (GO-001).

## Context

GO-001 bootstraps the portable Rust core. Builds must be reproducible for contributors, agents and CI. The rules that matter (AGENTS.md, SECURITY.md) are: safe Rust by default, `--locked` builds, no speculative dependencies, and a core that stays portable with no Android dependencies.

## Decision

- **Pinned stable toolchain** via `rust-toolchain.toml`: `channel = "1.100.1"` (the current stable at bootstrap, released 2026-11-25), minimal profile plus `rustfmt` and `clippy`. rustup reads the file locally and on GitHub-hosted runners, so everyone gets the same compiler and lints. Toolchain bumps are explicit, reviewed PRs, and every PR that bumps the toolchain also fixes any new lints it raises.
- **Edition 2024, resolver 3**, `rust-version = "1.100"` declared at workspace level.
- **Workspace lints** apply to every crate:
  - `unsafe_code = "forbid"`. A future FFI bridge crate (GO-016) may override this only for itself, with documented safety invariants and tests;
  - `missing_docs = "warn"`;
  - clippy denies `dbg!` and `todo!`;
  - clippy warns on `unwrap`.

  CI runs clippy with `-D warnings`, so in practice every warning fails the build.
- **Crate naming:** directories under `crates/<name>` and package names `genos-<name>`, following the layout in ARCHITECTURE.md. Start with `app-spec` only, and add crates when their task lands.
- **Lockfile committed** (`Cargo.lock`, format v4) for the whole workspace, including libraries, because the workspace ships an application. CI already requires it and builds with `--locked`.
- **No dependencies yet.** `serde` and friends arrive with GO-010, with a license and advisory review.

## Alternatives

- *Floating `stable` channel:* less upkeep, but builds change silently when a new release introduces lints or behavior changes. Rejected for reproducibility.
- *Nightly:* needed only for features we do not use. Rejected.
- *Older MSRV (for example 1.85, the first release with edition 2024):* would widen compatibility, but nothing consumes these crates externally yet. Revisit if the Android NDK toolchain or another host constrains the version.

## Consequences

- Contributors need rustup. Without it, the pinned toolchain is not selected automatically.
- CI downloads the pinned toolchain from `static.rust-lang.org` on each run (about one minute).
- Bumping the toolchain is deliberate work. A Dependabot-style automated bump is not configured.

## Verification

```sh
cargo fmt --all -- --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace
```
