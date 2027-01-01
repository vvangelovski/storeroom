# Check a collection and recover an interrupted import

Run this after the [weather tutorial](collection.md) with its environment
active in the temporary directory. Check both the batch count and the
number of records against your input log. A healthy smaller database
could still be missing the last batch.

```sh
python -I - <<'PY'
from pathlib import Path
from storeroom.core.collections import Collection

view = Collection(Path("rain.db")).snapshot()
assert view.point.number == 2
assert view.scan() == 3
assert view.read("north-0403") == b"mm=07"
print("3 readings checked")
PY
```

Expect `3 readings checked`. This opens a read transaction. Finish scans
and close partially consumed ID iterators before writing. Return to the
[tutorial cleanup](collection.md#clean-up) when done.

## Resume safely

Keep your source offset, stable IDs, partition, ordered bytes and previous
checkpoint together outside the collection. After a successful commit save
the returned checkpoint alongside the next offset atomically in your own
job state. After interruption replay from the last saved offset exactly
as in [reopen and retry](collection.md#reopen-and-retry). Advance one batch
at a time. Never skip ahead based on the latest database head alone.

## Troubleshooting

- File exists on create means a previous run may contain data. Open it
  with Collection or start in a new directory. Never overwrite the original.
- Duplicate ID or conflicting batch means the replay changed. Compare
  the original order, partition and exact bytes. Give a genuinely new
  measurement a fresh ID. Include the year for multi-year data.
- Split oversized inputs before committing. Keep batch boundaries stable
  for retries. Use the [local repository](repository.md) for separate files.
- KeyError can mean an older snapshot. Check the ID and checkpoint.
  Range errors usually mean a byte offset was counted as characters.
- For schema errors check the database path and package version. For
  Unverified, SQLite errors or count mismatches stop ingesting. Preserve
  the database and journal together after closing all users. Restore a
  known good backup separately, scan against a trusted saved checkpoint
  and reconcile offsets before retrying. Never edit the index by hand.
