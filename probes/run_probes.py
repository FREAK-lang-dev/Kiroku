#!/usr/bin/env python3
"""Build and run the KI-002 capability probe and check its verdicts.

  python3 probes/run_probes.py              # LLVM and C backends
  python3 probes/run_probes.py --backend c

The probe is a standalone program, so it is copied into a temporary build
directory outside this Hangar project before `freak build`. The scratch
directory it probes is prepared here (a non-UTF-8 file name, a symlink and
a one-commit Git repository). Exit 1 if any yes/no verdict differs from
probes/expected.txt. Linux/macOS only: it creates a byte-named file.
"""
import argparse
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
BACKENDS = {"llvm": [], "c": ["--c"]}
ENV = dict(os.environ, FREAK_PLAIN="1", NO_COLOR="1")
# The scratch repository must not see the user's Git configuration (commit
# signing, hooks, templates): no system or global file, no XDG one and no
# GIT_CONFIG_COUNT/KEY/VALUE entries passed down from the caller.
GIT_ENV = dict({k: v for k, v in ENV.items() if not k.startswith("GIT_CONFIG_")}, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, XDG_CONFIG_HOME=os.devnull, GIT_AUTHOR_NAME="probe", GIT_AUTHOR_EMAIL="probe@kiroku.invalid",
               GIT_COMMITTER_NAME="probe", GIT_COMMITTER_EMAIL="probe@kiroku.invalid")


def expected():
    rows = {}
    for line in (HERE / "expected.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            name, verdict = line.split()
            rows[name] = verdict
    return rows


def prepare(scratch: pathlib.Path):
    (scratch / "odd").mkdir(parents=True)
    with open(os.fsencode(scratch / "odd") + b"/bad-\xff.txt", "wb") as handle:
        handle.write(b"x")
    (scratch / "odd" / "fine.txt").write_text("y")
    os.symlink("target", scratch / "link")
    subprocess.run(["git", "init", "-q", str(scratch / "repo")], check=True, env=GIT_ENV)
    subprocess.run(["git", "-C", str(scratch / "repo"), "commit", "-q", "--allow-empty", "-m", "probe"], check=True, env=GIT_ENV)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=sorted(BACKENDS), action="append")
    args = parser.parse_args()
    want = expected()
    git = shutil.which("git")
    failures = 0
    for backend in args.backend or ["llvm", "c"]:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            build = tmp / "build"
            build.mkdir()
            shutil.copyfile(HERE / "capabilities.fk", build / "capabilities.fk")
            built = subprocess.run(["freak", "build", "capabilities.fk", *BACKENDS[backend], "-o", "capabilities"],
                                   cwd=build, env=ENV, capture_output=True, text=True)
            if built.returncode != 0:
                print(f"== {backend}: probe build FAILED\n{built.stdout[-3000:]}{built.stderr[-2000:]}")
                failures += 1
                continue
            scratch = tmp / "scratch"
            prepare(scratch)
            ran = subprocess.run([str(build / "capabilities"), str(scratch), git], env=ENV, capture_output=True, text=True)
            print(f"== {backend} backend (exit {ran.returncode})")
            print(ran.stdout, end="")
            got = {}
            for line in ran.stdout.splitlines():
                parts = line.split(" ", 2)
                if len(parts) >= 2:
                    got[parts[0]] = parts[1]
            for name, verdict in want.items():
                if got.get(name) != verdict:
                    print(f"  MISMATCH {name}: expected {verdict}, got {got.get(name)}")
                    failures += 1
            for name in got.keys() - want.keys():
                print(f"  UNPINNED {name}: add it to probes/expected.txt")
                failures += 1
            if ran.returncode != 0:
                failures += 1
    print("probe verdicts match" if not failures else f"{failures} probe problem(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
