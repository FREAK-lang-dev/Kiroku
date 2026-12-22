#!/usr/bin/env python3
"""Paired cases: `ki` against stock Git on every fixture that applies.

  python3 harness/cases.py build/ki            # run them all
  python3 harness/cases.py build/ki linked     # only cases whose name contains "linked"

Every case is read-only: ki may not change a byte, mode or mtime. A
failure leaves its evidence in build/harness/<case>/.
"""
import concurrent.futures
import json
import os
import pathlib
import shutil
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fixtures import FIXTURES, REFUSED, UNSUPPORTED, build  # noqa: E402
from gitenv import frozen_env, run  # noqa: E402
from paired import Case, run_case  # noqa: E402

REPORTS = pathlib.Path(__file__).resolve().parent.parent / "build" / "harness"

# --show-toplevel is last: it is the one that fails without a work tree,
# and Git prints the earlier answers first.
QUESTIONS = ["--git-dir", "--absolute-git-dir", "--git-common-dir", "--show-prefix", "--show-cdup",
             "--is-bare-repository", "--is-inside-work-tree", "--is-inside-git-dir", "--is-shallow-repository",
             "--show-object-format", "--show-toplevel"]

WORDING = {"stderr": "the wording of Git's setup errors changes between Git releases"}

# Questions a case leaves out because Git releases disagree on the answer.
LEFT_OUT = {
    # From inside a relative $GIT_DIR: 2.43 says false, 2.56 says true.
    "git-dir-bare": {"--is-inside-git-dir"},
}

# (name, fixture, directory below the repo, environment)
PLACES = [
    ("subdirectory", "nested", "deep/er", {}),
    ("inner-repository", "nested", "inner", {}),
    ("empty-dotgit", "nested", "deep/empty-git", {}),
    ("dotgit-without-refs", "nested", "deep/no-refs", {}),
    ("inside-dotgit", "linear", ".git", {}),
    ("deep-inside-dotgit", "linear", ".git/refs/heads", {}),
    ("inside-bare", "bare", "refs", {}),
    ("inside-separate-git-dir", "gitfile", "../admin.git/objects", {}),
    ("primary-of-linked", "linked", "../primary", {}),
    ("inside-linked-git-dir", "linked", "../primary/.git/worktrees/repo", {}),
    ("bare-primary-of-worktree-config", "worktree_config", "../primary", {}),
    ("linked-git-dir-variable", "linked", ".", {"GIT_DIR": "@ROOT@/primary/.git/worktrees/repo"}),
    ("moved-tree-inside", "moved_tree", "../tree/sub", {"GIT_DIR": "@ROOT@/repo/.git"}),
    ("git-dir-absolute", "linear", "src", {"GIT_DIR": "@ROOT@/repo/.git"}),
    ("git-dir-relative", "linear", ".", {"GIT_DIR": ".git"}),
    ("git-dir-gitfile", "gitfile", ".", {"GIT_DIR": ".git"}),
    ("git-dir-bare", "bare", "refs", {"GIT_DIR": ".."}),
    ("git-dir-missing", "linear", ".", {"GIT_DIR": "nope"}),
    ("work-tree-only", "linear", ".", {"GIT_WORK_TREE": "src"}),
    ("work-tree-elsewhere", "linear", ".", {"GIT_DIR": ".git", "GIT_WORK_TREE": "@ROOT@/home"}),
    ("common-dir", "linear", ".", {"GIT_COMMON_DIR": "@ROOT@/repo/.git"}),
    ("ceiling-at-repo", "nested", "deep/er", {"GIT_CEILING_DIRECTORIES": "@ROOT@/repo"}),
    ("ceiling-above-repo", "nested", "deep/er", {"GIT_CEILING_DIRECTORIES": "@ROOT@"}),
    ("ceiling-is-cwd", "nested", "deep/er", {"GIT_CEILING_DIRECTORIES": "@ROOT@/repo/deep/er"}),
    ("ceiling-elsewhere", "nested", "deep/er", {"GIT_CEILING_DIRECTORIES": "relative:/nowhere"}),
]


def discovery_cases(ki):
    def case(name, fixture, cwd=".", env=None, **more):
        questions = [q for q in QUESTIONS if q not in LEFT_OUT.get(name, ())]
        return Case(f"discover-{name}", fixture, ["git", "rev-parse", *questions], [ki, "rev-parse", *questions],
                    cwd=cwd, env=env or {}, readonly=True, **more)
    for fixture in FIXTURES:
        yield case(fixture, fixture)
    for fixture in REFUSED:
        yield case(fixture, fixture, ignore=WORDING)
    for name, fixture, cwd, env in PLACES:
        yield case(name, fixture, cwd, env)


def unsupported_checks(ki):
    """What Kiroku can't read must be named and exit 5, never be guessed at."""
    for fixture in UNSUPPORTED:
        with tempfile.TemporaryDirectory(prefix="ki-unsupported-") as tmp:
            root = pathlib.Path(tmp) / "f"
            repo = build(fixture, root)
            env = frozen_env(root / "home")
            asked = run([ki, "rev-parse", "--git-dir"], repo, env)
            yield f"{fixture}: rev-parse exits 5 and names it", (
                asked.returncode == 5 and asked.stdout == b"" and fixture.encode() in asked.stderr), asked
            doctor = run([ki, "doctor", "--compat", "--json"], repo, env)
            envelope = json.loads(doctor.stdout)
            yield f"{fixture}: doctor --compat reports it", (
                doctor.returncode == 5 and envelope["errors"][0]["code"] == "repository-unsupported"
                and envelope["result"]["engine.discovery"].startswith("blocked")), doctor


def main():
    if len(sys.argv) not in (2, 3):
        print(__doc__)
        return 2
    ki = os.path.abspath(sys.argv[1])
    wanted = sys.argv[2] if len(sys.argv) == 3 else ""
    cases = [case for case in discovery_cases(ki) if wanted in case.name]
    shutil.rmtree(REPORTS, ignore_errors=True)
    failures = 0

    def expect(label, ok, detail):
        nonlocal failures
        print(("  ok   " if ok else "  FAIL ") + label + ("" if ok else f": {detail}"))
        failures += not ok

    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        for case, found in zip(cases, pool.map(lambda case: run_case(case, REPORTS), cases)):
            expect(case.name, not found, "".join(f"\n         {d.kind}: {d.detail}" for d in found))
    if not wanted:
        for label, ok, detail in unsupported_checks(ki):
            expect(label, ok, detail)
    print(f"{failures} case(s) failed; see {REPORTS}" if failures else f"{len(cases)} paired cases match")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
