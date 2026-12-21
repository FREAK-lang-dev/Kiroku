"""Paired command runner (KI-003): stock Git on one side, a candidate on
the other, each in its own fresh build of the same fixture.

The two sides run one after the other at the SAME path, so output that
contains absolute paths compares byte for byte. Nothing is normalised:
path bytes, parent order, modes and stream bytes all count. A stream may
only be left out of a comparison with a written reason.

A difference is (kind, detail). Kinds:
  exit stdout stderr        the command's own results
  worktree mode             file contents, links and presence; permission bits
  index refs head           stages, every ref with its value, HEAD itself
  parent-order commits      same commit but reordered parents; other history changes
  objects                   other reachable objects
  integrity                 git fsck reports something else (corrupt object bytes)
  unreadable                stock Git can't inspect the candidate's result at all
  side-effect               a read-only case changed any byte, mode or mtime
"""
import collections
import dataclasses
import hashlib
import json
import os
import pathlib
import platform
import shlex
import shutil
import stat
import subprocess
import tempfile

from fixtures import REFUSED, build
from gitenv import frozen_env, git, run

Difference = collections.namedtuple("Difference", "kind detail")
# How much of a differing value a report quotes; the full bytes are in the
# kept streams.
EXCERPT = 300


@dataclasses.dataclass
class Case:
    name: str
    fixture: str
    git: list                  # reference argv, e.g. ["git", "log"]
    candidate: list            # candidate argv
    stdin: bytes = b""
    cwd: str = "."             # below the fixture's repo directory
    readonly: bool = False     # the candidate must not change anything on disk
    ignore: dict = dataclasses.field(default_factory=dict)  # {"stderr": "reason"}
    env: dict = dataclasses.field(default_factory=dict)     # added to both sides
    path: str = None           # candidate's PATH; None keeps the caller's

    def __post_init__(self):
        for stream, reason in self.ignore.items():
            if stream not in ("stdout", "stderr") or not reason:
                raise ValueError(f"{self.name}: only stdout/stderr can be ignored, with a reason")


def disk_manifest(root, with_time):
    """{path bytes: (kind, mode, digest or link target[, mtime_ns])} for
    everything under root, .git included."""
    root = os.fsencode(root)
    found = {}
    pending = [b""]
    while pending:
        rel = pending.pop()
        full = os.path.join(root, rel) if rel else root
        info = os.lstat(full)
        if stat.S_ISDIR(info.st_mode):
            entry = ("dir", stat.S_IMODE(info.st_mode), "")
            pending.extend(os.path.join(rel, name) for name in os.listdir(full))
        elif stat.S_ISLNK(info.st_mode):
            entry = ("link", 0, os.fsdecode(os.readlink(full)))
        elif stat.S_ISREG(info.st_mode):
            with open(full, "rb") as handle:
                entry = ("file", stat.S_IMODE(info.st_mode), hashlib.sha256(handle.read()).hexdigest())
        else:
            entry = ("other", stat.S_IMODE(info.st_mode), "")
        found[rel] = entry + ((info.st_mtime_ns,) if with_time else ())
    return found


def commit_table(repo, env, oids):
    """{oid: (parents, everything else)} from raw commit bytes."""
    table = {}
    for oid in oids:
        head, _, message = git(repo, env, "cat-file", "commit", oid).partition(b"\n\n")
        lines = head.split(b"\n")
        parents = tuple(line[7:].decode() for line in lines if line.startswith(b"parent "))
        rest = b"\n".join(line for line in lines if not line.startswith(b"parent ")) + b"\n\n" + message
        table[oid] = (parents, rest)
    return table


def fsck(repo, env):
    result = run(["git", "fsck", "--full", "--no-dangling", "--no-progress"], repo, env)
    return result.returncode, result.stdout + result.stderr


def repo_state(repo, env, refused=False):
    """What stock Git sees in the repository after a command ran. env is
    the plain frozen one: a case's own variables must not skew the reading."""
    if refused:
        # Git doesn't work here on either side: only the files can be compared.
        return {"head": b"", "refs": {}, "index": b"", "commits": {}, "objects": set(), "integrity": "",
                "worktree": disk_manifest(repo, False)}
    has_tree = git(repo, env, "rev-parse", "--is-inside-work-tree").strip() == b"true"
    git_dir = pathlib.Path(os.fsdecode(git(repo, env, "rev-parse", "--absolute-git-dir").rstrip(b"\n")))
    head = (git_dir / "HEAD").read_bytes()
    refs = {}
    listing = git(repo, env, "for-each-ref", "--format=%(refname)%00%(objectname)%00%(symref)")
    for line in listing.splitlines():
        name, oid, symref = line.split(b"\0")
        refs[name] = (oid, symref)
    born = run(["git", "rev-parse", "-q", "--verify", "HEAD^{commit}"], repo, env).returncode == 0
    tips = ["--all"] + (["HEAD"] if born else [])
    reachable = git(repo, env, "rev-list", "--objects", "--no-object-names", *tips).decode().split() if refs or born else []
    commits = git(repo, env, "rev-list", *tips).decode().split() if refs or born else []
    return {
        "head": head,
        "refs": refs,
        "index": git(repo, env, "ls-files", "--stage", "-z") if has_tree else b"",
        "commits": commit_table(repo, env, commits),
        "objects": set(reachable),
        # IDs alone would miss an object file whose bytes were replaced.
        "integrity": fsck(repo, env),
        "worktree": {path: entry for path, entry in disk_manifest(repo, False).items()
                                     if path.split(b"/")[0] != b".git"},
    }


@dataclasses.dataclass
class Side:
    result: subprocess.CompletedProcess
    state: dict                # None when Git couldn't inspect the repository
    trouble: str               # why it couldn't
    before: dict
    after: dict


def run_side(case, argv, root, path=None, trusted=True):
    """Build, run, inspect. Only an untrusted side (the candidate) may leave
    a repository Git can't read: that is a finding, not a harness bug."""
    repo = build(case.fixture, root)
    # "@ROOT@" in a case stands for the fixture's root, the same path on
    # both sides.
    argv = [str(a).replace("@ROOT@", str(root)) for a in argv]
    env = {**frozen_env(root / "home", path),
           **{name: value.replace("@ROOT@", str(root)) for name, value in case.env.items()}}
    before = disk_manifest(root, True)
    result = run(argv, repo / case.cwd, env, case.stdin)
    after = disk_manifest(root, True)
    try:
        return Side(result, repo_state(repo, frozen_env(root / "home"), case.fixture in REFUSED), "", before, after)
    except (RuntimeError, OSError) as error:
        if trusted:
            raise
        return Side(result, None, str(error), before, after)


def excerpt(value):
    text = repr(value)
    return text if len(text) <= EXCERPT else text[:EXCERPT] + f"... ({len(value)} long)"


def first_difference(left, right):
    at = next((i for i, (a, b) in enumerate(zip(left, right)) if a != b), min(len(left), len(right)))
    start = max(0, at - 20)
    return f"byte {at}: git {excerpt(left[start:at + 60])}, candidate {excerpt(right[start:at + 60])}"


def compare_maps(left, right, describe):
    for key in sorted(set(left) | set(right)):
        if left.get(key) != right.get(key):
            yield describe(key, left.get(key), right.get(key))


def compare_commits(left, right):
    only_left = {oid: left[oid] for oid in left.keys() - right.keys()}
    only_right = {oid: right[oid] for oid in right.keys() - left.keys()}
    for oid, (parents, rest) in sorted(only_left.items()):
        twin = next((other for other, (theirs, body) in sorted(only_right.items())
                     if body == rest and theirs != parents and sorted(theirs) == sorted(parents)), None)
        if twin:
            yield Difference("parent-order", f"{oid} has parents {' '.join(parents)}; "
                             f"candidate's {twin} has {' '.join(only_right.pop(twin)[0])}")
        else:
            yield Difference("commits", f"{oid} is only reachable on the git side")
    for oid in sorted(only_right):
        yield Difference("commits", f"{oid} is only reachable on the candidate side")


def compare(case, left, right):
    out = []
    if left.result.returncode != right.result.returncode:
        out.append(Difference("exit", f"git {left.result.returncode}, candidate {right.result.returncode}"))
    for stream in ("stdout", "stderr"):
        a, b = getattr(left.result, stream), getattr(right.result, stream)
        if a != b and stream not in case.ignore:
            out.append(Difference(stream, first_difference(a, b)))
    if case.readonly:
        out += compare_maps(right.before, right.after,
                            lambda path, x, y: Difference("side-effect", f"{path!r}: before {x}, after {y}"))
    if right.state is None:
        return out + [Difference("unreadable", right.trouble)]
    a, b = left.state, right.state
    for path in sorted(set(a["worktree"]) | set(b["worktree"])):
        x, y = a["worktree"].get(path), b["worktree"].get(path)
        if x == y:
            continue
        if x and y and (x[0], x[2]) == (y[0], y[2]):
            out.append(Difference("mode", f"{path!r}: git {x[1]:04o}, candidate {y[1]:04o}"))
        else:
            out.append(Difference("worktree", f"{path!r}: git {x}, candidate {y}"))
    if a["index"] != b["index"]:
        out.append(Difference("index", first_difference(a["index"], b["index"])))
    if a["head"] != b["head"]:
        out.append(Difference("head", f"git {a['head']!r}, candidate {b['head']!r}"))
    out += compare_maps(a["refs"], b["refs"],
                        lambda name, x, y: Difference("refs", f"{name!r}: git {x}, candidate {y}"))
    out += compare_commits(a["commits"], b["commits"])
    known = a["commits"].keys() | b["commits"].keys()
    for oid in sorted((a["objects"] ^ b["objects"]) - known):
        side = "git" if oid in a["objects"] else "candidate"
        out.append(Difference("objects", f"{oid} is only reachable on the {side} side"))
    if a["integrity"] != b["integrity"]:
        out.append(Difference("integrity", f"git fsck: git side {excerpt(a['integrity'])}, "
                              f"candidate side {excerpt(b['integrity'])}"))
    return out


def run_case(case, report_dir=None):
    """Run both sides and return the list of differences. A failing case
    leaves its evidence in report_dir/<name>/."""
    with tempfile.TemporaryDirectory(prefix="ki-paired-") as tmp:
        root = pathlib.Path(tmp) / "side"
        left = run_side(case, case.git, root)
        shutil.rmtree(root)
        right = run_side(case, case.candidate, root, case.path, trusted=False)
    differences = compare(case, left, right)
    if report_dir is not None:
        target = pathlib.Path(report_dir) / case.name
        if target.exists():
            shutil.rmtree(target)
        if differences:
            write_report(case, left, right, differences, target)
    return differences


def write_report(case, left, right, differences, target):
    target.mkdir(parents=True)
    for side, name in ((left, "git"), (right, "candidate")):
        (target / f"{name}.stdout").write_bytes(side.result.stdout)
        (target / f"{name}.stderr").write_bytes(side.result.stderr)
    version = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout.strip()
    report = {
        "case": case.name, "fixture": case.fixture, "cwd": case.cwd, "readonly": case.readonly,
        "git": shlex.join(map(str, case.git)), "candidate": shlex.join(map(str, case.candidate)),
        "env": case.env, "ignored": case.ignore,
        "rebuild": f"python3 harness/fixtures.py {case.fixture} <new directory>",
        "environment": {"git": version, "os": platform.system(), "arch": platform.machine()},
        "exit": {"git": left.result.returncode, "candidate": right.result.returncode},
        "differences": [d._asdict() for d in differences],
    }
    (target / "report.json").write_text(json.dumps(report, indent=2) + "\n")
