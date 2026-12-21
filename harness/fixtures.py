#!/usr/bin/env python3
"""Deterministic Git repository fixtures (KI-003).

Each recipe builds one repository layout from scratch with stock Git and a
frozen environment, so two builds have identical object IDs. Recipes are
rebuilt, never copied: linked worktrees and gitfiles hold absolute paths,
and a copy would keep pointing at the original.

  python3 harness/fixtures.py                    # list recipes
  python3 harness/fixtures.py merge /tmp/merge   # build one to look at
"""
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from gitenv import EPOCH, TICK, frozen_env, git  # noqa: E402


class Builder:
    """Thin wrapper that advances the fixture clock on every commit or tag."""

    def __init__(self, root, home):
        self.root = pathlib.Path(root)
        self.env = frozen_env(home)
        self.clock = EPOCH
        self.repo = self.root / "repo"

    def git(self, *args, cwd=None, stdin=b""):
        # Automatic maintenance would repack in the background mid-test.
        return git(cwd or self.repo, self.env, "-c", "gc.auto=0", "-c", "maintenance.auto=false",
                   *args, stdin=stdin)

    def init(self, *flags):
        self.repo.mkdir(parents=True)
        self.git("init", "-q", "-b", "main", *flags)

    def tick(self, zone="+0000"):
        self.clock += TICK
        self.env["GIT_AUTHOR_DATE"] = f"{self.clock} {zone}"
        self.env["GIT_COMMITTER_DATE"] = f"{self.clock} {zone}"

    def write(self, name, data, mode=0o644):
        path = os.path.join(os.fsencode(self.repo), os.fsencode(name))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data.encode() if isinstance(data, str) else data)
        os.chmod(path, mode)

    def commit(self, message, zone="+0000"):
        self.tick(zone)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "--cleanup=verbatim", "-F", "-", stdin=message.encode())

    def merge(self, message, *branches):
        self.tick()
        self.git("merge", "-q", "--no-ff", "-m", message, *branches)

    def tag(self, name, target, message):
        self.tick()
        self.git("tag", "-a", "-m", message, name, target)


def linear(b):
    """Three commits: nested paths, an executable, a symlink, odd names."""
    b.init()
    b.write("README.md", "# fixture\n")
    b.write("src/lexer.fk", "task lex() { say \"記録\" }\n")
    b.commit("Start the fixture\n")
    b.write("tools/build.sh", "#!/bin/sh\necho build\n", 0o755)
    os.symlink("src/lexer.fk", b.repo / "current")
    b.write("empty", b"")
    b.write("bin/data", bytes(range(256)))
    b.commit("Add a tool, a link and binary data\n\nWith a body.\n", zone="+0530")
    b.write("src/lexer.fk", "task lex() { say \"記録 2\" }\n")
    b.write("a name with spaces", "x\n")
    b.write("quote\"tab\tnewline\n", "x\n")
    b.write("記録.txt", "utf-8 name\n")
    b.write(b"latin1-\xe9", "a name that is not UTF-8\n")
    b.commit("Change the lexer\n", zone="-0800")


def merge(b):
    """A two-parent merge and a three-parent octopus."""
    b.init()
    b.write("base", "base\n")
    b.commit("Base\n")
    for name in ("lexer", "parser", "renderer"):
        b.git("checkout", "-q", "-b", name, "main")
        b.write(name, name + "\n")
        b.commit(f"Add the {name}\n")
    b.git("checkout", "-q", "main")
    b.write("main-only", "m\n")
    b.commit("Work on main\n")
    b.merge("Merge the lexer", "lexer")
    b.merge("Merge the parser and renderer", "parser", "renderer")


def tags(b):
    """Lightweight and annotated tags, a tag of a tag, a tree and a blob."""
    b.init()
    b.write("file", "one\n")
    b.commit("One\n")
    b.git("tag", "light")
    b.tag("v1.0", "HEAD", "Release 1.0")
    b.tag("signed-off", "v1.0", "A tag of a tag")
    b.tag("a-tree", "HEAD^{tree}", "A tag of a tree")
    b.tag("a-blob", "HEAD:file", "A tag of a blob")
    b.write("file", "two\n")
    b.commit("Two\n")


def packed(b):
    """The merge fixture with everything in one pack and packed-refs."""
    merge(b)
    b.tag("v1.0", "HEAD", "Release 1.0")
    b.git("pack-refs", "--all")
    b.git("repack", "-q", "-a", "-d")
    b.git("prune-packed", "-q")


def bare(b):
    """A bare repository with one commit and no remote."""
    b.init()
    b.write("file", "one\n")
    b.commit("One\n")
    os.rename(b.repo, b.root / "source")
    b.git("clone", "-q", "--bare", "--no-local", "source", "repo", cwd=b.root)
    b.git("remote", "remove", "origin")


def unborn(b):
    """git init and nothing else: HEAD names a branch that does not exist."""
    b.init()


def detached(b):
    """HEAD holds a commit ID, not a branch."""
    b.init()
    b.write("file", "one\n")
    b.commit("One\n")
    b.write("file", "two\n")
    b.commit("Two\n")
    b.git("checkout", "-q", "--detach", "HEAD~1")


def gitfile(b):
    """.git is a file naming a separate administrative directory."""
    b.init("--separate-git-dir", str(b.root / "admin.git"))
    b.write("file", "one\n")
    b.commit("One\n")


def linked(b):
    """repo is a linked worktree of ../primary, on its own branch."""
    b.init()
    b.write("file", "one\n")
    b.commit("One\n")
    os.rename(b.repo, b.root / "primary")
    b.git("worktree", "add", "-q", "-b", "side", b.repo, cwd=b.root / "primary")
    b.write("side-only", "side\n")
    b.commit("Work in the linked worktree\n")


def sha256(b):
    """The linear history in Git's SHA-256 object format."""
    real_init = b.init
    b.init = lambda: real_init("--object-format=sha256")
    linear(b)


def nested(b):
    """A repository inside another one's ignored directory, plus subdirectories."""
    b.init()
    b.write(".gitignore", "inner/\n")
    b.write("deep/er/file", "one\n")
    b.commit("Outer\n")
    os.mkdir(b.repo / "inner")
    b.git("init", "-q", "-b", "inner-main", "inner")
    # Not repositories: discovery has to walk past both.
    os.makedirs(b.repo / "deep" / "empty-git" / ".git")
    os.makedirs(b.repo / "deep" / "no-refs" / ".git" / "objects")
    (b.repo / "deep" / "no-refs" / ".git" / "HEAD").write_text("ref: refs/heads/main\n")


def linked_dotgit(b):
    """.git is a symbolic link to the git directory."""
    b.init()
    b.write("file", "one\n")
    b.commit("One\n")
    os.rename(b.repo / ".git", b.root / "elsewhere")
    os.symlink("../elsewhere", b.repo / ".git")


def shallow(b):
    """A depth-1 clone of the linear history."""
    b.init()
    for number in ("One", "Two", "Three"):
        b.write("file", number)
        b.commit(number + "\n")
    os.rename(b.repo, b.root / "source")
    b.git("clone", "-q", "--depth=1", (b.root / "source").as_uri(), "repo", cwd=b.root)


def alternates(b):
    """A clone that borrows its objects from ../source."""
    b.init()
    b.write("file", "one\n")
    b.commit("One\n")
    os.rename(b.repo, b.root / "source")
    b.git("clone", "-q", "--shared", "source", "repo", cwd=b.root)
    b.write("file", "two\n")
    b.commit("Two\n")


def worktree_config(b):
    """extensions.worktreeConfig: a bare common config, and a linked
    worktree with a config.worktree of its own."""
    linked(b)
    b.git("config", "extensions.worktreeConfig", "true")
    b.git("config", "--worktree", "core.bare", "false")
    b.git("config", "--file", str(b.root / "primary/.git/config"), "core.bare", "true")


def moved_tree(b):
    """core.worktree points at ../tree, relative to the git directory."""
    b.init()
    b.write("file", "one\n")
    b.commit("One\n")
    os.makedirs(b.root / "tree" / "sub")
    os.rename(b.repo / "file", b.root / "tree" / "file")
    b.git("config", "core.worktree", "../../tree")


def bare_dotgit(b):
    """core.bare is true although the git directory is called .git."""
    b.init()
    b.write("file", "one\n")
    b.commit("One\n")
    b.git("config", "core.bare", "true")


def version_one(b):
    """Format version 1 with extensions every Git since 2.20 knows."""
    b.init()
    b.write("file", "one\n")
    b.commit("One\n")
    b.git("config", "core.repositoryformatversion", "1")
    b.git("config", "extensions.noop", "whatever")
    b.git("config", "extensions.preciousObjects", "true")


def ignored_extension(b):
    """Format version 0 ignores extensions it doesn't know."""
    b.init()
    b.git("config", "extensions.kirokuTest", "1")


def _spoiled(key, value):
    def recipe(b):
        b.init()
        b.git("config", key, value)
    return recipe


def _with_version_one(key, value):
    def recipe(b):
        b.init()
        b.git("config", "core.repositoryformatversion", "1")
        # Last: Git refuses to touch the config from here on.
        b.git("config", key, value)
    return recipe


def _dot_git_file(text):
    def recipe(b):
        b.repo.mkdir(parents=True)
        b.write(".git", text)
    return recipe


def bad_config(b):
    """The config has a syntax error on line 3."""
    b.init()
    (b.repo / ".git" / "config").write_text("[core]\n\tbare = false\n\t!oops\n")


def none(b):
    """No repository at all."""
    b.repo.mkdir(parents=True)


FIXTURES = {f.__name__: f for f in (
    linear, merge, tags, packed, bare, unborn, detached, gitfile, linked, sha256, nested, linked_dotgit, shallow,
    alternates, worktree_config, moved_tree, bare_dotgit, version_one, ignored_extension)}

# Directories stock Git refuses to work in. Kept apart because the harness
# can't ask Git about their refs or objects.
REFUSED = {
    "none": none,
    "bad_config": bad_config,
    "future_version": _spoiled("core.repositoryformatversion", "2"),
    "misplaced_extension": _spoiled("extensions.objectFormat", "sha1"),
    "unknown_extension": _with_version_one("extensions.kirokuTest", "1"),
    "unknown_object_format": _with_version_one("extensions.objectFormat", "md5"),
    "bad_gitfile": _dot_git_file("not a gitfile\n"),
    "dangling_gitfile": _dot_git_file("gitdir: ../missing\n"),
}

# Readable by some Git versions, not by Kiroku; never paired.
UNSUPPORTED = {
    "reftable": _with_version_one("extensions.refStorage", "reftable"),
}


def build(name, root):
    """Build recipe `name` under root (which must not exist yet) and return
    the directory commands run in. Everything the recipe makes, linked
    primaries and separate Git directories included, stays under root."""
    # Absolute: recipes hand paths below root to Git running elsewhere.
    root = pathlib.Path(root).absolute()
    root.mkdir(parents=True)
    home = root / "home"
    home.mkdir()
    builder = Builder(root, home)
    {**FIXTURES, **REFUSED, **UNSUPPORTED}[name](builder)
    return builder.repo


def main():
    recipes = {**FIXTURES, **REFUSED, **UNSUPPORTED}
    if len(sys.argv) != 3 or sys.argv[1] not in recipes:
        for name, recipe in recipes.items():
            print(f"{name:22} {(recipe.__doc__ or 'A repository spoiled as named.').splitlines()[0]}")
        return 0 if len(sys.argv) == 1 else 2
    print(build(sys.argv[1], sys.argv[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
