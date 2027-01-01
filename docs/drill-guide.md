# Check a recovery drill

Use the activated plain Python environment from [the exercise](drill.md).
Keep the same shell and working directory. Before accepting recovery,
record the checkpoint lines and totals. Repeat with one extra cycle to
check whether leftover files grow with successful writes.

```sh
python -I - <<'PY'
from storeroom.core.faults import run_drill

for cycles in (1, 2):
    result = run_drill(cycles)
    print(cycles, result.revisions, result.orphan_files, result.orphan_bytes)
PY
```

Expect cycles, verified revisions, leftover files and leftover bytes in that order.

```text
1 4 3 6
2 5 3 6
```

Each run starts fresh. A short write and a simulated full disk each
leave one byte. A child exits after saving four bytes before the database
commit. The later successful retries should add no leftovers.
These counts cover revision files only. They say nothing about memory,
open descriptors or long-term growth.

## When to stop

* For an import error, check the active environment and install from the
  current checkout. An older build can have the same version.
* For a child timeout or an unexpected exit, check local process permissions
  and storage health. For a real space error, stop and check free space
  on the temporary volume. Never fill a disk to reproduce the exercise.
* For a missing checkpoint, changed totals, database error or failed
  verification, save the traceback and stop. Check that the temporary
  filesystem supports SQLite locking. Repeat on a fresh local fixture
  after correcting the cause. Never adjust expected counts to hide drift.

## Apply the decisions to an incident

Pause writers. Preserve the entire store and SQLite side files together
using a consistent backup. Work on a separate copy. The drill replaces
a closed synthetic index from the same point in time. Restoring an old
index alone on an active store can hide newer revisions.

Compare all expected revisions and bytes with protected records before
resuming service. Replay an uncertain write only with its original
request, content and expected head. On conflict reload and reconcile
the newer reading. Keep unexplained files for review. A missing row
could mean a damaged index. See [local recovery](local-guide.md) and
[shared content repair](blob-recovery.md). Return to the
[exercise](drill.md#clean-up) for cleanup.
