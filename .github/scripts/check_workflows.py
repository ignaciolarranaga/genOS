#!/usr/bin/env python3
"""Fail-closed policy check for GitHub Actions workflows (GO-007).

Standard library only, so the check itself adds no supply-chain dependency.
It is a conservative line-based linter, not a YAML parser: it may reject
unusual-but-safe formatting, and that is intended (rewrite the workflow
in the plain style instead of weakening the check).

Usage:
    python3 -I -B .github/scripts/check_workflows.py [WORKFLOW_DIR_OR_FILE ...]

Defaults to .github/workflows. Exit 0 when all files comply, 1 otherwise.
"""

from __future__ import annotations

import pathlib
import re
import sys

SHA_PIN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}$")
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*['\"]?([^'\"\s#]+)['\"]?")
FORBIDDEN_TRIGGERS = ("pull_request_target", "workflow_run")
# Untrusted, attacker-controlled context values that must never be
# interpolated straight into a shell `run:` script.
UNTRUSTED_CONTEXT = re.compile(
    r"\$\{\{\s*github\.(?:head_ref|event\.(?:pull_request\.(?:title|body|head\.ref|head\.label)"
    r"|issue\.(?:title|body)|comment\.body|review\.body|review_comment\.body|commits|head_commit"
    r"|pages|discussion))"
)
TOP_LEVEL_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):")


def check_text(name: str, text: str) -> list[str]:
    errors: list[str] = []
    # YAML quoting must not hide a key or value from the line-based rules
    # ("pull_request_target":, contents: 'write', "uses": ...), so match on an
    # unquoted copy. No rule here depends on quote characters.
    lines = text.replace('"', "").replace("'", "").splitlines()
    top_keys = {m.group(1) for line in lines if (m := TOP_LEVEL_KEY.match(line))}

    if "permissions" not in top_keys:
        errors.append(f"{name}: missing top-level 'permissions:' (default must be explicit and read-only)")

    in_run_block = False
    run_indent = -1
    for number, line in enumerate(lines, start=1):
        stripped = line.split("#", 1)[0] if not line.lstrip().startswith("run:") else line
        content = stripped.strip()
        indent = len(line) - len(line.lstrip())
        where = f"{name}:{number}"

        for trigger in FORBIDDEN_TRIGGERS:
            if re.search(rf"(^|[\s\[,]){trigger}\s*(:|,|\]|$)", content):
                errors.append(f"{where}: trigger '{trigger}' is forbidden (runs with elevated context)")

        if re.search(r"\bwrite-all\b", content) or re.search(r":\s*write\b", content):
            errors.append(f"{where}: write permission requires a human-reviewed exception; not allowed here")

        if re.search(r"\bself-hosted\b", content):
            errors.append(f"{where}: self-hosted runners are forbidden for this repository's PR workflows")

        # Any other use of the secrets context: secrets.X, secrets[...],
        # toJSON(secrets), `secrets: inherit` for reusable workflows.
        if re.search(r"\bsecrets\b", content.replace("secrets.GITHUB_TOKEN", "")):
            errors.append(f"{where}: repository secrets must not be referenced by PR workflows")

        match = USES.match(line)
        if match:
            ref = match.group(1)
            if ref.startswith("docker://"):
                errors.append(f"{where}: docker:// actions are not allowed ({ref})")
            elif not ref.startswith("./") and not SHA_PIN.match(ref):
                errors.append(f"{where}: action must be pinned to a full 40-char commit SHA ({ref})")

        # Track `run:` scripts (single-line or block) for script injection.
        run_match = re.match(r"^(\s*)(?:-\s+)?run:\s*(.*)$", line)
        if run_match:
            in_run_block = True
            run_indent = len(run_match.group(1))
            if UNTRUSTED_CONTEXT.search(run_match.group(2)):
                errors.append(f"{where}: untrusted github context interpolated into run script; pass it via env")
            continue
        if in_run_block:
            if content and indent <= run_indent:
                in_run_block = False
            elif UNTRUSTED_CONTEXT.search(line):
                errors.append(f"{where}: untrusted github context interpolated into run script; pass it via env")

    checkout_steps = sum(1 for line in lines if (m := USES.match(line)) and m.group(1).startswith("actions/checkout@"))
    no_persist = sum(1 for line in lines if re.match(r"^\s*persist-credentials:\s*false\s*$", line))
    if checkout_steps > no_persist:
        errors.append(f"{name}: every actions/checkout step must set 'persist-credentials: false'")

    jobs_runs_on = sum(1 for line in lines if re.match(r"^\s+runs-on:", line))
    jobs_timeout = sum(1 for line in lines if re.match(r"^\s{4}timeout-minutes:\s*\d+\s*$", line))
    if jobs_runs_on > jobs_timeout:
        errors.append(f"{name}: every job must set a job-level 'timeout-minutes'")
    return errors


def collect(paths: list[str]) -> list[pathlib.Path]:
    files: list[pathlib.Path] = []
    for raw in paths:
        path = pathlib.Path(raw)
        if path.is_dir():
            files.extend(sorted(p for p in path.iterdir() if p.suffix in {".yml", ".yaml"}))
        else:
            files.append(path)
    return files


def main(argv: list[str]) -> int:
    files = collect(argv[1:] or [".github/workflows"])
    if not files:
        print("no workflow files found", file=sys.stderr)
        return 1
    errors: list[str] = []
    for path in files:
        errors.extend(check_text(str(path), path.read_text(encoding="utf-8")))
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    print(f"OK: {len(files)} workflow file(s) comply with the CI security policy")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
