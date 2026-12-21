#!/usr/bin/env python3
"""Does the harness itself work? (KI-003 definition of done)

1. Fixtures are deterministic: HEAD and refs match pinned IDs.
2. Git against itself shows no difference on every fixture.
3. Each deliberate defect below is reported as exactly the kinds listed.

  python3 harness/selftest.py
"""
import concurrent.futures
import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fixtures import FIXTURES, build  # noqa: E402
from gitenv import frozen_env, git  # noqa: E402
from paired import Case, run_case  # noqa: E402

# HEAD per fixture. Literal on purpose: these are the expected results of
# the recipes. They change only when a recipe in fixtures.py changes; rerun
# this script and copy the reported value after checking the recipe diff.
PINNED_HEADS = {
    "linear": "7cebaf5ea97b66eff14f1a5d1f83dc78fdfbd178",
    "merge": "ccaf6279761e50f0e68c801ff780477ec4758f19",
    "tags": "bdc76d9d5d03b446dc5c4ece2d4c9726e06c15df",
    "packed": "ccaf6279761e50f0e68c801ff780477ec4758f19",
    "bare": "5ba9e1124041f381f1633aef3781bcd74e95e5e5",
    "unborn": "",
    "detached": "5ba9e1124041f381f1633aef3781bcd74e95e5e5",
    "gitfile": "5ba9e1124041f381f1633aef3781bcd74e95e5e5",
    "linked": "a1beaa89a59b443051ee6dcdf101c2c894d90115",
    "sha256": "83fb32fca4e75f61ebb44740996ad7b3466fb2601d8a2c2f36ee751cb149d0e9",
}

SWAP_PARENTS = """
set -e
new=$(git cat-file commit HEAD | awk '
  /^parent / && !done { held[++n] = $0; next }
  !done && n { for (i = n; i > 0; i--) print held[i]; done = 1 }
  { print }' | git hash-object -t commit -w --stdin)
git update-ref refs/heads/main "$new"
"""
LOG = ["git", "log", "--format=%H %P"]
TOUCH_NOTHING = ["git", "rev-parse", "HEAD"]


def sh(script):
    return ["sh", "-c", script]


# (name, fixture, reference, candidate, readonly, expected kinds)
MUTANTS = [
    ("stdout-byte", "linear", LOG, sh("git log --format='%H %P' | tr a b"), False, {"stdout"}),
    ("stdout-missing-newline", "linear", TOUCH_NOTHING, sh('printf %s "$(git rev-parse HEAD)"'), False, {"stdout"}),
    ("stdout-parent-order", "merge", LOG,
     sh("git log --format='%H %P' | awk 'NF==4 { t=$3; $3=$4; $4=t } { print }'"), False, {"stdout"}),
    ("stderr-chatter", "linear", TOUCH_NOTHING, sh("echo note >&2; git rev-parse HEAD"), False, {"stderr"}),
    ("exit-status", "linear", TOUCH_NOTHING, sh("git rev-parse HEAD; exit 3"), False, {"exit"}),
    ("mode-lost", "linear", TOUCH_NOTHING, sh("chmod 644 tools/build.sh; git rev-parse HEAD"), False, {"mode"}),
    ("mode-staged", "linear", ["git", "add", "-A"], sh("git update-index --chmod=-x tools/build.sh"), False, {"index"}),
    ("content", "linear", TOUCH_NOTHING, sh("echo x >> README.md; git rev-parse HEAD"), False, {"worktree"}),
    ("link-became-file", "linear", TOUCH_NOTHING,
     sh("rm current; printf src/lexer.fk > current; git rev-parse HEAD"), False, {"worktree"}),
    ("stray-file", "linear", TOUCH_NOTHING, sh("touch stray; git rev-parse HEAD"), False, {"worktree"}),
    ("ref-moved", "merge", ["git", "branch", "new"], ["git", "branch", "new", "HEAD~1"], False, {"refs"}),
    ("head-detached", "linear", ["true"], ["git", "checkout", "-q", "--detach"], False, {"head"}),
    ("parent-order", "merge", ["true"], sh(SWAP_PARENTS), False, {"parent-order", "refs"}),
    ("commit-message", "linear", ["git", "commit", "-q", "--allow-empty", "-m", "a"],
     ["git", "commit", "-q", "--allow-empty", "-m", "b"], False, {"commits", "refs"}),
    ("tag-object", "tags", ["git", "tag", "-a", "-m", "a", "t"], ["git", "tag", "-a", "-m", "b", "t"], False,
     {"refs", "objects"}),
    ("readonly-write", "linear", TOUCH_NOTHING, sh("touch .git/ki-cache; git rev-parse HEAD"), True, {"side-effect"}),
    ("readonly-mtime", "linear", TOUCH_NOTHING, sh("touch -d @0 .git/index; git rev-parse HEAD"), True, {"side-effect"}),
]


def check_fixture(name):
    with tempfile.TemporaryDirectory(prefix="ki-fixture-") as tmp:
        root = pathlib.Path(tmp) / "f"
        repo = build(name, root)
        env = frozen_env(root / "home")
        head = "" if name == "unborn" else git(repo, env, "rev-parse", "HEAD").decode().strip()
        git(repo, env, "fsck", "--strict", "--no-dangling")
        listing = git(repo, env, "for-each-ref")
        with_rebuild = pathlib.Path(tmp) / "g"
        again = build(name, with_rebuild)
        same = git(again, frozen_env(with_rebuild / "home"), "for-each-ref") == listing
    return head, same


def main():
    failures = 0

    def expect(label, ok, detail=""):
        nonlocal failures
        print(("  ok   " if ok else "  FAIL ") + label + ("" if ok else f": {detail}"))
        failures += not ok

    expect("every fixture is pinned", PINNED_HEADS.keys() == FIXTURES.keys(),
           sorted(PINNED_HEADS.keys() ^ FIXTURES.keys()))
    controls = [Case(f"control-{name}", name, ["git", "for-each-ref"], ["git", "for-each-ref"], readonly=True)
                for name in FIXTURES]
    mutants = [Case(name, fixture, reference, candidate, readonly=readonly)
               for name, fixture, reference, candidate, readonly, _ in MUTANTS]
    # Every case builds its own repositories, so they can run side by side.
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        fixtures = pool.map(check_fixture, FIXTURES)
        control_runs = pool.map(run_case, controls)
        mutant_runs = pool.map(run_case, mutants)
        for name, (head, same) in zip(FIXTURES, fixtures):
            expect(f"fixture {name} is reproducible", head == PINNED_HEADS.get(name) and same,
                   f"HEAD {head}, refs same: {same}")
        for case, found in zip(controls, control_runs):
            expect(f"git matches itself on {case.fixture}", not found, found)
        for (name, *_, kinds), found in zip(MUTANTS, mutant_runs):
            expect(f"catches {name}", {d.kind for d in found} == kinds,
                   f"expected {sorted(kinds)}, got {[tuple(d) for d in found]}")
    print(f"{failures} check(s) failed" if failures else "harness self-test passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
