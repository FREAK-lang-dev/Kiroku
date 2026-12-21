"""Frozen process environment for the differential harness (KI-003).

Both sides of a paired run see the same identity, clock, timezone, locale,
editor and Git configuration, whatever the caller's machine looks like.
"""
import os
import subprocess

# 2026-12-18T18:35:23Z, the RFC's commit date. Every fixture commit and tag
# adds one minute per step, so object IDs are the same on every run.
EPOCH = 1797618923
TICK = 60


def frozen_env(home, path=None):
    """A complete environment: only PATH comes from the caller."""
    return {
        "PATH": path if path is not None else os.environ["PATH"],
        "HOME": str(home), "XDG_CONFIG_HOME": str(home),
        "LC_ALL": "C", "TZ": "UTC", "TERM": "dumb", "NO_COLOR": "1", "FREAK_PLAIN": "1",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0", "GIT_EDITOR": "false", "GIT_PAGER": "cat",
        "GIT_AUTHOR_NAME": "Kiroku Fixture", "GIT_AUTHOR_EMAIL": "fixture@kiroku.invalid",
        "GIT_COMMITTER_NAME": "Kiroku Fixture", "GIT_COMMITTER_EMAIL": "fixture@kiroku.invalid",
        "GIT_AUTHOR_DATE": f"{EPOCH} +0000", "GIT_COMMITTER_DATE": f"{EPOCH} +0000",
    }


def run(argv, cwd, env, stdin=b""):
    # umask 022 so file modes in manifests do not depend on the caller.
    return subprocess.run([os.fspath(a) for a in argv], cwd=cwd, env=env, input=stdin,
                          capture_output=True, umask=0o022)


def git(cwd, env, *args, stdin=b""):
    """Run stock Git for the harness itself; any failure is a harness bug."""
    result = run(["git", *args], cwd, env, stdin)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(map(str, args))}: exit {result.returncode}: "
                           + result.stderr.decode(errors="replace"))
    return result.stdout
