# KI-002 capability spike: FREAK 0.16.1 for Kiroku

**Toolchain:** FREAK 0.16.1 "Afterburner Flt-2" (pinned in `toolchain.toml`), Linux x86-64, clang 18, Git 2.43. Windows and macOS were not probed.

**Question:** can the plan's 0.1 reader and 0.2 writer be built on the current V3.5 toolchain, and which platform adapters have gaps? This doc answers per capability, with evidence you can rerun.

**Rerun everything:** `python3 tools/run_tests.py` (suites, CLI contract and probe, both backends). Just the probe: `python3 probes/run_probes.py`.

## Verdicts

| Capability | Verdict | How | Evidence |
|---|---|---|---|
| SHA-1 (Git object IDs) | ✅ available (in Kiroku) | Pure-FREAK `src/kisha1.fk`. std has no SHA-1, and kekkai leaves it out on purpose. | `tests/kisha1_test.fk`: FIPS vectors, padding edges, Git blob/tree OIDs |
| SHA-256 (SHA-256 repos, native record digests) | ✅ available (std) | `std::crypto::crypto_sha256`, framed by `src/kisha256.fk` | `tests/kisha256_test.fk`: FIPS vectors plus OIDs from `git init --object-format=sha256` |
| zlib inflate | ✅ available (in Kiroku) | Pure-FREAK `src/kiinflate.fk`: stored, fixed and dynamic blocks, Adler-32, output limit, reports the stream end | `tests/kiinflate_test.fk` (vectors from Python zlib), `tests/kiloose_test.fk` (real loose objects) |
| Read real loose objects | ✅ end to end | read file → inflate → header → SHA-1 = file name | `tests/kiloose_test.fk` on blob/tree/commit fixtures from `tools/gen_loose_fixtures.py` |
| zlib deflate (write objects) | ⚠️ workaround | No deflate in std. Stored (uncompressed) deflate blocks are valid zlib and Git reads them. Emit those first, compress later. | Not built yet. RFC 1950/1951 allow it. |
| UTF-8 paths | ✅ available | All `fs::` calls take UTF-8 words | probe `path.utf8` |
| Non-UTF-8 paths | ❌ gap | Every `fs::` path is checked as UTF-8 (`filesystem path is not valid UTF-8`). `ByteBuffer.to_word()` gives `""` for invalid bytes. Listing a directory **fails as a whole** if one entry isn't UTF-8. | probes `path.open_non_utf8`, `path.list_non_utf8_dir` |
| Durable atomic file write | ✅ available | `fs::write_bytes_checked`: O_EXCL temp sibling, fsync, rename, fsync parent. No temp files are left behind. | probe `write.durable_atomic_bytes`; runtime `freak_fs_write_mode` |
| Atomic replace / no-replace rename | ✅ available | `fs::rename_checked` (replace, syncs both parents) and `fs::rename_new_checked` (renameat2 NOREPLACE / renamex_np) | probes `rename.*` |
| Locking | ✅ available (Git-compatible) | `fs::exclusive_create` = O_CREAT\|O_EXCL\|O_NOFOLLOW, the same `<file>.lock` protocol Git uses. Commit with `rename_checked`. No flock/fcntl, and no stale-lock owner info. | probes `lock.exclusive_create`, `lock.commit_by_rename` |
| Standalone fsync | ⚠️ workaround | No `fsync(handle)`. Durability comes only through the checked write/rename/append calls. That covers the journal design (write intent, then publish). | runtime source |
| New file permissions | ⚠️ workaround | Checked writes create **0600**. Git checkouts want 0644/0755. `fs::set_mode_relative_checked` fixes it after the write, but only when the parent is owned by the user and not group- or world-writable. On Windows there are no modes. | probes `write.new_file_mode_0644` (no), `write.set_mode_0755` (yes) |
| Large files / packfiles | ❌ gap | Whole-file reads stop at 64 MiB. There's no open handle, no positional read and no mmap. Writes take one in-memory buffer. | probe `read.beyond_64mib` |
| stat for a status scanner | ⚠️ partial | size, mode, mtime/ctime in **ms**, executable bit and symlink kind (lstat). No ns timestamps, dev, ino, uid or gid, so Git's index stat data can't be filled exactly. Git then rehashes those files: correct, but slower. | probes `stat.size_mode_mtime`, `stat.symlink_kind` |
| Symlinks | ❌ gap | Detects a link but can't read its target (no readlink) or create one | probe `stat.symlink_kind` |
| Subprocess (Git adapter) | ✅ available | `process::command_new/arg/env/cwd/run/spawn/wait`: execve with an explicit argv and no shell, PATH lookup for bare names, byte-exact stdout (`command_stdout_bytes`), exit codes, stdin pipe, timeouts and output caps | probes `process.*` |

## What this means for the plan

- **0.1 (read-only reader)** is unblocked for loose objects and refs in UTF-8 repositories. Packs under 64 MiB fit in memory too. Real packs (the FREAK repo's own pack is larger) need either the positional-read gap closed or `git cat-file --batch` as a delegated reader. The plan's capability routing allows that, as long as it's disclosed by `ki doctor --compat`.
- **0.2 (writes)** can build on `exclusive_create` + `write_bytes_checked` + `rename_checked`, which is the journal's publish step. Checkout must fix modes with `set_mode_relative_checked` and refuse group-writable parents for now. Writing objects uses stored-block zlib until deflate exists.
- **Paths:** until byte paths exist, native mode must refuse non-UTF-8 names with a typed `unsupported` error (exit 5), not mangle them. Git mode can still list them through `git ls-files -z` bytes.
- **Performance:** kisha1 and kiinflate are spike quality (bit-at-a-time Huffman, word-sized arithmetic) and have not been measured. Table-driven decoding is KI-006.

## Proposed Freak-lang issues (not filed)

1. `[fs] Byte paths: open, list and stat names that are not valid UTF-8`. One bad entry currently makes a whole directory unreadable.
2. `[fs] File handles with positional reads (read N bytes at offset) beyond the 64 MiB whole-file limit`
3. `[fs] Streaming checked writer: append chunks, then fsync and publish atomically`
4. `[fs] Creation mode for checked writes (0644/0755 under umask) instead of always 0600`
5. `[fs] stat: nanosecond mtime/ctime plus dev, ino, uid, gid`
6. `[fs] readlink and symlink creation`
7. `[std] Native zlib inflate/deflate (streaming, bounded)`. Kiroku's pure-FREAK inflate can move upstream as a fallback.
8. `[std::crypto] SHA-1 for non-security digests (Git object IDs)`. Optional, since Kiroku carries its own.

## Probe output (Linux x86-64, both backends identical)

```
path.utf8 yes ok
path.list_non_utf8_dir no directory entry is not valid UTF-8
path.open_non_utf8 no word_bytes=0 filesystem path is empty or contains NUL
write.durable_atomic_bytes yes ok
rename.replace yes ok
rename.no_replace_refuses yes could not publish filesystem path without replacing destination
rename.no_replace_publishes yes ok
lock.exclusive_create yes could not write and publish complete filesystem file
lock.commit_by_rename yes ok
write.new_file_mode_0644 no mode=384
write.set_mode_0755 yes ok
read.beyond_64mib no filesystem read limit must be 0..64 MiB
stat.size_mode_mtime yes mtime_ms=1797721792313 mode=493
stat.symlink_kind yes kind=3
process.argv_stdout_bytes yes bytes=468
process.no_shell yes 'a b' '$HOME;x'
process.exit_code yes exit=1
process.stdin_pipe yes ce013625030ba8dba906f756967f9e9ca394464a
process.bare_name_path_search yes
```

On a "yes" row the detail is the second contender's error. For example, `lock.exclusive_create` passes because the second create was refused.
