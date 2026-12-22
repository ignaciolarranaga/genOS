# Quality and evaluation plan

## Principle

Measure whether generated software works, not only whether a model returns valid syntax. Evals apply to generation, compilation, runtime, migration, policy and user outcome. A "pass" is evidence from independent deterministic assertions or explicit human UX checks, never self-judgment by the generating model.

## Golden set

Start with 30 supported tasks across at least five domains (expense tracker, scoreboard, book inventory, workouts, tasks/notes), plus at least 10 hostile/unsupported requests. Each record includes ID, intent, schema version, supported capabilities, initial synthetic state, action sequence, expected observable results, expected denied effects, pass rules and severity. No personal or real sensitive data. Separate held-out tests from prompt iteration. Avoid domain templates.

Example: create scoreboard, register points until a set completes, save match, restart, add tie-break/serve tracking, verify prior matches remain unchanged. Use representative test cases around deuce, ties and transitions, with explicitly specified scoring rules.

For generated applications, compare expected state transitions, data, totals, UI actions and denied requests. Replays use stored model outputs for repeatable core regressions without inference. Actual engine/model tests use fresh local inference, recording configuration and stochastic variance.

## Initial gates (proposed, not measured)

| Metric | Gate |
| --- | --- |
| Valid AppSpec after <=2 attempts | >=90%, report first attempt separately |
| Full task behavioral success | >=80% of supported golden tasks |
| Policy, data isolation, safe rollback | 100% designated tests; security failures block |
| Real-device generation latency | p50 <=20s, p95 <=60s for small specs, provisional |
| Runtime independence | Open and operate accepted apps without LLM/network |
| Stability | Baseline lock and no unexplained regression; high-risk tests are absolute |

Report unsupported cases separately, never count plausible-sounding refusals as successful in-scope apps. Failed generation or timeout is a failure, not discarded. For every run store versioned dataset, model identifier/hash, engine, sampler/seed if available, prompt and schema versions, runtime commit, device/OS, metric definition, token counts, repair rates, memory peak, thermal/power observation, failure reasons and raw synthetic artifacts where safe.

## Test layers

1. Unit: parser, compiler, policy, scopes, interpreter, migration, error handling.
2. Property/fuzz: malformed JSON, AST depth/size, numeric edge cases, unknown ops, reference graphs.
3. Contracts: FFI ownership, cancellation, serialization and adapter failures.
4. Integration: transaction failure, restart, end-to-end render/actions and offline persistence.
5. Adversarial: trust boundary violations, capability escalation, prompt injection via imported data, exhaustion, replay/stale patches, cross-app access.
6. Model: structured output, functional evaluation, version drift, quantization/device compatibility.
7. Human/device: accessible UI, interaction latency, thermal, CPU/GPU/NPU and battery real hardware.

Use frozen baselines alongside absolute minimum thresholds. Updating gold labels or gates requires explicit justification and independent review. Do not weaken tests to get green CI. Report unknown/not run separately from success.
