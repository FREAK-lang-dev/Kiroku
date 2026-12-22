#!/usr/bin/env python3
"""Does the harness itself work? (KI-003 definition of done)

1. Fixtures are deterministic: HEAD and refs match pinned IDs.
2. Git against itself shows no difference on every fixture.
3. Each deliberate defect below is reported as exactly the kinds listed.

  python3 harness/selftest.py
"""
import concurrent.futures
import hashlib
import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fixtures import FIXTURES, build  # noqa: E402
from gitenv import frozen_env, git, run  # noqa: E402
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
    "nested": "277ff77529f950c2b9678a3e248f9a2a1909fe15",
    "linked_dotgit": "5ba9e1124041f381f1633aef3781bcd74e95e5e5",
    "shallow": "1f40e5c713ddd215a651b61edf35dc857c60800f",
    "alternates": "8c1fe0a62a51344b467e9f3a611f4ee904a14a0b",
    "worktree_config": "a1beaa89a59b443051ee6dcdf101c2c894d90115",
    "moved_tree": "5ba9e1124041f381f1633aef3781bcd74e95e5e5",
    "bare_dotgit": "5ba9e1124041f381f1633aef3781bcd74e95e5e5",
    "version_one": "5ba9e1124041f381f1633aef3781bcd74e95e5e5",
    "ignored_extension": "",
}

# SHA-256 of `git for-each-ref` per fixture, so a changed tag object shows
# up even when HEAD stays the same. Same update procedure as above.
PINNED_REFS = {
    "linear": "ecad36f0e6351d618b4afb7cc81de2e073c067f93716759ffec955187b16de12",
    "merge": "f6f218eed520f95c6828e4dfca332d49f7fc7448cdb6ae16d1c3eaa06ac53752",
    "tags": "95ce2cf4ccd9e0140bd855e8f2236b232ef16c30c3bff923a9975ba701f61a1c",
    "packed": "ce9aacc28e64ec58ae5ef1280362346a06b4c82488a23ab8d3d3c3e554764205",
    "bare": "e8ccfb645afaafcb5d4eed4617546f09008d33ab95f1f3db1b7c764edba4b49d",
    "unborn": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "detached": "98f0678353058e146beb4ce5e6e048a322208d9ccac1dbf6b7d1730c9c802a72",
    "gitfile": "e8ccfb645afaafcb5d4eed4617546f09008d33ab95f1f3db1b7c764edba4b49d",
    "linked": "2abf7e45f43869e2e785ac22c524ef219df2b194fde1cc3259249fdc5b69dfa2",
    "sha256": "e2372fd91e2f8f20959543b3686979ec5ee450c567cdcdc39e6d47e6a7e30fb8",
    "nested": "8927cb305139d73945e13a6b6f338f2e44a2c0b19d99dfab07c2647e7382ff22",
    "linked_dotgit": "e8ccfb645afaafcb5d4eed4617546f09008d33ab95f1f3db1b7c764edba4b49d",
    "shallow": "d0b589e98b8a6a3ff40321f265d1e600edc9a875267974adba8e84c13c3aad4d",
    "alternates": "346f885e69d69f75fe2ac5a9d8af10725ba6a01a48636beb34baf72f2ad4f503",
    "worktree_config": "2abf7e45f43869e2e785ac22c524ef219df2b194fde1cc3259249fdc5b69dfa2",
    "moved_tree": "e8ccfb645afaafcb5d4eed4617546f09008d33ab95f1f3db1b7c764edba4b49d",
    "bare_dotgit": "e8ccfb645afaafcb5d4eed4617546f09008d33ab95f1f3db1b7c764edba4b49d",
    "version_one": "e8ccfb645afaafcb5d4eed4617546f09008d33ab95f1f3db1b7c764edba4b49d",
    "ignored_extension": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
}

# Replace README.md's loose blob by other valid zlib data under its old name.
CORRUPT_BLOB = """
set -e
blob=$(git rev-parse HEAD:README.md)
other=$(git rev-parse HEAD:src/lexer.fk)
path() { echo ".git/objects/$(echo $1 | cut -c1-2)/$(echo $1 | cut -c3-)"; }
chmod u+w "$(path $blob)"
cat "$(path $other)" > "$(path $blob)"
"""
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
    ("intent-to-add-lost", "linear", sh("touch new; git add -N new"), sh("touch new; git add new"), False, {"index"}),
    ("skip-worktree-lost", "linear", ["git", "update-index", "--skip-worktree", "README.md"], ["true"], False,
     {"index"}),
    ("other-worktree", "linked", ["true"], sh("echo broken > ../primary/file"), False, {"worktree"}),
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
    ("corrupt-blob", "linear", ["true"], sh(CORRUPT_BLOB), False, {"integrity"}),
    ("broken-head", "linear", ["true"], sh("echo broken > .git/HEAD"), False, {"unreadable"}),
    ("broken-index", "linear", ["true"], sh("echo xx > .git/index"), False, {"unreadable"}),
    ("readonly-write", "linear", TOUCH_NOTHING, sh("touch .git/ki-cache; git rev-parse HEAD"), True, {"side-effect"}),
    ("readonly-mtime", "linear", TOUCH_NOTHING, sh("touch -d @0 .git/index; git rev-parse HEAD"), True, {"side-effect"}),
]


def check_fixture(name):
    with tempfile.TemporaryDirectory(prefix="ki-fixture-") as tmp:
        root = pathlib.Path(tmp) / "f"
        repo = build(name, root)
        env = frozen_env(root / "home")
        head = run(["git", "rev-parse", "-q", "--verify", "HEAD"], repo, env).stdout.decode().strip()
        git(repo, env, "fsck", "--strict", "--no-dangling")
        listing = git(repo, env, "for-each-ref")
        with_rebuild = pathlib.Path(tmp) / "g"
        again = build(name, with_rebuild)
        same = git(again, frozen_env(with_rebuild / "home"), "for-each-ref") == listing
    return head, hashlib.sha256(listing).hexdigest(), same


def main():
    failures = 0

    def expect(label, ok, detail=""):
        nonlocal failures
        print(("  ok   " if ok else "  FAIL ") + label + ("" if ok else f": {detail}"))
        failures += not ok

    expect("every fixture is pinned", PINNED_HEADS.keys() == PINNED_REFS.keys() == FIXTURES.keys(),
           sorted((PINNED_HEADS.keys() ^ FIXTURES.keys()) | (PINNED_REFS.keys() ^ FIXTURES.keys())))
    controls = [Case(f"control-{name}", name, ["git", "for-each-ref"], ["git", "for-each-ref"], readonly=True)
                for name in FIXTURES]
    mutants = [Case(name, fixture, reference, candidate, readonly=readonly)
               for name, fixture, reference, candidate, readonly, _ in MUTANTS]
    # Every case builds its own repositories, so they can run side by side.
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        fixtures = pool.map(check_fixture, FIXTURES)
        control_runs = pool.map(run_case, controls)
        mutant_runs = pool.map(run_case, mutants)
        for name, (head, refs, same) in zip(FIXTURES, fixtures):
            expect(f"fixture {name} is reproducible",
                   head == PINNED_HEADS.get(name) and refs == PINNED_REFS.get(name) and same,
                   f"HEAD {head}, refs {refs}, same twice: {same}")
        for case, found in zip(controls, control_runs):
            expect(f"git matches itself on {case.fixture}", not found, found)
        for (name, *_, kinds), found in zip(MUTANTS, mutant_runs):
            expect(f"catches {name}", {d.kind for d in found} == kinds,
                   f"expected {sorted(kinds)}, got {[tuple(d) for d in found]}")
    print(f"{failures} check(s) failed" if failures else "harness self-test passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
