# Security

genOS is currently a design project, not a security-certified OS. No production deployment or sensitive data use is recommended until implemented boundaries are independently verified.

## Security principles

- **Untrusted by default:** user/model/imported data and generated artifacts are data, not instructions or authority. The LLM cannot execute shell commands, grant itself permissions, edit trusted policy, broaden data scope, select arbitrary host APIs or bypass validation.
- **Trusted runtime:** safe Rust by default, bounded parser/interpreter, typed requests, strict validation and parameterized data access. Use safe ownership across FFI and document/test any unavoidable unsafe code.
- **Least privilege:** only own-app storage and UI in MVP. No network or external actions for generated programs. Future capability requests require narrow host-controlled identifiers, revocable consent and policy checks on every operation.
- **Data protection:** no silent cloud calls or telemetry; synthetic fixtures, no sensitive logs; app scope enforced by trusted runtime; Android storage/encryption protections must be measured, not assumed to guarantee per-app separation.
- **Reliability:** resource ceilings, cancellation, verified immutable versions, staging, transactional activation/migration, safe mode and rollback; never silently delete user data.

## Threat register (initial)

This table is the summary. Trust boundaries, ranked abuse cases and testable controls with owning backlog tasks live in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

| Threat | Mitigation | Verification |
| --- | --- | --- |
| Spec/parser malformed input or resource exhaustion | Size, depth, types, step/time/memory budgets; checked integer arithmetic | Property tests/fuzz, quotas and cancellation |
| Model/indirect prompt injection | Separate instructions and data, fixed capability boundary, no privileged generic tool | Hostile inputs produce no unauthorized effect |
| Cross-app data access | Host-derived identity, scoped store and validated queries | Read/write/delete/query across apps denied |
| Capability or permission escalation | Default deny; host validates on every call, never trusts artifact scope | Unknown operation and permission tests |
| Migration/data loss | Transactional migration, expected parent, backups/export and safe rollback | Failure injection and post-update records verified |
| FFI/native bugs | Minimal contracts, ownership, no panic crossing FFI, targeted review | Boundary and sanitizer where feasible |
| Malicious model/dependency | Approved sources, licenses, hashes, lockfiles, compatibility review | Inventory and advisories; no unauthorized download |
| Malicious contributor PR | Independent review, trusted base policies, read-only CI, no secrets, no local execution | PR/security checklist and required checks |
| Credential exfiltration / CI supply chain | No credentials in repo, pin Actions, no privileged fork checkout, ephemeral runners | Workflow inspection, secret scan, branch settings |

## Public contribution security

Read [PR review policy](docs/PR_REVIEW.md). Never execute a stranger's patch on a personal or privileged host. GitHub-hosted ephemeral runners only; read-only workflow permissions, no repository secrets, no automatic privileged PR execution or artifact reuse. A pull request may alter its own test/workflow configuration — green CI is evidence, not trust. Inspect CI, hidden files, manifests, build.rs, procedural macros, Gradle scripts, lockfiles, binary files, URLs and permissions. Security-related changes require independent human review.

Never commit tokens, passwords, API keys, model weights, private documents, personal data or private employer code. Dependencies and model artifacts require provenance, licenses, integrity verification and security review. Don't add opaque minified or binary artifacts without justification.

## Reporting vulnerabilities

Do not publish exploitable details, private data or credentials in public issues/PRs. Use GitHub's private vulnerability reporting feature if enabled (Security → Advisories → Report a vulnerability). If unavailable, ask the maintainer for a private channel without exposing details. Include affected revision/version, impact, reproducible minimal steps using synthetic data, and proposed mitigation. Do not exploit real users/devices or test against services without authorization.

No guaranteed response SLA or bug bounty is offered at this stage. The maintainer will assess and coordinate responsible remediation.
