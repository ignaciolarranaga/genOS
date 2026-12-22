# Roadmap

This is an initial proposal, not a release promise. Estimates assume roughly 20–30 engineering hours per week and available Android hardware; independent contributors can accelerate bounded tasks. Re-estimate after M0 and local inference spike. Run security/testing throughout, not as an afterthought. The repo starts with documentation only.

| Milestone | Target window | Definition of done |
| --- | --- | --- |
| M0 — Foundation | Week 1 | Reproducible Cargo workspace, schema draft, local test fixtures, Android shell spike, threat model and PR controls. Emulator for UI; identify a dedicated physical device for benchmarks. |
| M1 — Deterministic runtime | Weeks 2–3 | Two manually authored specs run through compiler/interpreter, render, accept forms, calculate results and persist locally. Invalid specs cannot execute. |
| M2 — Generative MVP | Weeks 4–5 | Rust orchestrator + real local LLM adapter generate specs from intent; preview, validate, activate; two unrelated domains without domain templates; offline after provisioning. |
| M3 — Evolvability | Week 6 | Generate compatible updates, test transactional migrations, rollback and data preservation. Scoreboard tie-break and serve tracking added without losing records. |
| M4 — Alpha / hardening | Weeks 7–8 | Physical device end-to-end, golden/adversarial set, crash recovery, export/delete, dependency/security review and publish evaluation results. |
| M5 — Android Home | After alpha | Opt-in HOME role; coexist with native apps, system settings, emergency calls and accessibility. |
| M6 — Capabilities | After Home | Narrow, audited permissions for hardware and services, per-app consent and revocation. |
| M7 — Portable platform | Evidence-driven | Desktop/Linux host experiment, capability composition; evaluate Wasm only after isolation design. |
| M8 — AOSP distribution | Only if justified | Dedicated supported unlocked device, recovery images, security update process, driver/vendor compliance. Do not modify primary personal device. |

## MVP product acceptance

From an empty shell, generate an application for (A) personal expense tracking with categories and accurate totals and (B) sports scoring with state transitions and saved match history. Use generic primitives, not pre-built domain apps. The user can preview, activate, open, modify and inspect the application's permissions, version, and data. Normal runtime actions must work without invoking the model.

One physical Android reference device: ARM64, initially target 8GB+ RAM and 128GB storage; 12–16GB preferred for model experiments. Pixel or another compatible unlocked development device is a candidate, not a requirement before M1. Start with standard Android APK/application, no rooting or bootloader modification required. Model benchmark includes memory peaks, latency, heat, battery and hardware acceleration. An emulator is not representative of phone performance.

## Go/no-go quality gates (proposed)

- At least 30 supported synthetic intent tasks, 10 adversarial/out-of-scope cases.
- At least 90% valid specs by second attempt and 80% end-to-end functional task pass; first attempt success reported separately.
- 100% policy/isolation/rollback tests pass and no unresolved critical/high security findings; any meaningful authorization or data loss regression blocks release.
- Median <=20s and p95 <=60s for small-app creation on an explicitly documented reference phone, preliminary targets to recalibrate after measurement.
- No model calls for reopening/running persisted accepted apps. Airplane mode after model provisioning.
- Distinguish measured results, estimates and unavailable data. Record app revision, model, prompt, schema, device, seed/sampler and runtime.
- Freeze golden set; compare baseline and absolute gates; no changing tests to hide failures.

## Release policy

Alpha is a development APK, not a standalone secure OS. Publish device support, permission list, known shortcomings and test evidence. Human maintainer reviews release candidates. A future ROM is a separate track only after proof that launcher/API limitations justify it.

See [BACKLOG.md](BACKLOG.md) for actionable work.
