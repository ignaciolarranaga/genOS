# Contributing

We welcome human and agent-assisted contributions. Start with the 60-second instructions in [README.md](README.md), then [AGENTS.md](AGENTS.md) and [BACKLOG.md](BACKLOG.md).

## Workflow

1. Select a ready task from the backlog, check dependencies and existing issues/PRs. Comment with your intent if a corresponding issue exists; do not reserve large pieces indefinitely.
2. Fork, clone your fork and create a small branch based on current upstream main. Example branch name: feat/go-001-bootstrap.
3. Read the relevant docs and acceptance criteria. For major decisions propose an ADR before implementation.
4. Make focused changes and tests. Use placeholders/synthetic data, not private user data or credentials.
5. Run relevant checks. Rust once bootstrapped: cargo format, clippy and tests (see AGENTS.md). Android once scaffolded: documented Gradle commands. Include exact commands, outcomes and unavailable checks; do not falsely assert execution.
6. Open a PR from your branch with the task ID and summary, acceptance criteria and security/quality impact. Respond to review, update on the same branch and ensure reviews cover the latest head.
7. The independent review service may merge a verified low-risk PR after all required checks pass, without human approval. Risky or inconclusive changes require a human maintainer. Never self-merge or push directly to upstream main.

## Design decisions

Use an ADR for changes to the contract, trust model, runtime execution, public APIs, platform strategy, licenses or new major dependencies. Include context, alternatives, decision, trade-offs, security considerations and verification. Keep backward compatibility or explicitly document migration.

## Expectations

Be respectful; criticism targets code, not people. No malicious code, spam, hidden behavior, unauthorized testing, credential collection, public exploit details or undisclosed proprietary assets. Disclose significant agent assistance and verify its output. Contributors must have the right to submit their work under the repository's Apache-2.0 license; external dependencies and generated content remain subject to applicable source licenses. Report vulnerabilities through SECURITY.md.

The repository is planning-stage; do not claim an SDK, binaries or tests already exist until implemented. Maintainers may ask for split PRs or more evidence.
