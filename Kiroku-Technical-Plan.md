# Kiroku (記録) — Technical plan

**Proposed RFC 0001 · 18 December 2026 · CLI `ki` · Library `libkiroku` · Implementation language FREAK**

Kiroku should let a developer split a compiler fix into three reviews, rewrite the first change, repair the stack and push ordinary Git branches. A colleague using stock Git should be able to review, merge and revert every published commit. The author should still be able to recover the original stack locally.

That workflow is the primary acceptance test. Full Git compatibility is the long-term goal. Each release must publish precisely which operations work independently, which use installed Git and which remain unsupported.

## 1. Decisions to build around

| Decision | Consequence |
|---|---|
| One graph engine and two repository modes | Graph traversal, diff, merge and revision selection share code. Storage and publication follow the owning mode. |
| Exactly one authority per checkout | Git owns an existing Git checkout. Kiroku owns a native checkout. No concurrent dual writes to the same working tree. |
| Preserve original Git bytes | Unchanged imports can be exported with identical object IDs, including signed objects, in the same object format. |
| Native changes have stable identities | Rewriting a change creates a revision. Splits and combinations record explicit ancestry. |
| Explicit publication | Saving, describing, restacking and undoing local work cannot move remote branches. |
| Start with a Git object store for native file content | Prove the workflow before developing another compression engine. Native history has its own format from day one. |
| Build core logic in FREAK | Start with the project's V3.5 toolchain. Pin the exact compiler in CI. Isolate OS, compression, cryptographic and Git subprocess dependencies behind adapters. |

**Proposed names.** Use `.kiroku/` in native repositories to avoid colliding with FREAK project configuration. Reserve `ki` for Kiroku commands and `ki git` for Git syntax. Check package and executable name availability before distribution.

## 2. User contract

### Existing Git project

```sh
ki status
ki diff --staged
ki add src/lexer.fk
ki commit -m "Preserve byte offsets"
ki git status --porcelain=v2 -z
ki clone --native . ../compiler-ki
```

Discovery finds the nearest repository boundary, including Git files pointing to separate administrative directories. Ambiguous roots require an explicit mode. In Git mode, respect the staging area, detached HEAD, branch configuration and worktree ownership. Read-only inspection must work without creating any Kiroku state. Native cloning copies committed history into an independent directory. Warn about staged, unstaged and untracked work before cloning. Never silently include it. Preserve the source remote as a separately reviewed publication target.

### Native project

```sh
ki clone --native <remote-url> compiler
cd compiler
ki new -m "Preserve lexer offsets"
# Edit the lexer, then start a dependent change.
ki new -m "Report parser spans"
# Edit the parser.
ki new -m "Render diagnostics"
# Edit the renderer.
ki stack show
ki edit @~2
# Correct the lexer.
ki restack --preview
ki restack
ki stack submit --dry-run
ki stack submit
ki op log
```

In native mode `@` selects the working change. Each `~` step follows the first parent. A clone starts on the imported tip. The first edit of a protected or imported tip creates a draft child. `new` snapshots eligible edits and starts an empty child, reusing an untouched anonymous draft. `describe` edits a draft message. `commit -m` snapshots, describes and closes the draft, leaving a clean workspace ready for the next edit. Empty drafts require explicit inclusion for export.

**Capture policy.** Before a native mutation, snapshot modified tracked files and deletions. Require `ki track` for new paths. Respect ignores during discovery. Never sweep ignored secrets into history. `ki status` computes a preview without writing history. Optional background checkpoints coalesce edits and disclose retention costs. Unsaved editor buffers are outside the recovery guarantee.

**Output contract.** Human output may evolve. `--json` returns a versioned envelope with command, repository mode, operation ID, result, warnings and typed errors. Include base64 path bytes for non-UTF-8 names. Keep progress on stderr. Native exits use 0 for success, 1 for a negative query result, 2 for usage, 3 for conflicts, 4 for stale state, 5 for unsupported capabilities and 6 for integrity failures. Git syntax follows the target Git command's exit and stream semantics.

## 3. Architecture and ownership

```mermaid
flowchart TD
    CLI[ki] --> API[libkiroku]
    IDE[Sortie] --> API
    API --> Plan[Operation planner]
    Plan --> Graph[Graph and merge]
    Plan --> Work[Workspace scanner]
    Plan --> Tx[Transaction coordinator]
    Tx --> Git[Git adapter]
    Tx --> Native[Native journal]
    Native --> Content[Content store]
    Git --> Content
    Native --> Bridge[Import and export]
    Bridge --> Git
    Git --> Net[Transport]
```

| Proposed module | Owns | Contract |
|---|---|---|
| core | IDs, byte paths, errors, limits, cancellation | No filesystem or CLI dependencies |
| platform | Handles, locks, sync, process launch, watcher | Abstract capabilities per filesystem |
| objects | Loose and packed data, streaming readers | Verify type, size and digest before admission |
| git | Discovery, config, refs, index, attributes | Probe feature support before mutation |
| graph | Reachability, merge bases, topological order | Deterministic output under equal inputs |
| workspace | Scan, ignore rules, materialization, rollback | Never overwrite an unexpected path |
| merge | Text edits, binary decisions, structured conflicts | Pure computation over immutable inputs |
| native | Changes, revisions, operations, roots, retention | One writer per repository, immutable reader views |
| bridge | Object mapping, publication plans, receipts | No network side effects during planning |
| transport | Local, SSH, HTTPS, negotiation, quarantine | Only validated objects reach live storage |
| client | Commands, JSON, editor integration | Every mutation uses the same planner |

The public API starts with `open(path, policy)`, `snapshot()`, `plan(request, snapshot)`, `apply(plan, expectations)`, `inspect(operation)` and `recover()`. Plans contain exact old roots, affected paths, projected ref changes, required capabilities and estimated bytes. Apply rechecks expectations under lock. Sortie must invalidate stale previews and show conflicts before retrying. Use a versioned JSON subprocess interface first, then a stable ABI after ownership and cancellation tests.

## 4. Native repository format

```text
.kiroku/
  format                 version, UUID, features, content algorithm
  CURRENT                generation and verified root digest
  records/               immutable revisions, operations, maps, conflicts
  content.git/           private bare content store and export objects
  transactions/          durable intents and recovery manifests
  workspaces/            per-workspace identity and scan state
  indexes/               disposable acceleration structures
  locks/                 writer coordination
```

Keep the private store isolated from user-facing Git commands. Disable independent maintenance and pruning. Start with a self-contained object store, without borrowing objects from the source repository. Materialize a separate bare mirror for direct Git access when requested.

### Records and invariants

| Record | Fields and rules |
|---|---|
| GitOid | Algorithm plus digest bytes. Reject mixed algorithms within one Git object graph. |
| ChangeId | Random 128-bit identifier from the OS. Never derive identity from subject or patch similarity. |
| Revision | ChangeId, ordered parent revision IDs, tree or conflict tree, author, committer, message bytes, predecessor IDs, optional original GitOid |
| Conflict | Path bytes, kind, ordered base and side entries including modes, optional related paths and resolution |
| View | Workspace heads, active revision sets, bookmarks, remote observations, protected tips, mapping root |
| Operation | Parent operations, before and after view IDs, actor, time, command summary, recovery references |
| Root | Generation, current operation, view, retained operation heads, storage manifest |
| Mapping | Remote namespace, object format, GitOid, revision ID, projection policy version and publication receipt |

Native records use a domain-separated SHA-256 digest over kind, schema version, payload length and canonical payload. Use fixed-width big-endian integers, length-prefixed byte arrays, explicit optional tags and sorted byte keys. Preserve parent order. Reject duplicate keys, overflow, unknown mandatory features and trailing bytes. Publish golden binary fixtures before freezing v1. Keep wall-clock time out of ordering decisions. Root generations serialize local writes.

A revision's parent edges describe source history. Predecessor edges describe rewrites. A normal amendment retains ChangeId. Splitting retires the old change and creates fresh IDs linked to the source. Squashing creates a fresh ID with all predecessors. Concurrent rewrites remain visible as divergent revisions until explicitly reconciled. The same Git commit may map to multiple native revisions. Never infer a unique identity from a many-to-one mapping.

Store clean subtrees as Git trees. Conflicted trees contain a clean skeleton plus a path-indexed overlay with explicit absent entries. A conflict at a directory boundary owns its entire affected subtree. The rendered file is an editable view. Only `ki resolve` marks it resolved.

### Evolution and retention

Unknown required format features block writes. Migrations build a new generation beside the old, verify every reachable record, then switch CURRENT. Preserve a rollback root until explicit cleanup. Index formats may be deleted and regenerated.

Proposed defaults retain 30 days of operations and at least the last 100 user operations, plus pinned views, live heads, unresolved conflicts, active transactions and unpublished drafts. Mark through native records into underlying Git objects, including conflict sides. Keep compact identity mappings for published changes. Sweep only after a second root check and a grace period for readers. Ship `ki gc --dry-run` before automatic reclamation. Warn users that deleting a tracked secret leaves prior snapshots recoverable until purged.
## 5. Transactions, recovery and undo

A transaction protects repository metadata and coordinates worktree changes. Other processes can observe a partially updated directory during checkout. Recovery must account for that.

1. Plan against an immutable view. Estimate disk requirements, flag collisions, inventory untracked paths and record expected file identities.
2. Acquire the repository writer lock, then workspace locks in stable ID order. Recheck the root, affected paths and ref expectations. Release and replan on mismatch.
3. Stream new objects into temporary files. Validate them, sync them and install by digest. Persist preimages, file modes, target digests and a checksummed intent before touching user files.
4. Materialize through same-directory temporary files. Revalidate each destination. Record completed transitions. Reject unsafe symlinks, case aliases and unexpected replacements.
5. Sync affected directories where supported. Publish the immutable view, operation and root. Replace CURRENT atomically on the same filesystem and sync its parent. Record completion and release locks.
6. On startup, compare CURRENT with the intent. If old, roll back known changes. If new, finish pending cleanup. If a file matches neither preimage nor target, preserve both versions and stop for explicit recovery. A corrupt root requires verified recovery, never a guess based on timestamps.

| Failure | Expected result |
|---|---|
| Disk full during staging | Old view readable, no user files changed |
| Process killed halfway through checkout | Recovery restores preimages or isolates concurrent edits |
| External Git changes a ref during export | Expected-old check fails. Preserve native drafts and refresh remote state. |
| Server accepts push but connection drops | Mark outcome unknown. Query remote tips before retrying. |
| Watcher loses events | Invalidate scan cache and rescan |
| Filesystem lacks tested locking or durability | Advertise reduced guarantees and deny unsafe writes |

`ki undo` creates a compensating operation that restores the prior local view. Preserve intervening dirty edits in a recovery snapshot first. `redo` is available on an unambiguous undo chain. `ki op restore <id> --preview` handles branches in operation history. Undo does not revoke a push, reverse hook side effects or restore files never captured. Git mode offers recovery only for explicitly recorded Kiroku operations with matching current state.

## 6. Git compatibility programme

Maintain a machine-readable matrix by Git release, OS, repository feature and command. Record **native**, **delegated**, **read-only**, **blocked** or **untested**. Each green entry requires a fixture and CI result. Test a pinned minimum and current stable Git plus a scheduled upstream build. Pin actual versions and binary hashes when bootstrapping.

### Capability routing

Probe repository format, extensions, index, config, hooks, attributes and command options before selecting an engine. `ki doctor --compat` prints the decision and reason. `--engine=native` forbids subprocess fallback. `--engine=git` selects a configured trusted Git binary. Automatic delegation runs the **entire** supported Git operation before any native mutation, with explicit trust for executable integrations. Never retry a partially completed write through a second engine. Missing Git yields an actionable unsupported-feature error.

| Area | Independent implementation order | Cases requiring explicit coverage |
|---|---|---|
| Discovery | Ordinary, bare, gitfile, linked worktrees | Common directory, per-worktree refs, alternates, environment overrides |
| Objects | Loose blobs, trees, commits, tags, packs | SHA-1 and SHA-256, unusual headers, encoding, signed tags, annotated tag chains |
| References | HEAD, loose and packed refs, reflogs | Unborn, detached, symbolic cycles, namespaces, reftable |
| Index | v2, v3, v4, stages 1–3 | Split and sparse index, skip-worktree, intent-to-add, extensions, checksums |
| Working tree | Status, ignore, diff, add, restore, switch | Pathspecs, executable bit, symlinks, line endings, attributes, filters, submodules |
| History | Log, revision expressions, branch, tag, commit | Replace refs, shallow boundaries, signatures, trailers, notes |
| Integration | Merge, cherry-pick, revert, rebase | Sequencer state, abort and continue, rerere, rename and directory conflicts |
| Network | Local, HTTPS, SSH, clone, fetch, push | Protocol versions, leases, atomic pushes, shallow and partial clone, LFS |
| Administration | Verify, repack, prune, maintenance | Interrupted maintenance, multi-pack indexes, promisor objects, bundles |
| CLI | Common porcelain, then plumbing | Byte output, NUL separators, stdout vs stderr, exit codes, config and environment |

**Object reader.** Discover the object format first. Inflate loose objects with bounded output, parse the type and declared size, verify exact length and recompute the Git digest over the canonical header and payload. Preserve raw bytes separately from parsed views. For packs, validate index fanout, offsets, checksums and entry boundaries. Resolve OFS_DELTA and REF_DELTA iteratively with cycle, depth, memory and output limits. Handle thin packs in quarantine. Verify required connectivity before publication. Treat promised missing objects separately from corruption.

**Index and refs.** Preserve stage distinctions and raw path ordering. Reject unsupported mandatory extensions. Rebuild or invalidate only optional extensions with known semantics. Use Git-compatible locks with expected-old checks. Respect ref backend and reflog policy. Never rewrite a packed-refs file from an incomplete view. Git index and ref updates have separate commit points. Journal transitions and report partial results precisely. Initially delegate coupled writes until crash tests pass.

**Worktree fidelity.** Compare HEAD to index and index to worktree independently. Use cached stat data conservatively and rehash ambiguous timestamps. Apply clean filters on entry and checkout transformations on exit. Detect path collisions before writing on case-insensitive or normalization-sensitive systems. Preserve gitlinks without recursively modifying submodule repositories. Unsupported attributes or filter requirements must block affected native writes.

## 7. Import, projection and synchronization

### Import

1. Fetch into quarantine and validate advertised tips, objects and reachability under the selected shallow or partial policy.
2. Walk unknown commits parents first. Reuse an exact mapping when available. Otherwise allocate local change identities and preserve original raw objects. Keep a durable map so repeat imports are idempotent.
3. Import tags, notes and other selected refs as typed references. Keep remote observations separate from local bookmarks. Record deletions as observations.
4. Publish one native view. If a remote moved non-fast-forward, preserve the old observed tip for recovery and display the divergence. Never automatically discard a local draft.

### Projection to Git

For each selected tip, traverse the required ancestors in deterministic topological order. Reuse an unchanged source object only when its tree, ordered parents and full metadata still match. Otherwise serialize a new Git commit from stored fields. Persist committer time when creating the revision so previews and retries agree. Never add native IDs to commit messages by default.

| Native state | Ordinary Git export | Reimport without Kiroku metadata |
|---|---|---|
| Unchanged imported commit | Original bytes and OID in same hash format | Same Git history |
| Rewritten change | New commit, descendants reprojected | New identity unless a trusted mapping survives |
| Structured unresolved conflict | Block affected tips and identify paths | No accidental marker commit |
| Operation history and abandoned drafts | Local only | Unavailable |
| Named bookmark | Explicitly mapped branch | Branch tip |
| Multiple revisions projecting to one commit | One Git object, many local mappings | Native distinction unavailable |
| Signed imported commit or tag | Preserve unchanged bytes. Re-sign rewritten objects explicitly or require acknowledgement of signature loss. | Verify the actual exported signature |

Default interoperability uses only ordinary Git objects and selected refs. Optional Kiroku-to-Kiroku sync may carry a versioned manifest under an explicitly configured private namespace or a separate bundle. Include only selected published lineage, never local operation logs, author secrets or abandoned drafts. Validate scope, checksums, identity provenance and referenced object agreement. If the host rejects custom refs, ordinary Git publication still works independently. A fresh Git-only clone cannot reconstruct missing native history.

**Cross-hash repositories.** Detect mismatches before push. Initially block cross-format publication. A later converter must rewrite embedded references, preserve an explicit translation map and address signatures and submodule identities. Never promise identical OIDs across algorithms.

### Worked stack example

Alice imports main at G0 and creates lexer A, parser B and renderer C. Initial projection yields G1, G2, G3. Bob fetches G2 and pushes a fix H to the parser branch. Alice amends A and restacks, producing A2, B2 and C2 with the same three change identities.

| Step | Required behavior |
|---|---|
| Preview | Show G1 to G1′, G2 to G2′ and G3 to G3′, with old and proposed parent edges. |
| Refresh | Discover H where the recorded lease expected G2. Stop before updating any branch. |
| Reconcile | Import H as a distinct change. Replay its delta onto B2, resolve conflicts and restack C2 onto the result. |
| Publish | Obtain explicit approval for rewritten published branches. Require exact old tips G1, H and G3. Use an atomic push when supported. |
| Verify | Read back all three tips, persist per-ref receipts and confirm Bob's fix is reachable in the intended form. |

Replaying H preserves its effect but changes its Git identity. If policy requires H itself to remain reachable, merge it instead and verify ancestry. Protected branches default to fast-forward only.

## 8. Graph, merge and review algorithms

- **Reachability.** Use generation numbers for pruning and an iterative walk for correctness. Treat missing parents as explicit boundaries. Cache only verified results. Rebuild acceleration indexes after inconsistent generations.
- **Diff.** Skip identical subtrees. Start with Myers on bounded text inputs, add patience or histogram for readability, and fall back to bounded summaries for large or binary files. Exact blob matches precede budgeted similarity detection. Rename detection is a presentation and merge heuristic.
- **Merge.** Find all best common ancestors. Combine multiple bases deterministically or emit a base conflict if unsupported. Resolve identical sides and one-sided changes first. Run three-way text merge for eligible files. Represent modify/delete, rename/rename, add/add, binary, mode, symlink, gitlink and directory/file conflicts explicitly.
- **Restack.** Freeze old DAG and selected heads. Visit affected descendants parents first. For a single-parent child, merge the old parent as base, replacement parent as one side and original child as the other. Retain the child's ChangeId and record its predecessor. Skip identical results. Stop dependent replay at unresolved conflicts while retaining a resumable plan.
- **Merge commits.** Preserve ordered parents. Recompute the old automatic merge, identify manual resolution edits and replay them on the new automatic merge. If either baseline is ambiguous, require review. Initially block automatic restack through such merges.
- **Review stacks.** Map each change to a stable remote branch and optional provider review ID. Base each review on its predecessor. Separate branch push from provider API calls. Resume failed review creation using stored receipts and lookup before retry. Never close reviews or delete branches implicitly.

## 9. Transport and trust

Implement local transport first, then smart HTTPS and SSH. Start fetch with protocol v2 capability discovery, ls-refs and fetch negotiation. Add legacy v0/v1 paths independently. Implement push through receive-pack negotiation, command status and per-ref results. Treat atomic update support as a negotiated capability. Default to refusing multi-ref publication without it unless the user explicitly accepts partial publication. Track each successful update. Never blindly compensate with a force push.

Keep authentication in OS credential stores or user-approved helpers. Validate TLS and SSH host identities. Redact URLs, headers, environment values and path-sensitive diagnostics. Reject unsafe redirects and unapproved remote helpers. Spawn tools with explicit argument vectors. Treat hooks, aliases, external diffs, filters, signing commands, submodule URLs and config includes as execution or data-access boundaries. Untrusted inspection runs without executing repository-provided commands. Trusted Git compatibility must disclose which integrations will run.

Limit parser allocations, recursion, decompression, outstanding network data and elapsed time. Reject path traversal, administrative directory aliases, unsafe Windows names and symlink escapes before checkout. Keep platform-specific file operations behind handle-based APIs where possible. Fail closed when safe traversal cannot be guaranteed. Validate that remote requests cannot cause unselected private objects to be sent. Test with sentinel objects planted in private histories.

## 10. Performance programme

Measure end-to-end CLI latency and library time separately. The baseline is stock Git on the same host, filesystem, configuration and checkout. Report default and tuned Git separately, including equivalent watcher and untracked-cache settings. Never compare a cached answer with a full scan without disclosing freshness.

| Workload | First optimization | Correctness guard |
|---|---|---|
| Warm status | Directory cache, watcher sequence and dirty set | Compare against a forced full scan after dropped events |
| Cold status | Bounded directory workers and batched metadata lookup | Same ignored, tracked and untracked paths |
| Diff | Tree identity pruning, parallel independent files | Reapply patches and compare resulting trees |
| Checkout | Parallel decode, bounded write queue | Verify contents, modes and untouched paths |
| Log and merge-base | Generation index and path summaries | Compare with uncached traversal |
| Fetch | Streaming pack validation and bounded delta cache | Same reachable advertised tips |
| Native snapshot | Reuse unchanged trees, batch object sync | Kill and reopen at each durability boundary |

Use a tiny fixture, a pinned FREAK checkout, a large public repository pinned by commit, and generated 10k, 100k and 1M path trees. Include deep linear history, wide merges, many refs, large binaries, rename storms, dirty fractions of 0%, 1% and 50%, plus network tests at controlled latency. Keep synthetic seeds and generator versions with results.

Record compiler flags, CPU, cores, RAM, storage, filesystem, OS, power policy, Git version, dataset digest, cache protocol and command line. Alternate implementations. Run at least 30 measured warm trials and 10 isolated cold trials. Report median, p95 where sample size supports it, peak RSS, CPU time, bytes read/written and repository growth. Separate network from local time. Publish raw samples and confidence intervals.

**Proposed targets.** Start with parity on common Git operations. Pursue 10× warm status on sparse edits in the million-path fixture and 2× history queries on deep graphs. These are hypotheses. Review repeatable regressions above 10% on dedicated runners. Add SIMD, mmap and custom storage only where profiles justify them. Keep scalar and streaming fallback tests.

## 11. Verification and release policy

### Differential harness

Create paired repositories from identical fixtures. Freeze author, committer, timezone, locale, environment, config and editor behavior. Run stock Git in one and Kiroku in the other. Compare exit status, streams, raw object bytes where deterministic, refs, index stages, file contents, modes and observable side effects. Compare reachable objects rather than incidental pack ordering. Reopen Kiroku output with stock Git and run integrity checks. Repeat with alternating clients.

For each failure retain the seed, minimized command sequence, environment manifest and sanitized difference. Distinguish an intentional native semantic difference from a broken Git compatibility claim. Never normalize away path bytes, parent order, signature changes or unexpected ref movement.

| Suite | Required evidence |
|---|---|
| Round trip | Import and re-export unchanged histories into an empty bare destination. Compare selected refs and every reachable raw object. |
| Mixed clients | Alternate Git and ki across staging, branching, checkout, conflicts and linked worktrees. |
| Native model | Generate edit, split, squash, diverge, restore and GC sequences against a simple reference model. |
| Crash consistency | Inject interruption at each write, sync, rename and journal boundary. Reopen twice to prove recovery is idempotent. |
| Concurrency | Race two writers, an editor, external Git, fetch and GC. Assert no lost acknowledged writes. |
| Portability | Linux x86-64 and ARM64, Windows NTFS and macOS APFS, with case and Unicode fixtures. |
| Parser robustness | Fuzz object, pack, index, config, protocol and native decoders under resource budgets. |
| Remote interoperability | Local bare server, controlled SSH/HTTPS and opt-in disposable hosted repositories. Verify rejection, disconnect and lease cases. |
| Privacy | Inspect exported reachability and transmitted objects for private canaries. |

**CI tiers.** Every PR runs the fast differential suite, golden codecs and touched-module recovery tests. Merge queue runs cross-platform mutation and alternating-client tests. Nightly runs the long randomized suite, large repositories, fault injection and upstream compatibility. Release candidates rerun all tiers from clean artifacts, restore a backup and test downgrade behavior. Require zero unexplained integrity failures, zero silent unsupported writes and documented exceptions for every unsupported matrix entry.

## 12. Delivery sequence

Versions describe proposed gates. Reorder implementation work when needed, but preserve dependency and evidence requirements.

| Milestone | Deliverable | Exit gate |
|---|---|---|
| 0.1 | Read-only discovery, refs, loose and packed objects, log, cat-file | Inspect a packed FREAK clone with no writes or Git subprocess. Match selected history and bytes. |
| 0.2 | Status, diff, staging, commit, checkout for declared configurations | Stock Git reads every result. Interrupted writes recover. Unsupported features block or delegate before mutation. |
| 0.3 | Clone, fetch and push | Round-trip a disposable remote, reject stale leases and recover ambiguous outcomes. |
| 0.4 | Merge, rebase, cherry-pick, revert, linked worktrees | Continue and abort fixtures preserve expected index and workspace state. |
| 0.5 | Native views, journal, snapshot, undo and redo | Replay randomized histories and recover every injected interruption. |
| 0.6 | Native import, projection, mappings and portable bundles | Same-format byte round trip and documented metadata-loss tests pass. |
| 0.7 | Structured conflicts, restacking and review adapters | Complete the Alice and Bob scenario, including rejected and resumed submission. |
| 0.8 | Measured speed work and safe GC | Publish reproducible results, verify retention and restore after compaction. |
| 0.9 | Compatibility expansion, migration, packaging, audit | Publish command matrix, dependency inventory, signed artifacts and recovery guide. |
| 1.0 | Supported daily-driver profiles | Complete a proposed 30-day FREAK pilot with tested backups and no unresolved data-loss defects. |

A 1.0 release with delegated features must identify them prominently. Claim full independent Git compatibility only for a named version and platform matrix once all required cells pass with delegation disabled. Track undocumented or newly discovered differences as defects. A successful pilot alone cannot establish equivalence.

### First implementation backlog

| Ticket | Work | Prerequisite | Definition of done |
|---|---|---|---|
| KI-001 | Pin FREAK and Git toolchains, create CLI and test runner | None | Clean build prints version and reproducible environment manifest |
| KI-002 | Capability spike for byte paths, streaming inflate, digest APIs, file sync and locking | KI-001 | Publish per-platform adapter gaps and test vectors |
| KI-003 | Fixture generator and paired command runner | KI-001 | Harness catches deliberate stdout, mode and parent-order differences |
| KI-004 | Repository discovery and format probe | KI-002, KI-003 | Ordinary, bare, linked, unborn and unsupported fixtures pass |
| KI-005 | Typed OIDs and loose object reader | KI-002, KI-003 | Verify blob, tree, commit and tag bytes and reject corrupt lengths |
| KI-006 | Pack index, delta resolution and bounded cache | KI-005 | Match packed and loose twins, including deep chains |
| KI-007 | Ref resolution and graph traversal | KI-004, KI-006 | Match HEAD, tags, parent lists and reachability |
| KI-008 | Read-only CLI and FREAK corpus run | KI-007 | Publish 0.1 matrix and prove zero workspace writes |
| KI-009 | Native record codec and in-memory operation model | KI-002, KI-003 | Golden encodings and split, amend, undo model tests pass |
| KI-010 | Journal fault-injection prototype | KI-009 | Recover each simulated crash twice before enabling real checkout writes |

KI-009 and KI-010 can proceed alongside the Git reader. Make the journal prototype a prerequisite for 0.2 worktree mutation. Keep the 0.1 reader usable on its own.

### First demo

```sh
# Proposed CLI acceptance script, run in a disposable packed clone.
ki doctor --compat
ki --engine=native rev-parse HEAD
ki --engine=native cat-file -p HEAD > ../ki.commit
git cat-file -p HEAD > ../git.commit
cmp ../ki.commit ../git.commit
ki --engine=native log --format=%H --first-parent -n 100 > ../ki.log
git log --format=%H --first-parent -n 100 > ../git.log
cmp ../ki.log ../git.log
git fsck --full
```

The harness also mounts the source read-only, captures subprocess execution and verifies pre/post directory manifests. Keep generated outputs outside the repository. Run again with Git unavailable to the Kiroku process.

## 13. Rollout and open decisions

Start with read-only shadow comparisons on FREAK. Move to disposable forks for writes. Require a verified independent backup before the pilot. Use ordinary Git branches for team continuity throughout. To exit native mode, export all selected clean tips, verify a fresh Git clone, archive the complete native repository with its mappings and unresolved work, and test that the archive reopens. Never delete the original during conversion.

| Decision | Default | Revisit when |
|---|---|---|
| Pure FREAK dependency policy | FREAK core with reviewed platform and codec bindings | Toolchain spike establishes viable native replacements |
| Native file storage | Private Git object store | Profiles show a measurable bottleneck or missing storage capability |
| Identity sharing | Local mappings with optional bundle | Two independent clones need shared change identities |
| Provider integration | Branch publication first | Review API permissions, retry and deduplication are tested |
| Server and desktop UI | Separate projects consuming libkiroku | Client format and recovery contracts stabilize |
| Licensing | Decide before external contributions | Review dependency licenses, upstream test reuse and distribution terms before importing code |

## 14. Engineering references

Use the following upstream specifications for fixture design. Pin matching documentation snapshots with the chosen Git builds. Kiroku's native format, milestones, policies and targets are proposals.

- [Repository layout](https://git-scm.com/docs/gitrepository-layout) and [repository extensions](https://git-scm.com/docs/git-config) for discovery and capability probing.
- [Git index format](https://git-scm.com/docs/gitformat-index) and [pack format](https://git-scm.com/docs/gitformat-pack) for binary codecs.
- [Reference updates](https://git-scm.com/docs/git-update-ref) and [Git push](https://git-scm.com/docs/git-push) for expected values, transactions and remote policy.
- [Protocol v2](https://git-scm.com/docs/gitprotocol-v2) and [pack transfer protocols](https://git-scm.com/docs/gitprotocol-pack) for negotiation and transfer.
- [Git attributes](https://git-scm.com/docs/gitattributes), [status](https://git-scm.com/docs/git-status) and [integrity checks](https://git-scm.com/docs/git-fsck) for observable behavior.
- [Jujutsu documentation](https://docs.jj-vcs.dev/latest/) for comparison when evaluating working-copy changes, operation history and conflict semantics.

