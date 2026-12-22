# genOS Android host (spike, GO-003)

A minimal Jetpack Compose shell that opens on an emulator and shows a static placeholder. This module has no LLM, no Rust core, no FFI, no generated apps and no domain templates. Those arrive with GO-016 (FFI), GO-017 (generic renderer) and GO-024 (generation UX).

## Platform decisions

| Item | Value | Why |
| --- | --- | --- |
| `minSdk` | 26 (Android 8.0) | Wide reach for development; Compose supports it; no API below 26 is needed. Revisit when choosing the inference engine (GO-006) because engines may need a higher API level or 64-bit only |
| `targetSdk` | 37 | Current platform; lint `OldTargetApi` clean |
| `compileSdk` | 37.2 (`release(37) { minorApiLevel = 2 }`) | Required by current AndroidX (`androidx.core` 1.19 requires compileSdk ≥ 37) |
| Package / namespace | `org.genos.shell` | |
| Permissions | **none** declared | Local-first (threat model control C-12b). The merged manifest adds only AndroidX's signature-level `DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION` |
| Backup | `allowBackup=false`, plus data-extraction rules (Android 12+: `<cloud-backup>` and `<device-transfer>`) and full-backup rules (Android 11 and lower) that exclude all nine Auto Backup domains, including device-protected storage (`device_root`, `device_file`, `device_database`, `device_sharedpref`). On Android 12+, `allowBackup=false` does **not** stop device-to-device transfer; only the `<device-transfer>` rules do | User data must not leave the device through backup or device transfer. Enforced statically in CI by `tools/check_backup_rules.py` against the merged manifest |

Pinned build versions are in [`gradle/libs.versions.toml`](gradle/libs.versions.toml):

| Component | Version |
| --- | --- |
| Gradle (wrapper) | 9.9.4, `distributionSha256Sum` pinned |
| Android Gradle Plugin | 9.5.3 (built-in Kotlin support) |
| Kotlin Compose compiler plugin | 2.5.0 |
| Compose BOM | 2026.12.00 |
| activity-compose | 1.13.1 |
| JUnit | 4.13.2 |
| Java/Kotlin bytecode target | 17 (`jvmToolchain(17)`) |

## Prerequisites

- **JDK 17** (for the Kotlin/Java toolchain), plus any JDK 17+ to run Gradle. Gradle is not configured to download JDKs, so install JDK 17 yourself (for example Temurin 17). Android Studio's bundled JBR works if it is version 17 or newer.
- **Android SDK** with `platforms;android-37.2`, recent build-tools and platform-tools. Point to it with `ANDROID_HOME` or a git-ignored `android/local.properties` (`sdk.dir=/path/to/sdk`).
- **Emulator:** any AVD at API 26 or above. The spike was verified on an arm64 API 31 image (see Verification).
- No Rust or NDK yet.

## Commands

Run from `android/`:

```sh
./gradlew :app:assembleDebug            # build debug APK
./gradlew :app:testDebugUnitTest        # JVM unit tests
./gradlew :app:lintDebug                # Android lint
./gradlew :app:connectedDebugAndroidTest  # instrumentation test on a running emulator/device
./gradlew :app:installDebug && adb shell am start -n org.genos.shell/.MainActivity
```

## Wrapper integrity

`gradle/wrapper/gradle-wrapper.jar` is the only binary in this module. It is the official Gradle 9.9.4 wrapper, and its SHA-256 matches the value Gradle publishes at `https://services.gradle.org/distributions/gradle-9.9.4-wrapper.jar.sha256`:

```
621008afc4f5d59357fcf06ffa644dd5aade5e091bdc363742710445f73cdaf8  gradle/wrapper/gradle-wrapper.jar
```

To verify locally, run `shasum -a 256 gradle/wrapper/gradle-wrapper.jar`. The wrapper then checks the downloaded distribution against `distributionSha256Sum` (`b2e94884…9f9b`, from `gradle-9.9.4-bin.zip.sha256`). CI re-validates the jar with `gradle/actions/wrapper-validation` against Gradle's published checksums. Reviewers should treat any change to the wrapper jar or `gradle-wrapper.properties` as a supply-chain change.

## Verification (spike evidence, 2026-12-22)

Host: macOS 27.3 on Apple silicon. Gradle ran on Temurin 20.0.2, and the Kotlin/Java toolchain was Temurin 17.0.16.

| Check | Result |
| --- | --- |
| `:app:assembleDebug` | BUILD SUCCESSFUL |
| `:app:testDebugUnitTest` | 2 tests, 0 failures |
| `:app:lintDebug` | 0 errors; 1 warning (`MissingApplicationIcon`, accepted for the spike) |
| `:app:connectedDebugAndroidTest` on emulator `Pixel_3a_API_31` (Android 12, arm64-v8a, Google APIs Play Store image) | 1 test (`shellOpensAndShowsPlaceholder`), 0 failures |
| Manual launch `am start -W` | Status ok, cold start 837 ms on the emulator. Emulator timing is **not** representative of a phone |
| UI dump | Shows "genOS" and "Host shell spike — no core or model connected" |
| Requested permissions (`dumpsys package`) | Only `org.genos.shell.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION` (AndroidX, signature-level). No INTERNET |
| `tools/check_backup_rules.py` on both merged debug manifests | OK. 9 stdlib unit tests with synthetic manifests cover every missing domain in every section, `<include>`, partial paths, unknown domains, duplicates, a missing section, `allowBackup`/`backupAgent`/references, permissions and XML entities |
| Backup with synthetic data (manual; `bmgr` with `com.android.localtransport`) | A marker file was seeded via `run-as` into `files/`, `databases/`, `shared_prefs/`, the data root and device-protected `files/`. **Cloud** (`is_encrypted=true`): "Backup is not allowed". **Device-to-device** (`is_device_transfer=true`): current rules gave the transport no data (package rejected, nothing transferred). Control builds: with `<device-transfer>` emptied, D2D succeeded; with the **previous five-domain rules**, D2D transferred data (progress 3072 bytes, `Success`). The previous rules leaked device-protected storage, and this change fixes that |

**Physical reference device: not available.** No physical Android device was connected or available to this contributor during the spike (`adb devices` listed only the emulator). The physical-device gates in ROADMAP.md and GO-006/GO-042 remain open.

## Known limitations

- No launcher icon yet (lint `MissingApplicationIcon`).
- CI (`.github/workflows/android.yml`) runs on a hosted runner, read-only and without secrets or caches. It:
  - validates the Gradle wrapper checksum;
  - installs JDK 17 and SDK platform 37.2;
  - runs `assembleDebug`, unit tests and lint;
  - runs the backup-checker unit tests and verifies the merged manifest.
- **Not in CI:** the emulator instrumentation test and the `bmgr` backup/transfer checks. They need an emulator runner (a separately reviewed CI change) and ran locally only (see Verification). The `bmgr` local-transport D2D mode proved unreliable to automate: the transport picked up `backup_local_transport_parameters` only intermittently, so an automated check could pass without testing anything. It is recorded as manual evidence, not a gate.
- The release build is unsigned and unminified. Release signing stays a human-controlled step (docs/PR_REVIEW.md).
