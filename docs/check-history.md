# Check a saved history

Want to know whether a retry saved a second copy? Try two notebooks with
the same name. You'll reopen the first, repeat its original request and
check the second for changes. Use Python 3.12 or later from the checkout
root. This example needs only the standard library and cleans up its own
temporary directory.

```sh
python -S - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from storeroom.core.repository import LocalRepository

with TemporaryDirectory() as folder:
    path = Path(folder) / "notes"
    store = LocalRepository.create(path)
    for team, reading in [("east", b"7"), ("west", b"9")]:
        store.publish(team, "rain", reading, request="first", expected=0)
    store.publish("east", "rain", b"8", request="edit", expected=1)
    again = LocalRepository(path)
    print("retry", again.publish("east", "rain", b"7", request="first", expected=0))
    for team in ("east", "west"):
        note = again.load(team, "rain")
        print(team, [note.read(i) for i in note.history()])
PY
```

Expect the original revision number, then each team's readings newest first.

```text
retry 1
east [b'8', b'7']
west [b'9']
```

## Who checks what?

| Task | Storeroom checks | Your application owns |
| --- | --- | --- |
| [Publish or restore](repository.md) | Exact tenant and key, previous head, request intent and verified source | Authenticate and authorize each operation, retain original retry inputs |
| [Reuse bytes](deduplication.md) | Tenant-scoped identity, quarantine and replacement bytes | Protect the index, choose a trusted repair copy |
| [Share an experiment](bundles.md) | Ordered manifest, tenant, payload sizes and digests against the supplied receipt on reopen | Save receipts separately, establish authorship and authorize exports |
| [Import a collection](collections.md) | Database identity and checkpoint agreement | Choose a private path and retain trusted checkpoints |
| [Resume a transfer](note-api.md) | Grant scope and expiration, offset and upload intent | Issue trusted grants, isolate staging and serialize operations |
| [Upgrade Django](upgrade-0011.md) | Migration guards for pending work | Back up data, verify storage and rehearse on copies |

## If a check fails

* For `Conflict`, compare the original head, request, bytes and restore
  source. For a genuine new edit, reload, review and use a fresh request.
* For `SchemaError`, check the store type, schema version and path. Use
  a private directory with trusted parents. Repository roots and database
  files must be real paths. Never redirect a staging database through a link.
* For `Unverified`, preserve the directory. A missing or changed snapshot,
  invalid stored request, unsafe bundle path or contradictory bundle markers
  needs investigation. If a draft appears alongside a published or aborted
  marker, leave both intact. Follow [bundle recovery](bundle-guide.md)
  or [local recovery](local-guide.md) on a separate copy.

Path checks assume a stable private filesystem. They cannot exclude hard
links, changes between a check and an open, or untrusted ancestor directories.
A digest alone cannot detect someone replacing both a file and its receipt.
