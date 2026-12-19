#!/usr/bin/env python3
"""Regenerate tests/fixtures/loose/ from a throwaway Git repository (KI-002).

Each fixture is a real zlib-compressed loose object copied byte for byte
from .git/objects, named <type>-<oid>. The test inflates it with
kiinflate, checks the "<type> <size>\\0" header and recomputes the OID
with kisha1. Author/committer identity and dates are frozen so the commit
OID is reproducible with any Git >= the pinned minimum.

  python3 tools/gen_loose_fixtures.py
"""
import os
import pathlib
import shutil
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures" / "loose"
FROZEN = {
    "GIT_AUTHOR_NAME": "Kiroku Fixture", "GIT_AUTHOR_EMAIL": "fixture@kiroku.invalid",
    "GIT_AUTHOR_DATE": "2026-12-18T18:35:23+00:00",
    "GIT_COMMITTER_NAME": "Kiroku Fixture", "GIT_COMMITTER_EMAIL": "fixture@kiroku.invalid",
    "GIT_COMMITTER_DATE": "2026-12-18T18:35:23+00:00",
    "GIT_CONFIG_NOSYSTEM": "1", "HOME": "/nonexistent", "LC_ALL": "C", "TZ": "UTC",
}


def git(repo, *args, data=None):
    env = dict(os.environ, **FROZEN)
    return subprocess.run(["git", "-C", repo, *args], input=data, env=env,
                          check=True, capture_output=True).stdout


def main():
    with tempfile.TemporaryDirectory() as tmp:
        git(tmp, "init", "-q", "--object-format=sha1")
        # A blob big enough that zlib picks a dynamic-Huffman block.
        lexer = "".join(f"task token_{i}(s: word) -> int {{ give back s.length() + {i} }}\n" for i in range(64))
        (pathlib.Path(tmp) / "lexer.fk").write_text(lexer)
        (pathlib.Path(tmp) / "README.md").write_text("記録 Kiroku fixture\n")
        git(tmp, "add", "lexer.fk", "README.md")
        git(tmp, "commit", "-q", "-m", "Preserve byte offsets")
        wanted = []
        for name in ("lexer.fk", "README.md"):
            wanted.append(("blob", git(tmp, "rev-parse", f"HEAD:{name}").decode().strip()))
        wanted.append(("tree", git(tmp, "rev-parse", "HEAD^{tree}").decode().strip()))
        wanted.append(("commit", git(tmp, "rev-parse", "HEAD").decode().strip()))
        if OUT.exists():
            shutil.rmtree(OUT)
        OUT.mkdir(parents=True)
        for kind, oid in wanted:
            src = pathlib.Path(tmp) / ".git" / "objects" / oid[:2] / oid[2:]
            shutil.copyfile(src, OUT / f"{kind}-{oid}")
            print(kind, oid)


if __name__ == "__main__":
    main()
