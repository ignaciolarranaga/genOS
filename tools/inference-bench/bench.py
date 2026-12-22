#!/usr/bin/env python3
"""Local structured-generation benchmark harness for GO-006 (host-only).

Runs llama.cpp's `llama-completion` once per intent and records an explicit
run `status`, whether the output parses as strict JSON and validates against
the AppSpec schema, plus wall time, peak RSS and llama.cpp's token timings.

Run status (exactly one per request; see `classify`):
    spawn_failed     the engine binary could not be started
    timeout          the process exceeded --timeout and was killed
    output_overflow  stdout or stderr exceeded the capture bound; process killed
    nonzero_exit     the process exited non-zero (for example grammar conversion failed)
    grammar_failed   a grammar was requested, but the engine reported it could not
                     parse it. llama.cpp then generates UNCONSTRAINED output and
                     exits 0, so this is a failed constrained run, not a success
    length_limit     generation stopped at --n-predict (output may be truncated)
    invalid_json     exited 0 but the output is not exactly one strict JSON value
                     (including output that is not valid UTF-8)
    ok               exited 0, no diagnostic, strict JSON output

`constrained_ok` is true only for `ok` runs that requested a grammar.
`schema_valid` is reported separately and only for parsed output.

Engine timings come from llama.cpp's own perf lines and are cross-checked by
`timings_consistent`. Prompt plus decode time must fit within the harness's
wall time and the engine's reported total, plus a small tolerance. Inconsistent
records keep their raw numbers but get `timings_consistent: false` and no
`tokens_per_s`, so they never count toward throughput.

Standard library only. Schema validation uses the third-party `jsonschema`
package *if importable* (run with a throwaway venv's python); otherwise
`schema_valid` is recorded as null ("not validated"), never as a pass.

The harness never downloads anything. Models must be provisioned beforehand
and are verified against an expected SHA-256 before any run. The full schema
and grammar schema SHA-256 are recorded in every record.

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
import math
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field

HERE = pathlib.Path(__file__).resolve().parent
MAX_OUTPUT_BYTES = 256 * 1024
GRAMMAR_DIAGNOSTICS = ("failed to parse grammar", "conversion failed")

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
    m = re.search(r"(?<!prompt )\beval time =\s*([\d.]+) ms /\s*(\d+) runs", stderr)
    if m:
        out["eval_ms"], out["eval_tokens"] = float(m.group(1)), int(m.group(2))
        if out["eval_ms"] > 0:
            out["tokens_per_s"] = round(out["eval_tokens"] / (out["eval_ms"] / 1000), 1)
    m = re.search(r"total time =\s*([\d.]+) ms", stderr)
    if m:
        out["total_ms"] = float(m.group(1))
    m = re.search(r"(\d+)\s+maximum resident set size", stderr)
    if m:
        out["peak_rss_mib"] = round(int(m.group(1)) / (1024 * 1024), 1)
    out["grammar_failed"] = any(d in stderr for d in GRAMMAR_DIAGNOSTICS)
    return out


TIMING_TOLERANCE_MS = 50.0


def timings_consistent(record: dict) -> bool | None:
    """False if the engine's timings are physically impossible for this run.

    Prompt + decode time must not exceed the harness's wall time, nor the
    engine's own reported total, beyond TIMING_TOLERANCE_MS. Returns None if
    the record has no engine timings to check.
    """
    if "eval_ms" not in record and "prompt_ms" not in record:
        return None
    engine_ms = record.get("prompt_ms", 0.0) + record.get("eval_ms", 0.0)
    if engine_ms > record["wall_s"] * 1000 + TIMING_TOLERANCE_MS:
        return False
    if "total_ms" in record and engine_ms > record["total_ms"] + TIMING_TOLERANCE_MS:
        return False
    return True


class _StrictJSONError(ValueError):
    pass


def _reject_constant(name: str):
    raise _StrictJSONError(f"non-finite number {name}")


def _no_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise _StrictJSONError(f"duplicate key {key!r}")
        obj[key] = value
    return obj


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):  # for example 1e999
        raise _StrictJSONError("non-finite number")
    return value


def extract_json(text: str):
    """Strict: the whole output (minus whitespace) must be exactly one JSON value.

    Rejects Markdown fences, prose, truncation, NaN/Infinity (including
    overflowing literals such as 1e999) and duplicate object keys.
    """
    try:
        value = json.loads(
            text.strip(),
            parse_constant=_reject_constant,
            parse_float=_finite_float,
            object_pairs_hook=_no_duplicates,
        )
        return value, True
    except (json.JSONDecodeError, _StrictJSONError, RecursionError):
        return None, False


@dataclass
class RunResult:
    exit_code: int | None
    timed_out: bool
    stdout: bytes
    stderr: bytes
    overflow: set[str] = field(default_factory=set)
    wall_s: float = 0.0
    spawn_failed: bool = False


def _kill_group(proc: subprocess.Popen) -> None:
    """Kill the whole process group (the time wrapper and the engine)."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_bounded(cmd: list[str], timeout: float, max_bytes: int = MAX_OUTPUT_BYTES) -> RunResult:
    """Run `cmd` (no shell) capturing at most `max_bytes` per stream.

    On timeout or overflow the whole process group is killed and reaped, so no
    engine process outlives the call.
    """
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True
        )
    except OSError as exc:  # missing or non-executable engine binary
        return RunResult(None, False, b"", str(exc).encode(), spawn_failed=True,
                         wall_s=round(time.monotonic() - started, 2))
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    overflow: set[str] = set()

    def pump(name: str, stream) -> None:
        with stream:
            while True:
                chunk = stream.read1(65536)
                if not chunk:
                    return
                room = max_bytes - len(buffers[name])
                if len(chunk) > room:
                    buffers[name] += chunk[: max(room, 0)]
                    overflow.add(name)
                    _kill_group(proc)
                    return
                buffers[name] += chunk

    threads = [
        threading.Thread(target=pump, args=("stdout", proc.stdout), daemon=True),
        threading.Thread(target=pump, args=("stderr", proc.stderr), daemon=True),
    ]
    for thread in threads:
        thread.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(proc)
        proc.wait()
    finally:
        if proc.poll() is None:  # unexpected exception path: never leak the engine
            _kill_group(proc)
            proc.wait()
    for thread in threads:
        thread.join(timeout=5)
    if any(thread.is_alive() for thread in threads):
        # A descendant kept a pipe open after the group kill; treat as overflow-class failure.
        overflow.add("pipe_not_closed")
    return RunResult(
        exit_code=None if timed_out else proc.returncode,
        timed_out=timed_out,
        stdout=bytes(buffers["stdout"]),
        stderr=bytes(buffers["stderr"]),
        overflow=overflow,
        wall_s=round(time.monotonic() - started, 2),
    )


def classify(result: RunResult, constrained: bool, parsed: bool, timings: dict, n_predict: int) -> str:
    """Single explicit status for a run. Order matters: earlier failures dominate."""
    if result.spawn_failed:
        return "spawn_failed"
    if result.timed_out:
        return "timeout"
    if result.overflow:
        return "output_overflow"
    if result.exit_code != 0:
        return "nonzero_exit"
    if constrained and timings.get("grammar_failed"):
        return "grammar_failed"
    if timings.get("eval_tokens", 0) >= n_predict:
        return "length_limit"
    if not parsed:
        return "invalid_json"
    return "ok"


def build_command(args, prompt_file: pathlib.Path) -> list[str]:
    cmd = ["/usr/bin/time", "-l"] if args.time_wrapper else []
    if args.sandbox_no_network:
        cmd += ["sandbox-exec", "-p", "(version 1)(allow default)(deny network*)"]
    cmd += [
        args.llama_bin, "-m", str(args.model), "-f", str(prompt_file),
        "-n", str(args.n_predict), "--temp", "0", "--seed", "1",
        "--no-display-prompt", "-no-cnv",
    ]
    if args.grammar_schema:
        cmd += ["-jf", str(args.grammar_schema)]
    return cmd


def evaluate(result: RunResult, args, validator, hashes: dict, intent_id: str) -> tuple[dict, str]:
    stderr = result.stderr.decode("utf-8", errors="replace")
    try:
        text = result.stdout.decode("utf-8").replace("[end of text]", "")
        spec, parsed = extract_json(text)
    except UnicodeDecodeError:  # never repair model output into something parseable
        text = result.stdout.decode("utf-8", errors="replace").replace("[end of text]", "")
        spec, parsed = None, False
    timings = parse_timings(stderr)
    constrained = bool(args.grammar_schema)
    status = classify(result, constrained, parsed, timings, args.n_predict)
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
        "intent": intent_id,
        **hashes,
        "constrained": constrained,
        "sandbox_no_network": args.sandbox_no_network,
        "status": status,
        "constrained_ok": constrained and status == "ok",
        "exit_code": result.exit_code,
        "timed_out": result.timed_out,
        "output_overflow": sorted(result.overflow),
        "wall_s": result.wall_s,
        "output_bytes": len(text.encode("utf-8")),
        "json_parsed": parsed,
        "schema_valid": schema_valid,
        "first_schema_error": first_error,
        **timings,
    }
    consistent = timings_consistent(record)
    if consistent is not None:
        record["timings_consistent"] = consistent
        if not consistent:
            record.pop("tokens_per_s", None)
    return record, text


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
    ap.add_argument("--max-output-bytes", type=int, default=MAX_OUTPUT_BYTES)
    ap.add_argument("--limit", type=int, default=0, help="run only the first N intents")
    ap.add_argument("--sandbox-no-network", action="store_true",
                    help="macOS only: run llama under sandbox-exec with all network access denied")
    ap.add_argument("--no-time-wrapper", dest="time_wrapper", action="store_false",
                    help="do not wrap in /usr/bin/time -l (no peak RSS); used by tests")
    ap.add_argument("--save-outputs", action="store_true",
                    help="also write each raw model output next to --out (never commit these)")
    ap.add_argument("--out", required=True, type=pathlib.Path)
    args = ap.parse_args(argv[1:])

    actual = sha256(args.model)
    if actual != args.model_sha256.lower():
        print(f"model checksum mismatch: {actual}", file=sys.stderr)
        return 2
    hashes = {
        "model_sha256": actual,
        "full_schema_sha256": sha256(args.full_schema),
        "grammar_schema_sha256": sha256(args.grammar_schema) if args.grammar_schema else None,
        "prompt_sha256": sha256(args.prompt),
    }

    validator = None
    if Draft202012Validator is not None:
        validator = Draft202012Validator(json.loads(args.full_schema.read_text(encoding="utf-8")))

    system = args.prompt.read_text(encoding="utf-8")
    intents = json.loads(args.intents.read_text(encoding="utf-8"))["intents"]
    if args.limit:
        intents = intents[: args.limit]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as out, tempfile.TemporaryDirectory(prefix="genos-bench-") as tmp:
        for intent in intents:
            prompt_file = pathlib.Path(tmp, "prompt.txt")
            try:
                prompt_file.write_text(chat_prompt(system, intent["text"]), encoding="utf-8")
                result = run_bounded(build_command(args, prompt_file), args.timeout, args.max_output_bytes)
            finally:
                prompt_file.unlink(missing_ok=True)
            record, text = evaluate(result, args, validator, hashes, intent["id"])
            out.write(json.dumps(record) + "\n")
            out.flush()
            if args.save_outputs:
                args.out.with_suffix(f".{intent['id']}.output.txt").write_text(text, encoding="utf-8")
            print(json.dumps(record))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
