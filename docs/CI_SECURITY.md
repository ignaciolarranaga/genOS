# CI and supply-chain security (GO-007)

**Status:** assessment plus first implementation step. This document records what the CI actually enforces, which repository settings I observed, which settings still need a maintainer, and the plan for further scanners. Green CI is evidence, never authorization to merge (docs/PR_REVIEW.md).

## Current workflow assessment

`.github/workflows/ci.yml` (Baseline CI):

| Property | State | Notes |
| --- | --- | --- |
| Triggers | `pull_request`, `push` to `main` | No `pull_request_target` or `workflow_run`, so fork code never runs with base-repo privileges |
| Token permissions | top-level `contents: read` | Repository default workflow permission is also `read` (observed) |
| Checkout credentials | `persist-credentials: false` | The token is not left in `.git/config` for later steps |
| Action pinning | `actions/checkout` pinned to full SHA `11bd7190…` (tag v4.2.2, verified via the GitHub API) | Tags are mutable; SHAs are not |
| Runners | GitHub-hosted `ubuntu-latest`, ephemeral | No self-hosted runners |
| Secrets | none referenced | Fork PRs receive no secrets anyway; this keeps same-repo PRs equivalent |
| Timeouts | job `timeout-minutes: 15` | Bounds runaway jobs |
| Rust gate | runs fmt/clippy/test with `--locked` only when `Cargo.toml` exists | Activates with GO-001 |

Residual issue: a PR's own CI runs the PR's version of the workflow and of any script it calls. A PR can therefore weaken or delete checks and still show green. CI results cannot replace human review of changes under `.github/`.

## Implemented in this change

1. **Workflow policy check** — `.github/scripts/check_workflows.py`, standard library only, with unit tests in `.github/scripts/test_check_workflows.py`. It runs in Baseline CI and fails when a workflow:
   - uses an action not pinned to a full 40-character commit SHA, or uses `docker://` actions;
   - uses `pull_request_target` or `workflow_run` triggers;
   - lacks an explicit top-level `permissions:` block, or requests any `write`/`write-all` permission;
   - targets `self-hosted` runners;
   - references repository `secrets.*` (other than `GITHUB_TOKEN`);
   - has an `actions/checkout` step without `persist-credentials: false`;
   - has a job without `timeout-minutes`;
   - interpolates attacker-controlled context (PR title/body/head ref, issue/comment bodies, commit messages, `github.head_ref`) directly into a `run:` script. Pass such values through `env:` instead.

   Matching runs on a copy with YAML quote characters removed, so quoting (`"pull_request_target":`, `contents: 'write'`, `"uses":`) cannot hide a key or value. Any use of the `secrets` context other than `secrets.GITHUB_TOKEN` is rejected, including `secrets[...]`, `toJSON(secrets)` and `secrets: inherit`.

   The check is deliberately conservative and line-based; it may reject unusual formatting. If a legitimate future workflow needs an exception (for example `security-events: write` for code scanning), the exception must be a reviewed, narrowly scoped change to this script and this document, approved by a human.
2. **Dependabot version updates for GitHub Actions** (`.github/dependabot.yml`, weekly). Dependabot proposes SHA bumps for pinned actions; it never merges. Its PRs change CI and therefore need human review.

## Observed repository settings (2026-12-22, via GitHub REST API)

| Setting | Observed | Required / recommended | Who |
| --- | --- | --- | --- |
| Branch protection or ruleset on `main` | **none** (`Branch not protected`, no rulesets) | Ruleset: require PR, require status check `baseline` (strict/up to date), block force push and deletion, restrict bypass list to maintainer | Maintainer |
| Default workflow token permissions | `read`; Actions cannot approve PRs | Keep | — |
| Allowed actions | `all`, SHA pinning not required | Enable "require actions to be pinned to a full-length commit SHA"; optionally restrict to GitHub-owned + verified creators | Maintainer |
| Fork PR workflow approval | first-time contributors | Consider "all outside collaborators" while the project is small | Maintainer |
| Secret scanning / push protection | enabled / enabled | Keep; consider non-provider patterns | Maintainer |
| Private vulnerability reporting | **disabled** | Enable (SECURITY.md relies on it) | Maintainer |
| Dependabot alerts / security updates | **disabled** / disabled | Enable alerts; security updates once dependencies exist | Maintainer |
| Auto-merge | disabled | Keep disabled (docs/PR_REVIEW.md forbids deferred auto-merge) | — |

Contributor agents must not change these settings (AGENTS.md). Re-check them via the API before relying on them, and update this table in a reviewed PR when they change.

## Planned checks (not yet implemented)

| Check | Tool candidates | When | Notes |
| --- | --- | --- | --- |
| Rust advisories and licenses | `cargo-deny` (advisories, licenses, bans, sources) or `cargo-audit` | With or right after GO-001 | Install a pinned version with `cargo install --locked --version X`, or use a pinned action reviewed by SHA. Read-only, no secrets. Add a `deny.toml` allowlisting Apache-2.0-compatible licenses |
| Unsafe code | `#![forbid(unsafe_code)]` in all crates except the FFI bridge | GO-001 / GO-016 | Compiler-enforced, no new dependency |
| Static analysis (Rust, Actions) | GitHub CodeQL (`github/codeql-action`) | After GO-001 | Needs `security-events: write` in its own workflow job. That is a documented exception to the policy check above and needs human approval |
| Workflow linting | `actionlint`, `zizmor` | Optional | Covers more than the in-repo check, but adds downloaded binaries; pin by checksum if adopted |
| Secret scanning in CI | GitHub push protection (already on); `gitleaks` optional | Now / optional | Platform push protection runs before code lands; a CI scanner adds history coverage |
| Gradle integrity | `gradle/actions/wrapper-validation` + `distributionSha256Sum` | With GO-003 | Validates wrapper jar against known Gradle checksums |
| Python tooling | none (stdlib only) | — | Repository scripts must stay dependency-free, or pin with hashes |

## Residual risks

- The workflow policy check is line-based. A value written on the line after its key is not detected: for example `contents:` followed by `write` on the next line, or `uses:` followed by the ref on the next line. The same goes for exotic YAML such as anchors and multi-document files. Treat the check as a guard against common mistakes, not as a parser.

- Static checks cannot detect malicious logic in an otherwise policy-compliant diff. Human review remains mandatory for CI, scripts, manifests and lockfiles.
- The policy check runs from the PR head, so a malicious PR can modify it. Branch protection plus human review of `.github/**` is the real control, and is not configured yet (see table).
- GitHub-hosted runners have outbound network access. A PR's build or test code can reach the internet during CI. No secrets are present, so the impact is limited to compute abuse and leaking repository-public data.
- Pinned SHAs prevent tag mutation but do not vet the pinned code. Bumps need review of the upstream diff.
