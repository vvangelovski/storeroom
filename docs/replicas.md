# Local replica API

Use `storeroom.core.replicas` for small immutable byte strings in one
trusted private directory per tenant. See the [complete example](restore-replica.md).
Serialize all access, including previews. Keep the catalog and files together.
SQLite and file updates are separate. No distributed locks, power-loss
guarantee, access control or automatic replication are provided.

## Copy and read

* `Replicas.create(root)` creates a new Path with catalog.db, hot and
  archive directories. `Replicas(root)` reopens it. `put(data)` registers
  bytes and writes hot, returning a [ContentId](repository.md). Retry
  interrupted registration with identical bytes.
* `inventory()` returns Replica rows ordered by digest then hot before
  archive. Each reports identity, tier, state and observed byte size.
  Missing means no file, partial means a checkpoint, corrupt means size
  or SHA-256 mismatch, ambiguous means both file and checkpoint exist.
  Verified means the full file matched at inspection time.
* `copy(item, tier, limit=None)` returns bytes newly written, including
  zero for reuse. Check inventory for completion. A positive integer
  budget limits appended bytes only. Source reads and prefix comparisons
  can use memory proportional to the entire object. A retry verifies
  the prefix and finishes publication by hard link after rereading the
  destination. Retry also resolves a leftover checkpoint sharing the
  verified final inode. Conflicting files raise OSError.
* `read(item, preferred="hot")` checks the requested tier then the other
  against the same pinned identity. It returns verified bytes or raises
  OSError if neither works. Reads never repair. Unknown identities raise
  KeyError and invalid tiers raise ValueError.

## Plan storage

`placement(age_days, archive_after=30)` recommends hot plus archive at or
above the threshold and hot alone earlier. Supply whole nonnegative days.
The caller decides when to copy. No tier is evicted.

`estimate(item, age_days, hot=25, archive=5, archive_after=30)` uses required
hot and archive integer rates in the same nonnegative units per billion
bytes per month. It sums missing recommended copies and rounds up once.
Resolve incomplete or damaged recommended copies first. This dry run
excludes existing storage, requests, transfers, minimum terms and taxes.
It makes no guarantee that a source is available.

## Retention and review

`hold(item, reason)` persists a named pin until `release(item, reason)`
removes that exact reason. Repeated holds with identical names coalesce.
Use distinct nonblank reasons up to 128 characters. Unknown releases fail.
These pins guide review only and cannot prevent filesystem edits.

`link(parent, child)` permanently records a dependency in this catalog.
`reachable(roots)` returns the set of identities reached from a tuple of
roots and all held items, including cycles. `preview_gc(roots)` returns
verified unreachable Replica rows without deleting anything. It refuses
unrecognized tier entries, unfinished or damaged files and live items
without a verified copy. See [review instructions](replica-guide.md).
