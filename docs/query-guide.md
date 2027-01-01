# Verify a saved Parquet index

Use the active optional environment and three files from
[Query a weather dataset](query.md), before cleanup. Run this in the
printed temporary directory. Reopen the original checkpoint so later
appends cannot change the comparison. Bound the read before parsing.

```sh
python -I - <<'PY'
import json
from pathlib import Path
from storeroom.analytics import MAX_FILE, verify
from storeroom.core.collections import Checkpoint, Collection
from storeroom.core.content import ContentId

point, saved = json.loads(Path("receipt.json").read_text())
view = Collection(Path("rain.db")).snapshot(Checkpoint(**point))
with open("rain.parquet", "rb") as stream:
    data = stream.read(MAX_FILE + 1)
print(verify(view, data, ContentId(**saved)), "entries verified")
PY
```

Expect `3 entries verified`. This compares every index entry against the
checked collection. A receipt alone only checks the exported bytes.

## Troubleshooting

* If the analytics import fails, check the active Python and rerun the
  quoted extra installation. Use a platform with a wheel for the pinned
  DuckDB version. Plain Python can still read the manifest.
* If creation reports an existing file, start in a fresh directory.
  An interrupted export can leave an incomplete pair of files.
* On a receipt failure, stop. Recover the trusted receipt and matching
  export. Never compute a replacement receipt from suspect bytes.
* For schema, row count or content errors, check the checkpoint first.
  Regenerate from a verified snapshot into fresh files. Keep the old
  files separate for investigation. If the collection itself fails,
  follow [collection recovery](collection-guide.md).
* For size or memory errors, use smaller separate collections. Filtering
  the query leaves validation of the whole index in place.

Return to [cleanup](query.md#clean-up) after verification.
