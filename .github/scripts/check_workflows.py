#!/usr/bin/env python3
"""Fail-closed policy lint for GitHub Actions workflows (GO-007).

Standard library only, so the lint itself adds no supply-chain dependency.

How it works:

1. **Strict structural parse.** Workflows must use a small, plain subset of
   YAML: block mappings and sequences, plain or quoted scalars, flow sequences
   of scalars, and `|`/`>` block scalars. Anything else is rejected rather
   than guessed at, so a construct this parser does not understand fails the
   check instead of slipping past it. That covers anchors, aliases, tags,
   flow mappings, multi-document files, merge keys, complex keys, duplicate
   keys, multi-line plain scalars, tabs, and a value on the line after its key.
2. **Allowlists, bound to structure.** Top-level keys, trigger events, job
   keys, step keys, runner labels and permission values come from closed
   allowlists. Each rule is checked per job or per step on the parsed tree.
   Every scalar is also scanned for the `secrets` context.

**Status: advisory lint.** CI runs it from the PR head, so a PR can modify the
lint itself. Real enforcement needs branch protection plus human review of
`.github/**` (docs/CI_SECURITY.md, docs/PR_REVIEW.md). Adding a feature that is
outside the subset or the allowlists needs a reviewed change to this file.

Usage:
    python3 -I -B .github/scripts/check_workflows.py [WORKFLOW_DIR_OR_FILE ...]
"""

from __future__ import annotations

import pathlib
import re
import sys

# ---------------------------------------------------------------------------
# Restricted YAML subset parser
# ---------------------------------------------------------------------------


class Unsupported(Exception):
    """Raised for any YAML construct outside the supported subset."""

    def __init__(self, line: int, message: str):
        super().__init__(f"line {line}: {message}")
        self.line = line


class Scalar(str):
    """A string scalar that remembers its source line."""

    line: int

    def __new__(cls, value: str, line: int):
        obj = super().__new__(cls, value)
        obj.line = line
        return obj


KEY_RE = re.compile(r"""^(?P<key>[A-Za-z0-9_][A-Za-z0-9_.\-/]*|"[^"\\]*"|'[^']*')\s*:(?:\s+(?P<rest>.*))?$""")
FORBIDDEN_PLAIN_START = set("&*!{}%@`?<")


def strip_comment(text: str) -> str:
    """Remove a trailing comment, honoring quotes. `#` starts a comment only at
    the line start or after whitespace."""
    quote = None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "'\"" and (i == 0 or text[i - 1] in " :[,-"):
            quote = ch
        elif ch == "#" and (i == 0 or text[i - 1] in " \t"):
            return text[:i].rstrip()
    if quote:
        return text  # unterminated quote: let scalar parsing reject it
    return text.rstrip()


def parse_scalar(text: str, line: int):
    text = text.strip()
    if text == "":
        raise Unsupported(line, "empty value")
    if not text.isascii():
        raise Unsupported(line, "non-ASCII characters are only allowed inside block scalars")
    if text[0] == '"':
        inner = text[1:-1]
        if len(text) < 2 or not text.endswith('"') or '"' in inner:
            raise Unsupported(line, "malformed double-quoted scalar")
        if "\\" in inner:
            raise Unsupported(line, "escape sequences in double-quoted scalars are not supported (ambiguous encoding)")
        return Scalar(inner, line)
    if text[0] == "'":
        inner = text[1:-1]
        if len(text) < 2 or not text.endswith("'") or "'" in inner.replace("''", ""):
            raise Unsupported(line, "malformed single-quoted scalar")
        return Scalar(inner.replace("''", "'"), line)
    if text[0] == "[":
        return parse_flow_sequence(text, line)
    if text[0] in FORBIDDEN_PLAIN_START:
        raise Unsupported(line, f"unsupported YAML syntax starting with {text[0]!r} (anchors, aliases, tags, flow mappings)")
    if text.startswith("<<"):
        raise Unsupported(line, "merge keys are not supported")
    if ": " in text or text.endswith(":"):
        raise Unsupported(line, "nested mapping on one line is not supported")
    return Scalar(text, line)


def parse_flow_sequence(text: str, line: int) -> list:
    if not text.endswith("]"):
        raise Unsupported(line, "malformed flow sequence")
    inner = text[1:-1].strip()
    if not inner:
        return []
    if any(c in inner for c in "[]{}"):
        raise Unsupported(line, "nested flow collections are not supported")
    items = []
    for raw in inner.split(","):
        items.append(parse_scalar(raw, line))
    return items


def tokenize(text: str) -> list[tuple[int, int, str]]:
    """Return (line_number, indent, content) for meaningful lines, with block
    scalars collapsed into the line that introduces them."""
    if "\t" in text:
        raise Unsupported(text[: text.index("\t")].count("\n") + 1, "tab characters are not allowed")
    raw_lines = text.split("\n")
    tokens: list[tuple[int, int, str]] = []
    i = 0
    while i < len(raw_lines):
        raw = raw_lines[i]
        number = i + 1
        stripped = raw.strip()
        if stripped in ("---", "...") or stripped.startswith(("--- ", "%")):
            raise Unsupported(number, "document markers and directives are not supported")
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        content = strip_comment(raw[indent:])
        block = re.search(r"(?:^|:\s+|^-\s+)([|>])([+-]?)$", content)
        if block:
            # Collect block scalar lines: more indented than this line, or blank.
            body = []
            j = i + 1
            while j < len(raw_lines):
                nxt = raw_lines[j]
                if nxt.strip() and (len(nxt) - len(nxt.lstrip(" "))) <= indent:
                    break
                body.append(nxt)
                j += 1
            while body and not body[-1].strip():
                body.pop()
            min_indent = min((len(b) - len(b.lstrip(" ")) for b in body if b.strip()), default=0)
            value = "\n".join(b[min_indent:] for b in body)
            tokens.append((number, indent, content[: block.start(1)] + "\x00BLOCK\x00" + value))
            i = j
            continue
        tokens.append((number, indent, content))
        i += 1
    return tokens


class Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.pos = 0

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def parse_node(self, indent: int):
        tok = self.peek()
        if tok is None or tok[1] < indent:
            return None
        if tok[1] != indent:
            raise Unsupported(tok[0], "unexpected indentation")
        if tok[2].startswith("- ") or tok[2] == "-":
            return self.parse_sequence(indent)
        return self.parse_mapping(indent)

    def value_after_key(self, number: int, indent: int, rest: str | None, child_min_indent: int):
        if rest is not None and rest.startswith("\x00BLOCK\x00"):
            return Scalar(rest[len("\x00BLOCK\x00"):], number)
        if rest:
            return parse_scalar(rest, number)
        nxt = self.peek()
        if nxt is None or nxt[1] < child_min_indent:
            return None  # empty value (e.g. `pull_request:`)
        if nxt[1] == indent and (nxt[2].startswith("- ") or nxt[2] == "-"):
            # GitHub style: sequence at the same indent as its key is not used here.
            raise Unsupported(nxt[0], "sequence must be indented under its key")
        child = self.parse_node(nxt[1])
        if not isinstance(child, (dict, list)):
            raise Unsupported(nxt[0], "value on the line after its key is not supported")
        return child

    def parse_mapping(self, indent: int) -> dict:
        result: dict = {}
        while True:
            tok = self.peek()
            if tok is None or tok[1] < indent:
                return result
            number, tok_indent, content = tok
            if tok_indent != indent:
                raise Unsupported(number, "unexpected indentation")
            if content.startswith("- ") or content == "-":
                raise Unsupported(number, "sequence item where a mapping key was expected")
            if content.startswith("? "):
                raise Unsupported(number, "complex keys are not supported")
            block_rest = None
            if "\x00BLOCK\x00" in content:
                head, _, body = content.partition("\x00BLOCK\x00")
                content, block_rest = head.rstrip(), "\x00BLOCK\x00" + body
            match = KEY_RE.match(content + (" " if block_rest is not None else ""))
            if not match:
                raise Unsupported(number, f"cannot parse mapping entry {content[:40]!r}")
            key = match.group("key")
            if key[0] in "'\"":
                key = key[1:-1]
            if key == "<<":
                raise Unsupported(number, "merge keys are not supported")
            if key in result or key.lower() in {k.lower() for k in result}:
                raise Unsupported(number, f"duplicate key {key!r} (keys must be unique, case-insensitively)")
            self.pos += 1
            rest = block_rest if block_rest is not None else match.group("rest")
            result[Scalar(key, number)] = self.value_after_key(number, indent, rest, indent + 1)

    def parse_sequence(self, indent: int) -> list:
        result: list = []
        while True:
            tok = self.peek()
            if tok is None or tok[1] < indent:
                return result
            number, tok_indent, content = tok
            if tok_indent != indent:
                raise Unsupported(number, "unexpected indentation")
            if not (content.startswith("- ") or content == "-"):
                return result if result else self._fail(number)
            item = content[2:] if content.startswith("- ") else ""
            if item.startswith("- "):
                raise Unsupported(number, "nested inline sequences are not supported")
            if "\x00BLOCK\x00" in item and not KEY_RE.match(item.partition("\x00BLOCK\x00")[0].rstrip() + " "):
                raise Unsupported(number, "block scalar sequence items are not supported")
            item_indent = indent + 2
            head = item.partition("\x00BLOCK\x00")[0].rstrip()
            if head and KEY_RE.match(head + (" " if "\x00BLOCK\x00" in item else "")):
                # Inline mapping: rewrite the token as a mapping line at item_indent.
                self.tokens[self.pos] = (number, item_indent, item)
                result.append(self.parse_mapping(item_indent))
            elif item:
                self.pos += 1
                result.append(parse_scalar(item, number))
            else:
                self.pos += 1
                child = self.parse_node(item_indent)
                if child is None:
                    raise Unsupported(number, "empty sequence item")
                result.append(child)

    @staticmethod
    def _fail(number):
        raise Unsupported(number, "expected a sequence item")


def parse_workflow(text: str):
    tokens = tokenize(text)
    parser = Parser(tokens)
    root = parser.parse_node(0) if tokens else None
    if parser.pos != len(tokens):
        raise Unsupported(tokens[parser.pos][0], "unparsed content (inconsistent indentation)")
    if not isinstance(root, dict):
        raise Unsupported(1, "workflow root must be a mapping")
    return root


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------

SHA_PIN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}$")
HOSTED_RUNNER = re.compile(r"^(ubuntu|windows|macos)-[0-9a-z.\-]+$")
ROOT_KEYS = {"name", "run-name", "on", "permissions", "env", "concurrency", "jobs", "defaults"}
ALLOWED_EVENTS = {"pull_request", "push", "workflow_dispatch", "schedule", "merge_group"}
FORBIDDEN_EVENTS = {"pull_request_target", "workflow_run"}
JOB_KEYS = {
    "name", "runs-on", "timeout-minutes", "permissions", "steps", "needs", "if", "env",
    "defaults", "strategy", "concurrency", "outputs",
}
STEP_KEYS = {
    "name", "id", "if", "uses", "with", "run", "shell", "env", "working-directory",
    "timeout-minutes",
}
# `continue-on-error` is deliberately absent from JOB_KEYS/STEP_KEYS: it can make a
# failing required check look green. Conditions and shells are allowlisted for
# the same reason; extending these sets is a human-reviewed policy change.
ALLOWED_CONDITIONS = {
    "${{ hashFiles('Cargo.toml') != '' }}",
    "${{ hashFiles('Cargo.toml') == '' }}",
}
ALLOWED_SHELLS = {"bash", "sh"}
PERMISSION_VALUES = {"read", "none"}
UNTRUSTED_CONTEXT = re.compile(
    r"github\s*\.\s*(?:head_ref|event\s*\.\s*(?:pull_request\s*\.\s*(?:title|body|head\s*\.\s*(?:ref|label))"
    r"|issue\s*\.\s*(?:title|body)|comment\s*\.\s*body|review\s*\.\s*body|review_comment\s*\.\s*body"
    r"|commits|head_commit|pages|discussion))"
    r"|github\s*\[|github\s*\.\s*event\s*\[",
    re.IGNORECASE,
)


def walk_scalars(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from walk_scalars(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk_scalars(value)
    elif isinstance(node, Scalar):
        yield node


def line_of(node, default: int) -> int:
    return getattr(node, "line", default)


def check_permissions(where: str, perms, errors: list[str]) -> None:
    if not isinstance(perms, dict) or not perms:
        errors.append(f"{where}: permissions must be a non-empty mapping of scope: read|none "
                      "(write permission requires a human-reviewed exception)")
        return
    for scope, value in perms.items():
        if not isinstance(value, Scalar) or value not in PERMISSION_VALUES:
            errors.append(f"{where}:{scope.line}: permission '{scope}: {value}' not allowed; only read/none "
                          "(write permission requires a human-reviewed exception)")


def events_of(on, errors: list[str], name: str) -> list[Scalar]:
    if isinstance(on, Scalar):
        return [on]
    if isinstance(on, list) and all(isinstance(e, Scalar) for e in on):
        return list(on)
    if isinstance(on, dict):
        return list(on.keys())
    errors.append(f"{name}: unsupported 'on:' structure")
    return []


def check_step(where: str, step, errors: list[str]) -> None:
    if not isinstance(step, dict):
        errors.append(f"{where}: step must be a mapping")
        return
    for key in step:
        if key not in STEP_KEYS:
            errors.append(f"{where}:{key.line}: step key '{key}' is not allowed")
    uses, run = step.get("uses"), step.get("run")
    if (uses is None) == (run is None):
        errors.append(f"{where}: step must have exactly one of 'uses' or 'run'")
    if uses is not None:
        if not isinstance(uses, Scalar):
            errors.append(f"{where}: 'uses' must be a scalar")
        elif uses.startswith("docker://"):
            errors.append(f"{where}:{uses.line}: docker:// actions are not allowed ({uses})")
        elif not uses.startswith("./") and not SHA_PIN.match(uses):
            errors.append(f"{where}:{uses.line}: action must be pinned to a full 40-char commit SHA ({uses})")
        elif uses.startswith("actions/checkout@"):
            with_ = step.get("with")
            persist = with_.get("persist-credentials") if isinstance(with_, dict) else None
            if not (isinstance(persist, Scalar) and persist == "false"):
                errors.append(f"{where}: actions/checkout must set 'persist-credentials: false'")
    if run is not None:
        if not isinstance(run, Scalar):
            errors.append(f"{where}: 'run' must be a scalar")
        elif UNTRUSTED_CONTEXT.search(run):
            errors.append(f"{where}:{run.line}: untrusted github context interpolated into run script; pass it via env")
        elif "${{" in run:
            errors.append(f"{where}:{run.line}: expressions are not allowed in run scripts; pass values via env")
        if isinstance(run, Scalar) and RUNTIME_ENV_FILES.search(run):
            errors.append(f"{where}:{run.line}: writing GITHUB_ENV/GITHUB_PATH changes inherited env for later steps "
                          "and is not allowed")
    check_env(where, step.get("env"), errors)
    check_masking(where, step, errors)
    shell = step.get("shell")
    if shell is not None and not (isinstance(shell, Scalar) and shell in ALLOWED_SHELLS):
        errors.append(f"{where}: shell {shell!r} is not allowed (only {sorted(ALLOWED_SHELLS)}; custom shell "
                      "templates can swallow failures)")


# Environment variables that change shell or loader behavior for every later
# command (inherited from workflow/job/step env), e.g. BASH_ENV runs a file
# before each bash step and could disable `set -e`. Matched case-insensitively.
SHELL_BEHAVIOR_ENV = {
    "BASH_ENV", "ENV", "SHELLOPTS", "BASHOPTS", "PROMPT_COMMAND", "PS4", "IFS", "CDPATH",
    "PATH", "LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT", "DYLD_INSERT_LIBRARIES",
    "DYLD_LIBRARY_PATH", "NODE_OPTIONS", "PYTHONSTARTUP", "PYTHONPATH", "PERL5OPT", "RUBYOPT",
}
# Writing these files from a run script changes env/PATH for later steps.
RUNTIME_ENV_FILES = re.compile(r"GITHUB_ENV|GITHUB_PATH", re.IGNORECASE)
SECRETS_REF = re.compile(r"\bsecrets\b", re.IGNORECASE)
GITHUB_TOKEN_REF = re.compile(r"\bsecrets\s*\.\s*github_token\b", re.IGNORECASE)


def check_env(where: str, env, errors: list[str]) -> None:
    if env is None:
        return
    if not isinstance(env, dict):
        errors.append(f"{where}: env must be a mapping")
        return
    for key in env:
        if key.upper() in SHELL_BEHAVIOR_ENV:
            errors.append(f"{where}:{key.line}: env '{key}' changes shell/loader behavior for later commands "
                          "and is not allowed")


def check_defaults(where: str, defaults, errors: list[str]) -> None:
    """Workflow- and job-level `defaults` are inherited by every step."""
    if defaults is None:
        return
    run = defaults.get("run") if isinstance(defaults, dict) else None
    if not isinstance(defaults, dict) or set(defaults) != {"run"} or not isinstance(run, dict):
        errors.append(f"{where}: defaults may only contain 'run' with 'shell'/'working-directory'")
        return
    for key in run:
        if key not in {"shell", "working-directory"}:
            errors.append(f"{where}:{key.line}: defaults.run key '{key}' is not allowed")
    shell = run.get("shell")
    if shell is not None and not (isinstance(shell, Scalar) and shell in ALLOWED_SHELLS):
        errors.append(f"{where}: inherited default shell {shell!r} is not allowed (only {sorted(ALLOWED_SHELLS)})")


def check_masking(where: str, node: dict, errors: list[str]) -> None:
    condition = node.get("if")
    if condition is not None and not (isinstance(condition, Scalar) and condition in ALLOWED_CONDITIONS):
        errors.append(f"{where}: condition {condition!r} is not in the reviewed allowlist "
                      "(conditions can skip required checks)")


def check_job(name: str, job_id: Scalar, job, errors: list[str]) -> None:
    where = f"{name}: job '{job_id}'"
    if not isinstance(job, dict):
        errors.append(f"{where}: must be a mapping")
        return
    for key in job:
        if key not in JOB_KEYS:
            errors.append(f"{where}:{key.line}: key '{key}' is not allowed "
                          "(reusable workflows, secrets, containers, services and environments need review)")
    runs_on = job.get("runs-on")
    labels = [runs_on] if isinstance(runs_on, Scalar) else runs_on if isinstance(runs_on, list) else None
    if not labels or not all(isinstance(label, Scalar) for label in labels):
        errors.append(f"{where}: 'runs-on' must be GitHub-hosted runner label(s)")
    else:
        for label in labels:
            if "self-hosted" in label.lower():
                errors.append(f"{where}:{label.line}: self-hosted runners are forbidden for this repository's PR workflows")
            elif not HOSTED_RUNNER.match(label):
                errors.append(f"{where}:{label.line}: runner label '{label}' is not an allowed GitHub-hosted label")
    check_masking(where, job, errors)
    timeout = job.get("timeout-minutes")
    if not (isinstance(timeout, Scalar) and timeout.isdigit() and 1 <= int(timeout) <= 360):
        errors.append(f"{where}: every job must set a job-level 'timeout-minutes' (1-360)")
    check_env(where, job.get("env"), errors)
    check_defaults(where, job.get("defaults"), errors)
    if "permissions" in job:
        check_permissions(where, job["permissions"], errors)
    steps = job.get("steps")
    if not isinstance(steps, list) or not steps:
        errors.append(f"{where}: 'steps' must be a non-empty list")
        return
    for index, step in enumerate(steps):
        check_step(f"{where} step {index}", step, errors)


def check_text(name: str, text: str) -> list[str]:
    try:
        root = parse_workflow(text)
    except Unsupported as exc:
        return [f"{name}: unsupported or ambiguous YAML ({exc}); rewrite in the plain supported subset"]

    errors: list[str] = []
    for key in root:
        if key not in ROOT_KEYS:
            errors.append(f"{name}:{key.line}: top-level key '{key}' is not allowed")

    if "on" not in root:
        errors.append(f"{name}: missing 'on:'")
    for event in events_of(root.get("on"), errors, name):
        if event in FORBIDDEN_EVENTS:
            errors.append(f"{name}:{event.line}: trigger '{event}' is forbidden (runs with elevated context)")
        elif event not in ALLOWED_EVENTS:
            errors.append(f"{name}:{event.line}: trigger '{event}' is not in the reviewed allowlist")

    if "permissions" not in root:
        errors.append(f"{name}: missing top-level 'permissions:' (default must be explicit and read-only)")
    else:
        check_permissions(f"{name}: top-level", root["permissions"], errors)

    check_env(f"{name}: top-level", root.get("env"), errors)
    check_defaults(f"{name}: top-level", root.get("defaults"), errors)

    jobs = root.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        errors.append(f"{name}: 'jobs' must be a non-empty mapping")
    else:
        for job_id, job in jobs.items():
            check_job(name, job_id, job, errors)

    for scalar in walk_scalars(root):
        # GitHub context names are case-insensitive and allow whitespace around '.'.
        if SECRETS_REF.search(GITHUB_TOKEN_REF.sub("", scalar)):
            errors.append(f"{name}:{scalar.line}: repository secrets must not be referenced by PR workflows")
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
    print(f"OK: {len(files)} workflow file(s) comply with the CI security policy (advisory lint)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
