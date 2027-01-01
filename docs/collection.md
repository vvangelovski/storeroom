# Build a collection of weather readings

Store many small records in one local file. Keep the first batch's report
readable while adding another day. A record's name stays the same even
if you rebuild with different batch sizes.

Use plain Python 3.12+ with SQLite, venv and pip on a private local disk.
No Django, browser, analytics packages or accounts are needed. Start at the
checkout root in a POSIX shell. Use the same shell for all three steps.

## Install a disposable copy

Copy just the package inputs so the build leaves the checkout alone.
Use a local build cache or allow pip to obtain setuptools from the public index.

```sh
work=$(mktemp -d)
echo "$work"
mkdir "$work/source"
cp -R storeroom pyproject.toml LICENSE README.md "$work/source/"
cd "$work"
python -m venv env
. env/bin/activate
python -m pip install ./source
python -m pip check
```

Expect `No broken requirements found.` Stay in the printed directory. If installation fails, check Python and the build cache.

## Save the morning batch

Assign a unique
ID from station and reading date. Group readings by station and month.
Save the starting checkpoint so a lost response is safe to retry.

```sh
python -I - <<'PY'
import json
from dataclasses import asdict
from pathlib import Path
from storeroom.core.collections import Collection, Partition

store = Collection.create(Path("rain.db"))
start = store.snapshot().point
Path("start.json").write_text(json.dumps(asdict(start)))
april = Partition("north", "2026-04")
first = store.append(april, [("north-0401", b"mm=12"), ("north-0402", b"mm=10")], after=start)
print(first.number, store.snapshot(first).scan())
PY
```

Expect `1 2` for one committed batch and two verified readings.
The two dates share one pack. They still have separate index entries.

## Reopen and retry

Stay in the temporary directory. Repeating the original batch returns
its checkpoint. Use that result to add another day and compare views.

```sh
python -I - <<'PY'
import json
from pathlib import Path
from storeroom.core.collections import Checkpoint, Collection, Partition

store = Collection(Path("rain.db"))
start = Checkpoint(**json.loads(Path("start.json").read_text()))
april = Partition("north", "2026-04")
first = store.append(april, [("north-0401", b"mm=12"), ("north-0402", b"mm=10")], after=start)
old = store.snapshot(first)
second = store.append(april, [("north-0403", b"mm=07")], after=first)
now = store.snapshot(second)
print(list(old.ids(april)))
print(second.number, now.scan(), now.read("north-0403", 3, 5))
PY
```

Expect the old view to show only the original IDs. The last line shows
two batches, three verified entries and just the digits of the last reading.

```text
['north-0401', 'north-0402']
2 3 b'07'
```

Try [checking a collection](collection-guide.md) before cleanup.
See the [API](collections.md) for limits and range semantics.

## Clean up

In the disposable directory only, check the printed path before removing
the two synthetic files. Leave the environment and source copy for reuse
or discard that specific temporary directory in your file manager.

```sh
pwd
rm rain.db start.json
deactivate
cd ..
```
