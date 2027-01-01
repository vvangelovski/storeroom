# Check a restored backup

Imagine you saved two rain readings. Your backup opens and the first
reading looks right. How can you tell whether the second made it in?

Try this from the checkout with Python 3.12 or newer. It uses only the
standard library. Everything lives in a temporary directory. The store
is idle during each copy, with all database connections closed. Never
use this file copy technique on a running database.

```sh
python -S - <<'PY'
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from storeroom.core.repository import LocalRepository

with TemporaryDirectory() as folder:
    root = Path(folder)
    source = LocalRepository.create(root / "station")
    readings = [b"7", b"8"]
    for i, data in enumerate(readings):
        source.publish("east", "rain", data, request=f"day-{i}", expected=i)
        if i == 0:
            copytree(root / "station", root / "early")
    copytree(root / "station", root / "complete")

    for label in ("early", "complete"):
        path = copytree(root / label, root / ("check-" + label))
        doc = LocalRepository(path).load("east", "rain")
        actual = [doc.read(i) for i in range(1, doc.head + 1)]
        print(label, doc.head, "match" if actual == readings else "stop")
PY
```

Expect the older copy to open successfully and still miss your target.

```text
early 1 stop
complete 2 match
```

## Choose a recovery point

1. Pause writers, dispatch and cleanup. Keep the affected store and the
   original backup intact. Record the incident, tenant, last acknowledged
   requests and intended recovery point independently.
2. Restore matching metadata and payloads to a fresh private location.
   Check every expected history against separately trusted heads, request
   identities, lengths and digests. Account for extra histories too.
   SQLite integrity checks alone cannot detect an older valid snapshot.
3. If anything is missing, keep access closed. Locate another complete
   backup or reconcile the gap with the data owner before replay.
   Keep the original request, bytes and expected head together for retries.

## Troubleshoot an interruption

| What you see | What to check next |
| --- | --- |
| Partial or complete file with no revision | A writer can exit before commit. Preserve the file and inspect the reopened history. Never infer publication from a filename. |
| No reply after saving | [Retry the same edit](competing-edits.md). A committed request returns its original number even after another edit. Investigate conflicts before changing the request. |
| Database error or invalid sequence | Preserve the damaged index and sidecars. Restore a different copy. Avoid rebuilding history from loose files. |
| Corrupt hot replica | Verify the archive against the trusted receipt. On an isolated fixture preserve the damaged file separately, then [resume the copy](replica-guide.md) and verify both tiers and holds. Stop if neither copy verifies. |

## If you use Django

Keep the recovery fence active while you [reconcile holds](recovery.md)
against independent evidence. Review missing uploads and pending copies.
Compare pending and delivered events with the receiver's durable records
using the deployment and publication identity. A restored database can
reuse numeric IDs. Rehearse [upgrade and rollback](upgrade-0011.md)
on a copy. If reversal refuses pending work, preserve the receipts and
stop. Resume only after the owner accepts the recovery point, verifies
protections and accounts for outstanding deliveries.

To repeat the local exercises, run the first command from the checkout.
The remaining commands require the optional Django environment. All
use disposable fixtures.

```sh
python -S -m unittest -v tests.test_disaster
python -m tests.recovery_restart
python -m tests.outbox_restore
python -m tests.upgrade_0011
```

Look for five passing tests, revision 2 confirmed after restart, two
publications with one duplicate and an occupied rollback refused without
receipt loss. These drills cover process exits and injected faults on local
SQLite. Power loss and server recovery need separate rehearsals.
