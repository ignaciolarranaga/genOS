# CI and supply-chain security (GO-007)

**Status:** assessment plus an advisory workflow lint. This document separates three things: what was **observed** (with date and source), what is **recommended**, and what remains **unverified**. Green CI is evidence, never authorization to merge (docs/PR_REVIEW.md).

## Current workflows (observed in this repository and in open PRs)

| Workflow | Status | What it runs |
| --- | --- | --- |
| `.github/workflows/ci.yml` (Baseline CI) | On `main` | Required-docs presence check. Rust `cargo fmt --check`, `cargo clippy --locked -D warnings` and `cargo test --locked`, active since GO-001 merged (#12) and running on every PR and on pushes to `main`. This PR adds the workflow lint step |
| `golden-dataset.yml` | Proposed in #9 (GO-005) | Stdlib golden-dataset checker and its unit tests |
| `appspec-fixtures.yml` | Proposed in #11 (GO-002) | AppSpec schema/fixture checker; hash-pinned pure-Python `jsonschema` in a throwaway venv |
| `android.yml` | Proposed in #13 (GO-003) | Gradle wrapper validation, then `assembleDebug`, unit tests and lint |

Properties of `ci.yml` (observed in the file):

| Property | State |
| --- | --- |
| Triggers | `pull_request`, `push` to `main`. No `pull_request_target`/`workflow_run` |
| Token permissions | Top-level `contents: read` |
| Checkout credentials | `persist-credentials: false` |
| Action pinning | `actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683`. The tag v4.2.2 resolves to this SHA (verified via the GitHub API) |
| Runner | GitHub-hosted `ubuntu-latest` |
| Secrets referenced | None |
| Timeout | Job `timeout-minutes: 15` |

A PR's CI runs the PR's own version of the workflows and of any script they call. A PR can therefore weaken or delete checks and still show green, so CI results do not replace human review of `.github/**`.

## Workflow lint (this change): advisory, not enforcement

`.github/scripts/check_workflows.py` (standard library only) with tests in `.github/scripts/test_check_workflows.py`, run from Baseline CI.

1. **Strict structural parse of a plain YAML subset.** Supported: block mappings and sequences, plain or quoted scalars, flow sequences of scalars, and `|`/`>` block scalars. Anything else is *rejected*, not interpreted: anchors and aliases, tags, flow mappings, multi-document files, merge keys, complex keys, duplicate keys, tabs, multi-line plain scalars, and a value on the line after its key. That rejection is what makes it fail closed for constructs it does not understand.
2. **Checks bound to the parsed structure:**
   - **Top level:** keys come from an allowlist. Trigger events are allowlisted (`pull_request`, `push`, `workflow_dispatch`, `schedule`, `merge_group`), and `pull_request_target`/`workflow_run` are forbidden. `permissions` is required and must be a mapping whose values are only `read`/`none`.
   - **Per job:** keys come from an allowlist; reusable-workflow `uses`, `secrets`, `container`, `services` and `environment` are rejected. `runs-on` must match GitHub-hosted labels (`ubuntu-*`, `windows-*`, `macos-*`; no expressions and no `self-hosted`). `timeout-minutes` must be 1–360. Job-level `permissions` must be `read`/`none`.
   - **Per step:** keys come from an allowlist, and each step has exactly one of `uses`/`run`. `uses` must be local (`./`) or pinned to a 40-hex SHA; `docker://` is rejected. *That specific* `actions/checkout` step must set `persist-credentials: false`. `run` must not interpolate attacker-controlled `github` context (PR/issue/comment text, head ref, commit messages, bracket access).
   - **Every scalar:** any use of the `secrets` context except `secrets.GITHUB_TOKEN` is rejected.
   - **No ambiguous encodings:** escape sequences in double-quoted scalars (for example `\u0073`) and non-ASCII characters outside block scalars are rejected. So are keys that collide case-insensitively, since action inputs are case-insensitive.
   - **No expressions in `run`:** any `${{ }}` in a `run` script is rejected, not just known-dangerous contexts. Values must go through `env:`. This avoids having to prove that GitHub expression semantics (for example `toJSON(github)`, `format`, bracket access) are safe.
   - **No failure masking:** `continue-on-error` is rejected at job and step level. `if:` conditions must exactly match a reviewed allowlist (currently the two `hashFiles('Cargo.toml')` guards in `ci.yml`). `shell` is limited to `bash`/`sh`, because custom shell templates can swallow exit codes. Extending any of these allowlists is a human-reviewed policy change.
   - **Effective (inherited) settings:** workflow- and job-level `defaults` may contain only `run.shell` (same shell allowlist) and `run.working-directory`. `env` at workflow, job and step level may not set variables that change shell or loader behavior for later commands (`BASH_ENV`, `SHELLOPTS`, `PATH`, `LD_PRELOAD`, `NODE_OPTIONS`, …, matched case-insensitively). `run` scripts may not write `GITHUB_ENV`/`GITHUB_PATH`, which would change inherited environment for later steps.
   - **Context normalization:** `secrets` references are matched case-insensitively and with optional whitespace around `.`. Only `secrets.GITHUB_TOKEN` in those forms is exempt, and an exemption never covers a second secret in the same scalar. Conditions are *not* normalized: only the exact reviewed spellings pass.
3. **Tests:** 83 unit tests cover each rule plus adversarial forms: quoting, flow syntax, next-line values, anchors, tags, multiple documents, duplicate and merge keys, tabs, a stray `persist-credentials` on another step, a job without a timeout, reusable workflows, containers, expression runner labels, comment-faked pins, bracket context access, folded block scalars, escape and Unicode encodings, case-colliding keys, expressions in `run`, `continue-on-error`, conditions and shell templates, inherited `defaults`/`env`, `GITHUB_ENV` writes, and case or spacing variants of context names. They also include differential cases checking that equivalent encodings get the same verdict: quoted and plain `false`/`read`/`write`, and YAML 1.1 boolean spellings. 19 of the structural cases were missed by the earlier line-based version. The workflows proposed in #9, #11 and #13 pass the new lint.

**Limits.** The lint runs from the PR head, so a PR can modify it. It only covers the subset and the allowlists it knows about. It is not a vetted third-party analyzer, and no independent verification of it has been done. Treat it as advisory. **It never substitutes for trusted, independent review** of workflow changes. A green lint only means none of the known patterns were found. A future workflow that needs something outside the subset or allowlists, such as `security-events: write` for CodeQL, needs a narrowly scoped, human-approved change to the lint and to this document.

**Dependabot** (`.github/dependabot.yml`) proposes weekly SHA bumps for pinned GitHub Actions and never merges. Its PRs change CI, so they need human review.

## Repository settings: observed 2026-12-22T04:36Z via the GitHub REST API

| Setting | Observed | Recommendation |
| --- | --- | --- |
| Branch protection on `main` | **Enabled.** Required status check `baseline` with strict up-to-date branches. PRs required, with 0 required approvals. `enforce_admins: true`. Force pushes and deletions blocked. Conversation resolution, signed commits and stale-review dismissal off | Keep. Consider requiring conversation resolution. Add the new workflow checks as required contexts once they exist on `main` |
| Rulesets | None | — |
| CODEOWNERS | Not present | Consider for `.github/**` once more maintainers exist |
| Default workflow token permissions | `read`; Actions cannot approve PRs | Keep |
| Allowed actions | `all`; `sha_pinning_required: false` | Enable required SHA pinning. Optionally restrict to GitHub-owned and verified creators |
| Fork PR workflow approval | `first_time_contributors` | Consider requiring approval for all outside collaborators |
| Repository Actions secrets / variables / environments | 0 / 0 / 0 | Keep CI secret-free for PR workflows |
| Self-hosted runners registered | 0 | Keep |
| Secret scanning / push protection | Enabled / enabled (non-provider patterns and validity checks disabled) | Keep; consider non-provider patterns |
| Private vulnerability reporting | **Disabled** | Enable it: SECURITY.md relies on it |
| Dependabot alerts / security updates | **Disabled** (alerts endpoint 404) / disabled | Enable alerts |
| Auto-merge | Disabled | Keep disabled (docs/PR_REVIEW.md) |

Contributor agents must not change these settings (AGENTS.md). Re-check them through the API before relying on them.

## Not verified

- Organization- or enterprise-level policies (none apply to a personal repository, but this was not checked), and the exact token permissions a fork PR receives at runtime beyond the documented GitHub defaults.
- The network egress of GitHub-hosted runners. It is not restricted by this repository, and PR code can make outbound connections during CI. The impact of that was **not** assessed. No repository secrets are configured, but whatever a job can read (the checkout, the `GITHUB_TOKEN` scoped to `contents: read`, logs) should be assumed reachable by PR code.
- Whether the lint parser matches GitHub's YAML interpretation for every input in the supported subset. It was tested against the repository's workflows and the synthetic cases only.
- Upstream code of the pinned actions. Pins prevent tag mutation but do not vet the code.

## Planned checks (not implemented)

| Check | Candidates | Notes |
| --- | --- | --- |
| Rust advisories and licenses | `cargo-deny` or `cargo-audit` | Add once the workspace has third-party dependencies (GO-010 adds serde). Pin the tool version; read-only; no secrets |
| Static analysis | GitHub CodeQL | Needs `security-events: write`: a reviewed exception to the lint |
| Vetted workflow analysis | `zizmor`, `actionlint` | Would complement the advisory lint. They are downloaded binaries, so pin them by checksum if adopted |
| Python tooling in CI | Stdlib only, or hash-pinned venvs as in #11 | GO-006's benchmark harness needs a model and a local engine, so it is not suitable for hosted CI; only its pure functions could be unit-tested |

## Residual risks

- Static checks cannot detect malicious logic in a policy-compliant diff. Human review remains mandatory for CI, scripts, manifests and lockfiles.
- The lint runs from the PR head, so its result is not independent assurance. Branch protection, which is now enabled, plus human review of `.github/**` are the controls that matter.
- Outbound network access from runners is unrestricted and unassessed (see Not verified).
