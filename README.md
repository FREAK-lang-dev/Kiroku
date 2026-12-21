# Kiroku (記録)

A change-oriented version control system in FREAK with Git interoperability. The design is [RFC 0001](Kiroku-Technical-Plan.md).

**Status:** pre-0.1. There's a `ki` skeleton (KI-001) plus the KI-002 capability spike: SHA-1, SHA-256 framing, a bounded zlib inflate that reads real Git loose objects, and a probe of the platform adapters. See [docs/capability-spike.md](docs/capability-spike.md). The [differential harness](harness/README.md) (KI-003) compares commands with stock Git.

## Build and test

Needs the FREAK release pinned in `toolchain.toml` (0.16.1) and clang on PATH.

```sh
freak build              # builds src/main (the ki CLI)
./src/main version
./src/main doctor --env  # reproducible environment manifest (--json for the envelope)
python3 tools/run_tests.py   # pins, harness self-test, suites, CLI contract and probe, LLVM + C
```

CI (`.github/workflows/ci.yml`) downloads the pinned release, checks its SHA-256 and runs the same script.
