#!/usr/bin/env python3
"""Summarize bench.py JSONL metrics into the GO-006 report table (Markdown).

Standard library only. Usage:
    python3 -I -B tools/inference-bench/summarize.py docs/research/go-006-results/*.jsonl

Schema validity is reported separately from constrained-run success: a
schema-valid output from a run whose grammar failed is *not* a constrained
success. Percentiles use the nearest-rank method; with n = 10, p95 is the max.

Decode throughput uses only records whose engine timings are consistent
(bench.timings_consistent, re-derived here so records written before that
field existed are covered). Excluded samples are counted in the table.
"""

from __future__ import annotations

import json
import math
import pathlib
import statistics
import sys
from collections import Counter

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from bench import timings_consistent  # noqa: E402


def nearest_rank(values: list[float], pct: float):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(pct / 100 * len(ordered)) - 1)]


def median(values):
    return statistics.median(values) if values else None


def summarize(records: list[dict]) -> dict:
    statuses = Counter(r["status"] for r in records)
    constrained = any(r["constrained"] for r in records)
    return {
        "n": len(records),
        "constrained": constrained,
        "constrained_ok": sum(r["constrained_ok"] for r in records) if constrained else None,
        "statuses": dict(sorted(statuses.items())),
        "json_parsed": sum(bool(r["json_parsed"]) for r in records),
        "schema_valid": sum(r["schema_valid"] is True for r in records),
        "schema_validated": all(r["schema_valid"] is not None for r in records),
        "wall_p50": nearest_rank([r["wall_s"] for r in records], 50),
        "wall_p95": nearest_rank([r["wall_s"] for r in records], 95),
        "tok_s_median": median([
            round(r["eval_tokens"] / (r["eval_ms"] / 1000), 1)
            for r in records
            if r.get("eval_ms", 0) > 0 and timings_consistent(r)
        ]),
        "timing_excluded": sum(timings_consistent(r) is False for r in records),
        "out_tokens_median": median([r["eval_tokens"] for r in records if "eval_tokens" in r]),
        "peak_rss_max": max((r["peak_rss_mib"] for r in records if "peak_rss_mib" in r), default=None),
        "hashes": sorted({(r["model_sha256"][:12], (r.get("grammar_schema_sha256") or "-")[:12]) for r in records}),
    }


def fmt(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def main(argv: list[str]) -> int:
    print("| File | n | Constrained OK | Status counts | JSON parses | Schema-valid | Wall p50 (s) "
          "| Wall p95 (s) | Decode tok/s (median) | Timing-inconsistent (excluded) | Output tokens (median) "
          "| Peak RSS (MiB) | model / grammar sha256 |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for path in argv[1:]:
        lines = pathlib.Path(path).read_text(encoding="utf-8").splitlines()
        s = summarize([json.loads(line) for line in lines if line.strip()])
        n = s["n"]
        print("| {} | {} | {} | {} | {}/{} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            pathlib.Path(path).stem, n,
            f"{s['constrained_ok']}/{n}" if s["constrained"] else "n/a",
            ", ".join(f"{k} {v}" for k, v in s["statuses"].items()),
            s["json_parsed"], n,
            f"{s['schema_valid']}/{n}" if s["schema_validated"] else "not validated",
            fmt(s["wall_p50"]), fmt(s["wall_p95"]), fmt(s["tok_s_median"]), s["timing_excluded"],
            fmt(s["out_tokens_median"]), fmt(s["peak_rss_max"]),
            "; ".join(f"{m} / {g}" for m, g in s["hashes"]),
        ))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
