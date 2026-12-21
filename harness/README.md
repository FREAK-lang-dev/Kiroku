# Differential harness

Compares a candidate command (normally `ki`) with stock Git, on identical repositories (RFC 0001, section 11).

```sh
python3 harness/selftest.py                  # is the harness itself trustworthy?
python3 harness/cases.py build/llvm/ki       # ki against Git, every paired case
python3 harness/fixtures.py                  # list the fixture recipes
python3 harness/fixtures.py merge /tmp/m     # build one to look at
```

- **`fixtures.py`** builds each repository layout from scratch with a frozen identity, clock, timezone, locale and Git config, so object IDs are the same on every run and machine. `selftest.py` pins them.
- **`paired.py`** builds the fixture, runs Git and captures the result. It then rebuilds the fixture *at the same path* and runs the candidate. Because the path is the same, nothing has to be normalised, absolute paths included.
- **`cases.py`** holds the paired cases for `ki`. All of them are read-only. A repository Kiroku can't read must be named and exit 5.
- **`selftest.py`** proves the harness catches deliberate defects, such as a changed output byte, a lost executable bit or swapped merge parents, and that Git against itself shows none.

It compares exit status, both streams, file contents, modes, symlinks, index stages, `HEAD`, every ref, commit parents in order and every reachable object. For a `readonly=True` case, the candidate may not change a single byte, mode or mtime anywhere in the fixture, `.git` included.

A stream can only be left out of a comparison with a written reason. Pass a report directory to `run_case` and a failing case leaves both sides' streams, the exact commands, the environment and a rebuild command there.

Known limit: the raw index file isn't compared, because it holds inode numbers and ctimes that differ between two builds. Its stages are.
