# Check and repair shared bytes

Use the disposable trips store from [the sharing lesson](deduplication.md)
in the same active shell and temporary directory. This exercise damages a
**new copy** to show why one bad file can affect several histories.
Never run fault injection on actual storage. Stop all other access first.

## Detect and isolate the problem

Use the original packing list as a trusted backup. Copy the closed store,
then simulate damage to just the north file in that copy. The SQL lookup
is only for this test. Never guess a file from its directory order.

```sh
python -I - <<'PY'
import sqlite3
from contextlib import closing
from pathlib import Path
from shutil import copytree
from storeroom.core import Unverified
from storeroom.core.content import ContentId
from storeroom.core.repository import LocalRepository

root = Path("drill")
copytree("trips", root)
with closing(sqlite3.connect(root / "index.sqlite3")) as db:
    [(name,)] = db.execute("SELECT file FROM blobs WHERE tenant='north'")
target = root / "files" / name
assert target.parent == root / "files" and not target.is_symlink()
target.write_bytes(b"tea and soup")
store = LocalRepository(root)
item = ContentId.from_bytes(b"tea and rice")
try:
    store.verify("north", item)
except Unverified:
    store.quarantine("north", item)
else:
    raise AssertionError("Expected damaged bytes")
store.verify("south", item)
print("blocked", store.references("north", item))
PY
```

Expect `blocked 3`. Even a same-length change fails verification. Quarantine
blocks subsequent loads of either north history and reuse of the blob.
Already returned snapshots remain in memory. South still verifies.

## Repair once and check both trips

Run in the same directory. Check the trusted original against the expected
identity before switching every affected revision to a fresh file.

```sh
python -I - <<'PY'
from storeroom.core.content import ContentId
from storeroom.core.repository import LocalRepository

store = LocalRepository("drill")
backup = LocalRepository("trips").load("north", "hill").read(1)
item = ContentId.from_bytes(b"tea and rice")
store.repair("north", item, backup)
store.verify("north", item)
for trip in ("lake", "hill"):
    doc = store.load("north", trip)
    assert all(doc.read(n) == backup for n in doc.history())
    print(trip, doc.head)
PY
```

Expect `lake 2` then `hill 1`. The damaged file stays private for diagnosis.
[Clean up](local-note.md#clean-up) both trips and drill with the lesson directory.

## Troubleshooting

* For LookupError check the tenant and trusted receipt. Never try other tenants.
* If repair raises Unverified, check that quarantine succeeded and that the
  backup has the exact original bytes. After a lost reply verify first.
  If no trusted copy exists, keep the quarantine in place.
* If the index is suspect, preserve the complete directory and use a
  [verified whole backup](local-guide.md). Never edit the index or delete
  individual files. See the [API limits](repository.md#shared-content).
