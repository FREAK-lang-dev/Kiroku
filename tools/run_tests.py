#!/usr/bin/env python3
"""Kiroku test runner (KI-001).

Runs the pin check and the differential harness self-test (KI-003), then
for each backend: the `freak test` suites, a
build of `ki`, CLI contract checks and paired Git cases
(harness/cases.py) against that binary, and the KI-002
capability probe (probes/run_probes.py) against its pinned verdicts.

  python3 tools/run_tests.py              # LLVM and C backends
  python3 tools/run_tests.py --backend c  # one backend

Needs `freak` (the pinned release) on PATH.
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BACKENDS = {"llvm": [], "c": ["--c"]}
# Keys of `ki doctor --env`, in order. Literal on purpose: this is the
# manifest contract the test pins, not a copy of the implementation.
MANIFEST_KEYS = [
    "kiroku.version", "kiroku.freak_pin", "kiroku.json_schema", "os", "arch",
    "freak.path", "freak.version", "freak.matches_pin",
    "git.path", "git.version", "git.minimum", "git.meets_minimum",
]
ENV = dict(os.environ, FREAK_PLAIN="1", NO_COLOR="1")


def run(cmd, **kw):
    return subprocess.run(cmd, cwd=ROOT, env=ENV, capture_output=True, text=True, **kw)


class Checks:
    def __init__(self):
        self.failures = []

    def expect(self, label, ok, detail=""):
        print(("  ok   " if ok else "  FAIL ") + label + ("" if ok else f": {detail}"))
        if not ok:
            self.failures.append(label)


def cli_contract(checks: Checks, ki: str):
    out = run([ki, "version"])
    checks.expect("version exits 0", out.returncode == 0, out.stderr)
    checks.expect("version line", out.stdout.startswith("ki (Kiroku) ") and " built with FREAK " in out.stdout, out.stdout)
    for args, label in (([], "no command"), (["frobnicate"], "unknown command"), (["doctor"], "doctor without a mode")):
        res = run([ki] + args)
        checks.expect(f"{label} exits 2 (usage)", res.returncode == 2, f"exit {res.returncode}")
        checks.expect(f"{label} keeps stdout empty", res.stdout == "", res.stdout)
    first = run([ki, "doctor", "--env"])
    second = run([ki, "doctor", "--env"])
    checks.expect("doctor --env exits 0", first.returncode == 0, first.stderr)
    checks.expect("doctor --env is reproducible", first.stdout == second.stdout, "two runs differ")
    keys = [line.split(": ", 1)[0] for line in first.stdout.splitlines()]
    checks.expect("doctor --env key order", keys == MANIFEST_KEYS, keys)
    js = run([ki, "doctor", "--env", "--json"])
    try:
        envelope = json.loads(js.stdout)
    except json.JSONDecodeError as error:
        checks.expect("doctor --env --json parses", False, str(error))
        return
    checks.expect("json schema 1", envelope.get("schema") == 1, envelope.get("schema"))
    checks.expect("json result keys", list(envelope.get("result", {})) == MANIFEST_KEYS, envelope.get("result"))
    text = dict(line.split(": ", 1) for line in first.stdout.splitlines())
    checks.expect("json matches text", envelope.get("result") == text, "values differ")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=sorted(BACKENDS), action="append")
    args = parser.parse_args()
    checks = Checks()
    pins = run([sys.executable, "tools/check_pins.py"])
    checks.expect("pins agree", pins.returncode == 0, pins.stdout + pins.stderr)
    harness = run([sys.executable, "harness/selftest.py"])
    checks.expect("differential harness self-test", harness.returncode == 0, harness.stdout[-3000:] + harness.stderr[-1000:])
    for backend in args.backend or ["llvm", "c"]:
        flags = BACKENDS[backend]
        print(f"== {backend} backend")
        suites = run(["freak", "test"] + flags)
        summary = [line for line in suites.stdout.splitlines() if " passed, " in line]
        checks.expect("freak test suites", suites.returncode == 0, (summary or [suites.stdout[-2000:]])[-1])
        out = ROOT / "build" / backend / "ki"
        out.parent.mkdir(parents=True, exist_ok=True)
        built = run(["freak", "build"] + flags + ["-o", str(out)])
        checks.expect("build ki", built.returncode == 0 and out.exists(), built.stdout[-2000:] + built.stderr[-2000:])
        if out.exists():
            cli_contract(checks, str(out))
            paired = run([sys.executable, "harness/cases.py", str(out)])
            checks.expect("ki matches git on the paired cases", paired.returncode == 0,
                          paired.stdout[-3000:] + paired.stderr[-1000:])
        probes = run([sys.executable, "probes/run_probes.py", "--backend", backend])
        checks.expect("KI-002 probe verdicts", probes.returncode == 0, probes.stdout[-3000:] + probes.stderr[-1000:])
    if checks.failures:
        print(f"{len(checks.failures)} check(s) failed")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
