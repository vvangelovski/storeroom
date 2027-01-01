# Measure a local history

Would sharing repeated revisions save space for your notes? Start with a
disposable comparison. From the source checkout on Python 3.12 or newer,
use a private local temporary directory with SQLite locking. You need only
the standard library. The exercise creates and removes its own data.

```sh
python -S - <<'PY'
from ci.performance import measure

for mode in ("plain", "revision", "shared"):
    sample = measure("repeat", mode)
    print(mode, sample["files"], sample["logical"])
PY
```

Expect the payload file count followed by the logical bytes read.

```text
plain 8 1048576
revision 8 1048576
shared 1 1048576
```

All three return the same eight snapshots. Sharing saves seven payload
files here. The SQLite index still takes space. Compare with `"tiny"`
for sixteen different 64-byte notes or `"unique"` for eight different
128 KiB snapshots. Each uses one history in one tenant.

## Compare the costs

Run this once on a quiet machine. Each of three passes rotates the order
of the three modes and uses fresh directories.

```sh
python -S -m ci.performance
```

Look for a final `{"verified": 27}` after the JSON lines. Each pass also
compares loading one 1 MiB snapshot with [verifying a shared blob](blob-recovery.md)
in chunks. Verification alone does not return the bytes.

* Compare `write_ns` for the whole batch, excluding setup. Plain files use
  flush and file sync plus directory sync on POSIX. Publishing adds request,
  history and SQLite transaction checks.
* Compare `read_ns` and `mib_s` for reading all logical bytes just after writing.
  Plain reads skip verification. Repository reads include loading and checking
  every revision with `read`. Expected bytes are compared outside the timer.
* Divide `stored` by `logical` to get `amplification`. This includes the index
  and measures file lengths. Disk blocks, backups and transient journals can
  require extra space.
* `peak_bytes` traces Python allocations on a separate read. Native SQLite
  allocations and filesystem caches can also consume memory.
* `restore_ns` covers copying the closed repository, reopening the copy and
  reading every revision. Practice [checking a backup](disaster-recovery.md)
  before relying on recovery.

If tracing is already on, start a fresh interpreter without `-X tracemalloc`
or `PYTHONTRACEMALLOC`. For locking or sync errors, check the temporary
filesystem and free space. If verification fails, stop and investigate before
using timings. Compare medians on the same host. Cache state, CPU quotas and
sync latency can change the results considerably.
