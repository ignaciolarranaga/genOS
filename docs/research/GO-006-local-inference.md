# GO-006 — Local inference feasibility (host-only spike)

**Status:** first measurement, host only. **The physical-device gate is open**: nothing here was measured on an Android phone, and these numbers must not be read as phone performance. Desktop results only show that the pipeline (prompt → constrained decoding → schema validation) works, and how the candidate models compare *relative to each other*.

Date: 2026-12-22. All numbers below are measured unless marked *not measured*.

## Setup

| Item | Value |
| --- | --- |
| Host | Apple M1 Max (10 CPU cores), 32 GiB RAM, macOS 27.3. Metal GPU offload at llama.cpp defaults |
| Engine | llama.cpp build 8680 (`15f786e65`), ggml 0.9.11, Homebrew bottle. License MIT (repository license verified via the GitHub API) |
| Binary | `llama-completion`, `--temp 0 --seed 1 -n 1500`, ChatML prompt, one process per request (cold model load included in wall time) |
| Prompt | [`tools/inference-bench/prompt-v0.txt`](../../tools/inference-bench/prompt-v0.txt): AppSpec rules and one example; 621 prompt tokens; SHA-256 `6013ff05…c033` |
| Intents | [`tools/inference-bench/intents-v0.json`](../../tools/inference-bench/intents-v0.json): 10 synthetic prompt-iteration intents, deliberately separate from the held-out golden cases |
| Validation | Full AppSpec v0 JSON Schema from the GO-002 PR (#11; not yet merged), SHA-256 `c746f2982f77fdd2e62e3c501aef6066194de5974e7489259d16ca51c1b083a7`. That is byte-identical at #11 heads `d4ce3c6` through `87dd55d`. Validated with `jsonschema` 4.23.0 in a throwaway venv. Every metrics record carries the model, full-schema, grammar-schema and prompt SHA-256 |
| Harness | [`tools/inference-bench/bench.py`](../../tools/inference-bench/bench.py) (stdlib). It verifies the model's SHA-256 before running and never downloads anything. Capture is bounded to 256 KiB per stream, and the engine's whole process group is killed on timeout or overflow. Each request gets one explicit `status` (see below) |
| Peak memory | `/usr/bin/time -l` maximum resident set size of the llama process |

### Models (weights are not committed)

| Model | Source (pinned revision) | License | File SHA-256 (verified against Hugging Face LFS metadata) | Size |
| --- | --- | --- | --- | --- |
| Qwen2.5-0.5B-Instruct Q4_K_M | `Qwen/Qwen2.5-0.5B-Instruct-GGUF` @ `9217f5db79a2` | Apache-2.0 (model card + LICENSE file) | `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db` | 469 MiB |
| Qwen2.5-1.5B-Instruct Q4_K_M | `Qwen/Qwen2.5-1.5B-Instruct-GGUF` @ `91cad51170dc` | Apache-2.0 (model card + LICENSE file) | `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e` | 1066 MiB |

Not every Qwen2.5 size is Apache-2.0. For example, `Qwen/Qwen2.5-3B-Instruct-GGUF` declares `license: other` / `qwen-research` in its Hugging Face metadata. Check each model's own license before adding it. Other GGUF files already present on the host were **not** used, because their provenance could not be tied to a pinned source.

## Results

Wall time is end-to-end per request, including model load. With n = 10, p95 is effectively the maximum (nearest rank). The grammar variants are cumulative stages of [`make_generation_schema.py`](../../tools/inference-bench/make_generation_schema.py) applied to the full schema:

| Variant | Command | Grammar SHA-256 |
| --- | --- | --- |
| (a) the schema unchanged | (the schema file itself) | `c746f2982f77…83a7` |
| (b) boolean `true` subschemas → `{}` | `--through true` | `a386e9772d49…4e2d` |
| (c) (b) plus bounds capped at 8 items / 60 characters | `--through caps` | `1cc45328c93e…3fb9` |
| (d) (c) plus parent `required`/`properties` pushed into `oneOf` branches (the generation profile) | default | `d559a610185c…2207` |

**Constrained OK** counts runs where a grammar was requested and the run ended with status `ok`: exit 0, no grammar diagnostic, below the token limit, and strict JSON. It is reported separately from schema validity. A run whose grammar failed is never a constrained success, even when its (unconstrained) output happens to be valid.

| Configuration | n | Constrained OK | Run status | JSON parses (strict) | Schema-valid | Wall p50 (s) | Wall p95 (s) | Decode tok/s (median) | Output tokens (median) | Peak RSS (MiB) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5B, unconstrained | 10 | n/a | ok 2, invalid_json 8 | 2/10 | 1/10 | 2.21 | 3.18 | 225 | 273 | 957 |
| 0.5B, (a) raw schema as grammar | 10 | **0/10** | nonzero_exit 10 | 0/10 | 0/10 | 0.66 | 0.68 | — | — | 42 |
| 0.5B, (b) `true`→`{}` only | 10 | **0/10** | grammar_failed 10 | 2/10 | 1/10 | 2.19 | 3.74 | 223 | 273 | 954 |
| 0.5B, (c) (b) + capped bounds | 10 | 10/10 | ok 10 | 10/10 | 0/10 | 2.71 | 6.41 | 224 | 318 | 1026 |
| **0.5B, (d) generation profile** | 10 | 10/10 | ok 10 | 10/10 | **10/10** | 2.68 | 3.20 | 224 | 345 | 988 |
| 1.5B, unconstrained | 10 | n/a | invalid_json 10 | 0/10 | 0/10 | 3.76 | 5.75 | 154 | 378 | 2067 |
| 1.5B, (a) raw schema as grammar | 10 | **0/10** | nonzero_exit 10 | 0/10 | 0/10 | 0.67 | 0.68 | — | — | 42 |
| 1.5B, (b) `true`→`{}` only | 10 | **0/10** | grammar_failed 10 | 0/10 | 0/10 | 3.73 | 6.22 | 153 | 378 | 2067 |
| 1.5B, (c) (b) + capped bounds | 10 | 10/10 | ok 10 | 10/10 | 0/10 | 5.26 | 10.33 | 151 | 571 | 2140 |
| **1.5B, (d) generation profile** | 10 | 10/10 | ok 10 | 10/10 | **10/10** | 3.25 | 4.24 | 153 | 322 | 2099 |
| 1.5B, unconstrained, network denied | 3 | n/a | invalid_json 3 | 0/3 | 0/3 | 4.26 | 5.78 | 153 | 423 | 2069 |
| **1.5B, generation profile, network denied** | 3 | 3/3 | ok 3 | 3/3 | **3/3** | 3.73 | 4.77 | 153 | 331 | 2097 |

Raw per-request metrics (no model output, no prompts) are in [`go-006-results/`](go-006-results/). The table is generated from them by [`summarize.py`](../../tools/inference-bench/summarize.py). Across all 106 requests there were 0 timeouts and 0 output overflows.

**Timing consistency.** In 6 of the 106 records, llama.cpp's own perf counters report a prompt or decode duration longer than the harness-measured wall time of the whole process, for example 704 418 ms of decode in a 2.67 s run (q05 profile, B07). That is physically impossible, so those engine timings are invalid. Re-running the same request six times gave consistent timings (about 1.59 s decode, 2.66 s wall), so the glitch is intermittent and was not reproduced. The rule (`bench.timings_consistent`) treats prompt plus decode above wall time or above the engine's reported total, by more than 50 ms, as inconsistent. Such samples keep their raw values for audit but are excluded from decode throughput. One sample each was excluded from 0.5B unconstrained, 0.5B (b), 0.5B (d), 1.5B (b), 1.5B (c) and 1.5B (d), and only one median changed (224 → 225 tok/s). Wall time, peak RSS and token counts come from the harness or `/usr/bin/time`, so they are unaffected.

**Rerun note.** An earlier version of this spike used a profile transform that also rewrote boolean *data* values (`"const": true` on `confirm`, and `"uniqueItems": true`) to `{}`, which changes their meaning. The transform now touches only subschema positions, intersects parent and branch constraints instead of letting the branch replace the parent, and rejects unsupported constructs. The corrected (d) profile differs from the old one in exactly those three places. All 106 requests were rerun with the corrected tools on 2026-12-22, and the old metrics were replaced. The conclusions did not change.

**Beyond schema validity** (heuristic, not the compiler): [`check_references.py`](../../tools/inference-bench/check_references.py) checks that every entity, field, state, screen and action reference resolves. On the 10 schema-valid (d) outputs per model, **10/10 fully resolve for the 1.5B** model. For the 0.5B model only **4/10** do; the other 6 list or set fields their entity does not define (for example `label`). Outputs were saved locally with `--save-outputs` and are not committed. No output requested a capability beyond `storage:self`/`ui` (the schema forbids it). Behavioral correctness was **not** evaluated. That requires the golden dataset (GO-005) and the replay runner (GO-025).

## Findings

1. **Unconstrained output is not usable as-is.** Both models often wrapped JSON in Markdown fences despite the instructions. With fences stripped, 4/10 (0.5B) and 8/10 (1.5B) parsed, but only one output overall was schema-valid. Constrained decoding is required.
2. **The AppSpec schema cannot be used directly as a llama.cpp grammar.** With build 8680, each issue was measured in 20 runs:
   - (a) Boolean subschemas (`"id": true`) are rejected ("Unrecognized schema: true"), and the process exits 1 before generating.
   - (b) Large bounds (`maxItems: 1000`, `maxLength: 4096`) fail grammar parsing ("number of repetitions exceeds sane defaults").
   - (c) Parent-level `required`/`properties` next to `oneOf` are not applied to the branches, so constrained output omitted `id`/`op` in actions (0/20 valid).
3. **Silent fallback.** In configuration (b), grammar parsing failed in 20/20 runs, yet `llama-completion` printed the error to stderr, **still generated unconstrained output and exited 0**. The parse and validity rates match the unconstrained rows. The harness now records these runs as `grammar_failed` (0/20 constrained OK), not as successes. An adapter (GO-021) must treat a grammar failure as a hard error, for example by preparsing the grammar or by checking for the diagnostic, and never trust the exit code alone.
4. **A derived generation profile fixes constrained decoding.** [`make_generation_schema.py`](../../tools/inference-bench/make_generation_schema.py) replaces `true` *subschemas* with `{}`, caps the bounds (8 items, 60 characters; a cap below a declared minimum is rejected) and pushes parent `required`/`properties` into `oneOf` branches as an exact intersection (for example a parent `enum` with a branch `const` becomes the `const`). Unsupported keywords and non-mergeable conflicts are rejected, not passed through. Within the supported keyword subset listed in the tool, stages 1 and 3 are *designed* to preserve the accepted language, and stage 2 only narrows it. That is checked by differential tests with `jsonschema` on synthetic documents, not proven in general. With it, both models produced 20/20 schema-valid AppSpecs. The profile is only a decoding aid. Outputs are still validated against the full schema, and the compiler and policy remain authoritative. The caps also limit app size, which is fine for the MVP's small apps and must be revisited for larger ones.
5. **Offline after provisioning works.** Runs under `sandbox-exec` with `(deny network*)` produced byte-identical outputs to the corresponding network-enabled runs (B01–B03, compared with `cmp`, for both the unconstrained and profile configurations). In the same sandbox, a control `curl https://huggingface.co` failed with "Could not resolve host" (exit 6), which confirms the sandbox really blocked networking.
6. **Size versus quality:** the 1.5B model costs about 2.1× the peak memory (about 2.1 GiB versus 1.0 GiB) and decodes slower, but its outputs were internally consistent, where the 0.5B model's mostly were not. End-to-end latency was similar because output length dominates.

## Engine comparison

| Engine | License (verified) | Status | Structured output | Android integration notes |
| --- | --- | --- | --- | --- |
| llama.cpp / ggml | MIT | **Measured (host)** | JSON-schema → GBNF grammar (with the limits above) | C/C++ with an NDK build; JNI or a Rust FFI binding needed. GGUF models. Widely used on Android, but not verified here |
| LiteRT-LM (Google AI Edge) | Apache-2.0 | *Not measured* | Not evaluated | Has a Kotlin API (ARCHITECTURE.md reference). Needs its own model format and an evaluation of constrained decoding |
| MLC LLM | Apache-2.0 | *Not measured* | Not evaluated | Compiled model libraries; Android SDK exists |
| QVAC | *Not verified* (repository not located via the API) | *Not measured* | Not evaluated | Listed in ARCHITECTURE.md as a candidate; needs a primary-source license check |

## Gates and what is still missing

| GO-006 acceptance item | State |
| --- | --- |
| Compare engines/models and licenses | Partial: 1 engine × 2 models measured; 3 engines listed with licenses, but not measured |
| Air-gapped after provisioning | **Measured on host**: network-denied runs succeed |
| Real device vs host stats distinguished | Host only. **Physical-device gate open**: no Android device was available. No emulator numbers were collected, because emulators are not representative (ROADMAP.md) |
| Structured output, latency, peak RAM, failures | Measured on host (tables above) |
| No proprietary assets checked in | No weights, prompts with personal data or model outputs are committed. Only metrics, harness and synthetic intents |

## Recommendation (provisional)

- Use **llama.cpp + Qwen2.5-1.5B-Instruct Q4_K_M + a generation-profile grammar** as the first GO-021 candidate, *conditional on* a physical-device run. On the device, measure p50/p95 latency, peak RSS against the 8 GiB reference phone, thermal behavior, and Vulkan or CPU-only throughput.
- GO-021 must hard-fail on grammar conversion or parse errors (finding 3), verify the model SHA-256 before loading, and keep `-n` and the byte bound aligned with GO-020's `Limits`.
- Before committing to an engine, run the same harness against LiteRT-LM, since it has native Kotlin integration. Compare it with the same intents, the same validation and the same metrics.
- Keep the prompt/profile pair versioned. Golden-set results (GO-025) decide quality; this spike only measured schema validity.

## Reproduce

```sh
# 1. Provision (outside the repo) and verify checksums
curl -L -o qwen2.5-1.5b-instruct-q4_k_m.gguf \
  https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf
shasum -a 256 qwen2.5-1.5b-instruct-q4_k_m.gguf   # 6a1a2eb6…407e

# 2. Generation profile from the AppSpec schema (expect sha256 d559a610…2207 for #11's schema c746f298…83a7)
python3 -I -B tools/inference-bench/make_generation_schema.py schemas/appspec-v0.schema.json /tmp/profile.json
#    Variants (b) and (c): add --through true / --through caps

# 3. Run (jsonschema in a throwaway venv enables the schema_valid column).
#    Omit --grammar-schema for unconstrained; pass the schema itself for variant (a).
venv/bin/python -I -B tools/inference-bench/bench.py \
  --model qwen2.5-1.5b-instruct-q4_k_m.gguf \
  --model-sha256 6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e \
  --full-schema schemas/appspec-v0.schema.json --grammar-schema /tmp/profile.json \
  --out /tmp/q15.jsonl --save-outputs [--sandbox-no-network] [--limit 3]

# 4. Tables and the reference heuristic
python3 -I -B tools/inference-bench/summarize.py /tmp/*.jsonl
python3 -I -B tools/inference-bench/check_references.py /tmp/q15.B*.output.txt
```

The tools have 53 unit tests that need no model, engine or network: 50 stdlib tests, plus 3 differential tests that run when `jsonschema` is importable. They cover the profile transform (including true-valued data keywords, conflicting parent/branch constraints and unsupported inputs), strict JSON (fences, NaN/Infinity, `1e999`, duplicate keys, BOM, trailing data, deep nesting, invalid UTF-8), run classification and timing consistency (including a regression over the committed records), and the reference heuristic and summarizer. A fake engine drives the real subprocess path for timeout, output overflow, a grandchild holding the pipes, a missing engine binary, non-zero exit, grammar failure, the length limit and prompt cleanup. The differential tests compare full-schema and profile acceptance on valid and invalid documents. They cover parent/branch intersections, `const: true`, `uniqueItems: true` and the caps, and they fail if the old `const: true` → `{}` rewrite comes back. Run them with `python3 -I -B -m unittest discover -s tools/inference-bench -p 'test_*.py'`. Wiring them into CI is left to a separately reviewed workflow change.

`schemas/appspec-v0.schema.json` arrives with GO-002 (#11). Until it merges, take it from that PR.

## Limitations

- Host-only, 10 intents per configuration, deterministic sampling (temperature 0), one run each. Variance across seeds and temperatures was not measured.
- Each request reloads the model, so warm-server latency would be lower. Prompt processing used Metal, which a phone will not match.
- "Reference-consistent" comes from a heuristic script (`check_references.py`), not the GO-011 compiler. Outside an action or component it only checks that a referenced field exists on *some* entity.
- Wall times were measured on a developer machine running other work, so treat them as indicative only.
- The intents are prompt-iteration data. Do not reuse them as held-out evaluation.
