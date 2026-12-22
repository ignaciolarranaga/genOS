#!/usr/bin/env python3
"""Local structured-generation benchmark harness for GO-006 (host-only).

Runs llama.cpp's `llama-completion` once per intent and records whether the
output parses as JSON and validates against the AppSpec schema, plus wall
time, peak RSS and llama.cpp's own token timings.

Standard library only. Schema validation uses the third-party `jsonschema`
package *if importable* (run with a throwaway venv's python); otherwise the
`schema_valid` column is recorded as null ("not validated"), never as a pass.

The harness never downloads anything. Models must be provisioned beforehand
and are verified against an expected SHA-256 before any run.

Example:
    venv/bin/python -I -B tools/inference-bench/bench.py \
        --model /path/qwen2.5-0.5b-instruct-q4_k_m.gguf \
        --model-sha256 74a4da8c...a9db \
        --full-schema schemas/appspec-v0.schema.json \
        [--grammar-schema /path/appspec-v0.gen.schema.json] \
        --out results.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
MAX_OUTPUT_BYTES = 256 * 1024

try:
    from jsonschema import Draft202012Validator
except ImportError:  # pragma: no cover - optional dependency
    Draft202012Validator = None


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def chat_prompt(system: str, user: str) -> str:
    # ChatML, as used by the Qwen2.5 instruct models measured in GO-006.
    return (
        f"<|im_start|>system\n{system}<|im_end|>\n"
        f"<|im_start|>user\n{user}<|im_end|>\n"
        "<|im_start|>assistant\n"
    )


def parse_timings(stderr: str) -> dict:
    out: dict = {}
    m = re.search(r"prompt eval time =\s*([\d.]+) ms /\s*(\d+) tokens", stderr)
    if m:
        out["prompt_ms"], out["prompt_tokens"] = float(m.group(1)), int(m.group(2))
    m = re.search(r"\beval time =\s*([\d.]+) ms /\s*(\d+) runs", stderr)
    if m:
        out["eval_ms"], out["eval_tokens"] = float(m.group(1)), int(m.group(2))
        if out["eval_ms"] > 0:
            out["tokens_per_s"] = round(out["eval_tokens"] / (out["eval_ms"] / 1000), 1)
    m = re.search(r"(\d+)\s+maximum resident set size", stderr)
    if m:
        out["peak_rss_mib"] = round(int(m.group(1)) / (1024 * 1024), 1)
    out["grammar_failed"] = "failed to parse grammar" in stderr or "conversion failed" in stderr
    return out


def extract_json(text: str):
    """Strict: the whole output (minus whitespace) must be one JSON value."""
    try:
        return json.loads(text.strip()), True
    except json.JSONDecodeError:
        return None, False


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llama-bin", default=shutil.which("llama-completion") or "llama-completion")
    ap.add_argument("--model", required=True, type=pathlib.Path)
    ap.add_argument("--model-sha256", required=True)
    ap.add_argument("--full-schema", required=True, type=pathlib.Path)
    ap.add_argument("--grammar-schema", type=pathlib.Path, help="schema passed to llama.cpp as a constraint")
    ap.add_argument("--intents", type=pathlib.Path, default=HERE / "intents-v0.json")
    ap.add_argument("--prompt", type=pathlib.Path, default=HERE / "prompt-v0.txt")
    ap.add_argument("--n-predict", type=int, default=1500)
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--limit", type=int, default=0, help="run only the first N intents")
    ap.add_argument("--sandbox-no-network", action="store_true",
                    help="macOS only: run llama under sandbox-exec with all network access denied")
    ap.add_argument("--out", required=True, type=pathlib.Path)
    args = ap.parse_args(argv[1:])

    actual = sha256(args.model)
    if actual != args.model_sha256.lower():
        print(f"model checksum mismatch: {actual}", file=sys.stderr)
        return 2

    validator = None
    if Draft202012Validator is not None:
        validator = Draft202012Validator(json.loads(args.full_schema.read_text(encoding="utf-8")))

    system = args.prompt.read_text(encoding="utf-8")
    intents = json.loads(args.intents.read_text(encoding="utf-8"))["intents"]
    if args.limit:
        intents = intents[: args.limit]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as out:
        for intent in intents:
            prompt_file = args.out.with_suffix(f".{intent['id']}.prompt.txt")
            prompt_file.write_text(chat_prompt(system, intent["text"]), encoding="utf-8")
            cmd = ["/usr/bin/time", "-l"]
            if args.sandbox_no_network:
                cmd += ["sandbox-exec", "-p", "(version 1)(allow default)(deny network*)"]
            cmd += [
                args.llama_bin, "-m", str(args.model), "-f", str(prompt_file),
                "-n", str(args.n_predict), "--temp", "0", "--seed", "1",
                "--no-display-prompt", "-no-cnv",
            ]
            if args.grammar_schema:
                cmd += ["-jf", str(args.grammar_schema)]
            started = time.monotonic()
            try:
                proc = subprocess.run(cmd, capture_output=True, timeout=args.timeout, check=False)
                timed_out = False
            except subprocess.TimeoutExpired as exc:
                proc, timed_out = exc, True
            wall = round(time.monotonic() - started, 2)
            stdout = (proc.stdout or b"")[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
            stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
            text = stdout.replace("[end of text]", "")
            spec, parsed = extract_json(text)
            schema_valid = None
            first_error = None
            if validator is not None:
                if parsed:
                    errors = sorted(validator.iter_errors(spec), key=lambda e: list(e.absolute_path))
                    schema_valid = not errors
                    if errors:
                        first_error = f"{'/'.join(map(str, errors[0].absolute_path))}: {errors[0].validator}"
                else:
                    schema_valid = False
            record = {
                "intent": intent["id"],
                "model_sha256": actual,
                "constrained": bool(args.grammar_schema),
                "sandbox_no_network": args.sandbox_no_network,
                "exit_code": None if timed_out else proc.returncode,
                "timed_out": timed_out,
                "wall_s": wall,
                "output_bytes": len(text.encode("utf-8")),
                "json_parsed": parsed,
                "schema_valid": schema_valid,
                "first_schema_error": first_error,
                **parse_timings(stderr),
            }
            out.write(json.dumps(record) + "\n")
            out.flush()
            prompt_file.unlink()
            args.out.with_suffix(f".{intent['id']}.output.txt").write_text(text, encoding="utf-8")
            print(json.dumps(record))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
