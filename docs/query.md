# Query a weather dataset

Find the larger station reports without copying their contents into
Parquet. You will build a small [collection](collection.md), export its
index, then use DuckDB to filter it and compare stations. Sizes here
measure bytes, not rainfall.

Use Python 3.12 or newer with SQLite, venv and pip on Linux with private
local storage and writable /tmp. Use one POSIX shell and a fresh directory.
Only the optional steps need a DuckDB wheel. No server, account or Django
installation is needed.

## Create the collection with plain Python

Run from the checkout root. Copy the build inputs so pip builds outside
the checkout. Keep the printed directory name for cleanup.

```sh
work=$(mktemp -d)
echo "$work"
mkdir "$work/source"
cp -R storeroom pyproject.toml LICENSE README.md "$work/source/"
cd "$work"
python -m venv env
. env/bin/activate
python -m pip install ./source
python -I - <<'PY'
from pathlib import Path
from storeroom.analytics import manifest
from storeroom.core.collections import Collection, Partition

store = Collection.create(Path("rain.db"))
point = store.snapshot().point
point = store.append(Partition("north", "apr"),
                     [("n1", b"mm=7"), ("n2", b"mm=12")], after=point)
point = store.append(Partition("south", "apr"), [("s1", b"mm=11")], after=point)
print([(r.item, r.size) for r in manifest(store.snapshot(point))])
PY
```

Expect `[('n1', 4), ('n2', 5), ('s1', 5)]`. The manifest checks the
stored bytes first. Stop here and skip to cleanup for a plain Python run.

## Export and query with optional DuckDB

Stay in the same directory with the environment active. Install the extra
from the copy. Pip needs cached wheels or access to the public index.
Keep the sample database unchanged for the rest of the exercise.

```sh
python -m pip install './source[analytics]'
python -m pip check
python -I - <<'PY'
from dataclasses import asdict
import json
from pathlib import Path
from storeroom.analytics import export, scan, statistics
from storeroom.core.collections import Collection, Partition

view = Collection(Path("rain.db")).snapshot()
data, receipt = export(view)
with open("rain.parquet", "xb") as out:
    out.write(data)
with open("receipt.json", "x") as out:
    json.dump([asdict(view.point), asdict(receipt)], out)
north = Partition("north", "apr")
print([r.item for r in scan(data, receipt, partition=north, minimum=5)])
for row in statistics(data, receipt):
    print(row.partition.source, row.count, row.total)
PY
```

Expect `No broken requirements found.` and then

```text
['n2']
north 2 9
south 1 5
```

Only one northern report reached five bytes. The totals cover both
partitions before filtering. The receipt and checkpoint share the demo
directory for convenience. Protect them separately from writable data in
real use. Continue with [reopening and troubleshooting](query-guide.md)
before cleanup. See the [API limits](analytics.md) before trying other data.

## Clean up

Run only in the printed disposable directory after checking its path.
Missing optional files are fine. Discard just that temporary directory
in your file manager once you have finished with the environment.

```sh
pwd
rm -f rain.db receipt.json rain.parquet
deactivate
cd ..
```
